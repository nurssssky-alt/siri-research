import Foundation
import ResearchCore

// researchctl mps [--json path] [--one NAME]
//
// Each MPSGraph case runs in its own child process.
//
// Reason: on a host whose Metal driver does not implement the graph runtime,
// MPSGraph fails an internal assertion and the process aborts. An abort cannot
// be caught, so a single-suite run would report nothing at all after the first
// unsupported operation. Running one case per process turns that abort into a
// recorded result: the child exits non-zero, the parent reports "process
// terminated" for that case and continues with the next one.
//
// This is a statement about isolation, not about the accelerator: the aborts
// observed on this host are the driver's, and are reported as such.

enum MPSCommand {

    static func runElectron(_ name: String?) {
        let results = MPSGraphProbe.runAll()
        let filtered = name.map { n in results.filter { $0.name == n } } ?? results
        let encoder = JSONEncoder.research
        if let data = try? encoder.encode(filtered) {
            FileHandle.standardOutput.write(data)
            FileHandle.standardOutput.write(Data("\n".utf8))
        }
    }

    static func caseNames() -> [String] {
        MPSGraphProbe.caseNames
    }

    /// Run every case in a child process and merge the reports.
    static func runIsolated(identity: DeviceIdentity) -> [Report] {
        var reports: [Report] = []
        for (index, name) in caseNames().enumerated() {
            let child = Process()
            child.executableURL = URL(fileURLWithPath: CommandLine.arguments[0])
            child.arguments = ["mps", "--one", name]
            let out = Pipe()
            child.standardOutput = out
            child.standardError = FileHandle.nullDevice

            var childResults: [MPSGraphTestResult] = []
            var failure: String?
            do {
                try child.run()
                let data = out.fileHandleForReading.readDataToEndOfFile()
                child.waitUntilExit()
                if child.terminationStatus == 0 {
                    childResults = (try? JSONDecoder().decode([MPSGraphTestResult].self, from: data)) ?? []
                    if childResults.isEmpty { failure = "child produced no result" }
                } else if child.terminationReason == .uncaughtSignal {
                    failure = "process terminated by signal \(child.terminationStatus)"
                } else {
                    failure = "process exited with status \(child.terminationStatus)"
                }
            } catch {
                failure = "could not launch child: \(error.localizedDescription)"
            }

            if let failure {
                let experiment = ExperimentId(
                    id: "MP\(String(format: "%02d", index + 1))",
                    kind: "mpsgraph", title: name, computePolicy: .mpsGraphDevice
                )
                let runtime = RuntimeSection(
                    status: .failed, backendVerified: false,
                    backendEvidence: "graph runtime aborted the process",
                    thermalStateAtStart: ThermalProbe.current.rawValue,
                    thermalStateAtEnd: ThermalProbe.current.rawValue,
                    lowPowerMode: ThermalProbe.lowPowerMode
                )
                reports.append(Report(
                    device: identity.asReport(), experiment: experiment, runtime: runtime,
                    errors: [ReportError(stage: "executed", message: failure)],
                    notes: "isolated child process; MPSGraph aborts are not catchable in-process",
                    generator: GeneratorInfo(name: "ResearchCore", version: "1",
                                             hardwareKind: identity.hardwareKind)
                ))
            } else {
                reports.append(contentsOf: childResults.map { report(for: $0, identity: identity,
                                                                    index: index) })
            }
        }
        return reports
    }

    static func report(for r: MPSGraphTestResult, identity: DeviceIdentity,
                       index: Int) -> Report {
        var stages = Stages()
        stages.generated = Stage(ok: true, detail: "graph built from public API calls")
        stages.loaded = Stage(ok: r.built)
        stages.compiled = Stage(ok: r.compiled)
        stages.executed = Stage(ok: r.executed, detail: r.error)

        var errors: [ReportError] = []
        if let error = r.error {
            errors.append(ReportError(stage: r.executed ? "output" : "build", message: error))
        }
        let experiment = ExperimentId(
            id: "MP\(String(format: "%02d", index + 1))",
            kind: "mpsgraph", title: r.name, computePolicy: .mpsGraphDevice,
            precision: r.dataType == "fp16" ? .fp16 : .fp32
        )
        let correctness = r.maxAbsError.map {
            Correctness(reference: .cpuGenerated, maxAbsError: $0,
                        cosineSimilarity: r.cosineSimilarity,
                        tolerance: r.tolerance, passed: r.passed)
        }
        let runtime = RuntimeSection(
            status: r.executed ? .ok : .failed,
            // MPSGraph targets the GPU by construction, but no profiler here
            // proves the work landed there rather than on a CPU fallback.
            backendVerified: false,
            backendEvidence: r.deviceName.map {
                "Metal device: \($0), family \(r.gpuFamily ?? "unknown")"
            },
            thermalStateAtStart: ThermalProbe.current.rawValue,
            thermalStateAtEnd: ThermalProbe.current.rawValue,
            lowPowerMode: ThermalProbe.lowPowerMode
        )
        return Report(device: identity.asReport(), experiment: experiment,
                      runtime: runtime, stages: stages,
                      metrics: Metrics(firstInferenceMs: r.latencyMs, iterations: 1),
                      correctness: correctness, errors: errors,
                      generator: GeneratorInfo(name: "ResearchCore", version: "1",
                                               hardwareKind: identity.hardwareKind))
    }
}
