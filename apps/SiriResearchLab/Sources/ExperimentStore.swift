import Foundation
import SwiftUI
import ResearchCore

// The store owns the run queue and the saved history.
//
// Everything lives on disk in the app's own container. There is no network code
// in this target at all, by design: a measurement that leaves the device is a
// measurement someone will publish without reading it.

@MainActor
final class ExperimentStore: ObservableObject {
    @Published var section: Section = .device
    @Published private(set) var reports: [Report] = []
    @Published private(set) var mpsResults: [MPSGraphTestResult] = []
    @Published private(set) var running = false
    @Published private(set) var progress: (done: Int, total: Int) = (0, 0)
    @Published private(set) var statusLine = ""
    @Published var policy: ComputePolicy = .all
    @Published var iterations: Int = 20
    @Published var selectedModel: String?

    let identity = DeviceProbe.identity()
    private var cancelRequested = false

    /// Models bundled with the app. A build with no models still runs: it says
    /// so instead of pretending to have something to measure.
    var modelURLs: [URL] {
        let bundled = Bundle.main.urls(forResourcesWithExtension: "mlpackage",
                                       subdirectory: nil) ?? []
        let compiled = Bundle.main.urls(forResourcesWithExtension: "mlmodelc",
                                       subdirectory: nil) ?? []
        return (bundled + compiled).sorted { $0.lastPathComponent < $1.lastPathComponent }
    }

    var device: DeviceIdentity { identity }

    // MARK: - Running

    func runAllPolicies() {
        guard !running else { return }
        let models = modelURLs
        guard !models.isEmpty else {
            statusLine = "no models bundled; generate them with scripts/generate_test_models.py"
            return
        }
        running = true
        cancelRequested = false
        statusLine = "running"
        progress = (0, models.count * ComputePolicy.coreMLCases.count)

        Task {
            var produced: [Report] = []
            for model in models {
                let reference = loadReference(for: model)
                for policy in ComputePolicy.coreMLCases {
                    if cancelRequested { break }
                    let report = await ExperimentRunner.runSingle(
                        model: model, policy: policy, identity: identity,
                        settings: RunSettings(iterations: iterations),
                        reference: reference,
                        isCancelled: { [weak self] in self?.cancelRequested ?? false }
                    )
                    produced.append(report)
                    progress = (produced.count, models.count * ComputePolicy.coreMLCases.count)
                    // A serious thermal state means the numbers no longer describe
                    // the part we set out to measure.
                    if ThermalProbe.mustStop {
                        statusLine = "stopped: thermal state \(ThermalProbe.current.rawValue)"
                        break
                    }
                }
                if cancelRequested { break }
            }
            await MainActor.run {
                self.reports.append(contentsOf: produced)
                self.running = false
                self.statusLine = self.cancelRequested
                    ? "cancelled after \(produced.count) runs"
                    : "finished \(produced.count) runs"
                self.save()
            }
        }
    }

    func runSelectedModel(benchmark: Bool) {
        guard !running, let name = selectedModel,
              let url = modelURLs.first(where: { $0.lastPathComponent == name }) else { return }
        running = true
        cancelRequested = false
        statusLine = benchmark ? "benchmarking" : "running"
        let settings = RunSettings(iterations: benchmark ? max(iterations, 50) : iterations)

        Task {
            let report = await ExperimentRunner.runSingle(
                model: url, policy: policy, identity: identity, settings: settings,
                reference: loadReference(for: url),
                isCancelled: { [weak self] in self?.cancelRequested ?? false }
            )
            await MainActor.run {
                self.reports.append(report)
                self.running = false
                self.statusLine = report.runtime.status == .ok
                    ? "finished \(report.experiment.id) \(report.experiment.computePolicy.rawValue)"
                    : "failed \(report.experiment.id)"
                self.save()
            }
        }
    }

    func cancel() {
        cancelRequested = true
        statusLine = "cancelling after the current call"
    }

    func runMPSGraph() {
        guard !running else { return }
        running = true
        statusLine = "building MPSGraph cases"
        Task {
            let results = await Task.detached(priority: .userInitiated) {
                MPSGraphProbe.runAll()
            }.value
            await MainActor.run {
                self.mpsResults = results
                self.running = false
                let ran = results.filter { $0.executed }.count
                self.statusLine = "MPSGraph: \(ran)/\(results.count) graphs executed"
            }
        }
    }

    // MARK: - Storage

    private var storeDirectory: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory,
                                            in: .userDomainMask).first
            ?? URL(fileURLWithPath: NSTemporaryDirectory())
        let dir = base.appendingPathComponent("SiriResearchLab", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }

    private var reportURL: URL { storeDirectory.appendingPathComponent("reports.json") }

    func save() {
        guard let data = try? JSONEncoder.research.encode(reports) else { return }
        try? data.write(to: reportURL)
    }

    func load() {
        guard let data = try? Data(contentsOf: reportURL),
              let decoded = try? JSONDecoder.research.decode([Report].self, from: data)
        else { return }
        reports = decoded
    }

    func clearHistory() {
        reports.removeAll()
        save()
    }

    /// Write the anonymised export. The reports already carry no identifier, and
    /// this is the one file a person is expected to share.
    func exportURL() -> URL? {
        guard let data = try? JSONEncoder.research.encode(reports) else { return nil }
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("siri-research-\(Int(Date().timeIntervalSince1970)).json")
        do {
            try data.write(to: url)
            return url
        } catch {
            return nil
        }
    }

    private func loadReference(for model: URL) -> ReferenceBundle? {
        let stem = model.deletingPathExtension().lastPathComponent
        let dir = model.deletingLastPathComponent()
        let candidates = [
            dir.appendingPathComponent("\(stem).reference.json"),
            dir.appendingPathComponent("\(stem.split(separator: "-").first ?? "").reference.json"),
        ]
        return candidates.lazy.compactMap { try? ReferenceBundle.load($0) }.first
    }

    // MARK: - Derived views

    var planSummary: (total: Int, cpu: Int, gpu: Int, ane: Int, unassigned: Int)? {
        let plans = reports.compactMap(\.computePlan)
        guard !plans.isEmpty else { return nil }
        return plans.reduce(into: (0, 0, 0, 0, 0)) { acc, plan in
            acc.0 += plan.totalOperations
            acc.1 += plan.cpu
            acc.2 += plan.gpu
            acc.3 += plan.neuralEngine
            acc.4 += plan.unassigned
        }
    }
}

extension JSONDecoder {
    static var research: JSONDecoder {
        let d = JSONDecoder()
        d.dateDecodingStrategy = .iso8601
        return d
    }
}
