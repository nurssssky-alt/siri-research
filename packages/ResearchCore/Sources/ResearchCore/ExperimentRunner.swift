import Foundation
import CoreML

// Orchestration: turn one model plus one policy into one report.
//
// This is the only place that decides what a "pass" means, so the app, the CLI
// and the tests cannot disagree about it.

public struct ReferenceBundle: Codable {
    public struct Tensor: Codable {
        public var shape: [Int]
        public var values: [Float]
    }
    public var schemaVersion: Int
    public var id: String
    public var title: String?
    public var precision: String?
    public var tolerance: Double?
    public var inputs: [String: Tensor]
    public var outputs: [String: Tensor]

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case id, title, precision, tolerance, inputs, outputs
    }

    public static func load(_ url: URL) throws -> ReferenceBundle {
        let dec = JSONDecoder()
        return try dec.decode(ReferenceBundle.self, from: Data(contentsOf: url))
    }
}

public enum ExperimentRunner {

    /// One model, one policy, every stage recorded.
    /// Set RESEARCH_TRACE=1 to print each stage as it completes.
    ///
    /// A device run cannot be stepped through in a debugger without changing
    /// what is being measured, and a stalled run that prints nothing is
    /// indistinguishable from a slow one. This is the cheapest way to tell
    /// those apart.
    static func trace(_ message: @autoclosure () -> String) {
        guard ProcessInfo.processInfo.environment["RESEARCH_TRACE"] == "1" else { return }
        print("[trace] \(message())")
        fflush(stdout)
    }

    public static func runSingle(model source: URL, policy: ComputePolicy,
                                identity: DeviceIdentity,
                                settings: RunSettings = RunSettings(),
                                reference: ReferenceBundle? = nil,
                                isCancelled: @escaping () -> Bool = { false }) async -> Report {
        var stages = Stages()
        var errors: [ReportError] = []
        var metrics = Metrics(iterations: settings.iterations)
        metrics.processMemoryBytes = MemoryProbe.residentBytes()
        let thermalStart = ThermalProbe.current.rawValue

        // The artefact's own name is authoritative. Taking the id from the
        // reference collapsed M08, M08-fp16 and M08-int8 into one "M08", and
        // the five M10 steps into one "M10" — which made a comparison average
        // three different models together without saying so.
        let id = source.deletingPathExtension().lastPathComponent
        let title = reference?.title
        let precision: Precision = {
            switch reference?.precision {
            case "fp16": return .fp16
            case "int8": return .int8
            case "fp32": return .fp32
            case "mixed": return .mixed
            default: return .unknown
            }
        }()

        trace("\(id) \(policy.rawValue): start")
        var experiment = ExperimentId(
            id: id, kind: "coreml", title: title,
            computePolicy: policy, precision: precision
        )

        // Stage 1: the artefact exists and is what we think it is.
        let sourceHash = (try? SHA256.fileHash(source)) ?? ""
        experiment.modelSha256 = sourceHash.isEmpty ? nil : sourceHash
        stages.generated = Stage(ok: !sourceHash.isEmpty,
                                 detail: source.lastPathComponent)

        trace("\(id) \(policy.rawValue): compile")
                // Stage 2: compile.
        var modelURL = source
        do {
            let (prepared, ms) = try CoreMLRunner.prepare(source, into: nil)
            modelURL = prepared
            stages.compiled = Stage(ok: true, durationMs: ms)
            metrics.compileMs = ms
        } catch {
            stages.compiled = Stage(ok: false, detail: error.localizedDescription)
            errors.append(ReportError(stage: "compiled", code: String((error as NSError).code),
                                      message: error.localizedDescription,
                                      domain: (error as NSError).domain))
            return finish(identity: identity, experiment: experiment, stages: stages,
                          plan: nil, metrics: metrics, correctness: nil,
                          errors: errors, thermalStart: thermalStart)
        }

        trace("\(id) \(policy.rawValue): load")
                // Stage 3: load.
        let model: MLModel
        do {
            let started = DispatchTime.now().uptimeNanoseconds
            model = try MLModel(contentsOf: modelURL,
                                configuration: CoreMLRunner.configuration(policy))
            let ms = Double(DispatchTime.now().uptimeNanoseconds - started) / 1_000_000
            stages.loaded = Stage(ok: true, durationMs: ms)
            metrics.loadMs = ms
        } catch {
            stages.loaded = Stage(ok: false, detail: error.localizedDescription)
            errors.append(ReportError(stage: "loaded", code: String((error as NSError).code),
                                      message: error.localizedDescription,
                                      domain: (error as NSError).domain))
            return finish(identity: identity, experiment: experiment, stages: stages,
                          plan: nil, metrics: metrics, correctness: nil,
                          errors: errors, thermalStart: thermalStart)
        }

        trace("\(id) \(policy.rawValue): plan")
                // Stage 4: the plan. Absent on old OS versions, which is not a failure.
        let plan = await CoreMLRunner.inspectPlan(modelURL: modelURL, policy: policy)
        stages.planBuilt = plan.map { Stage(ok: true, detail: "\($0.totalOperations) operations") }

        trace("\(id) \(policy.rawValue): execute")
                // Stage 5: execute.
        var correctness: Correctness?
        do {
            let inputs = try makeInputs(model: model, reference: reference)
            if let reference {
                experiment.inputSha256 = SHA256.dataHash(
                    Data(reference.inputs.keys.sorted().joined(separator: ",").utf8))
                experiment.referenceSha256 = SHA256.floatHash(
                    reference.outputs.values.flatMap { $0.values })
            }
            let result = try CoreMLRunner.run(
                model: model, inputs: inputs, settings: settings,
                isCancelled: isCancelled
            )
            stages.executed = Stage(ok: true,
                                    detail: result.thermalStop.map { "stopped: \($0)" })
            metrics.firstInferenceMs = result.firstInferenceMs
            metrics.warmLatencyMs = result.warmLatencyMs
            metrics.medianLatencyMs = Metrics.median(result.warmLatencyMs)
            metrics.p95LatencyMs = Metrics.p95(result.warmLatencyMs)
            metrics.peakProcessMemoryBytes = MemoryProbe.residentBytes()

            if let reference {
                correctness = compareOutputs(result.outputs, reference: reference)
            }
        } catch CoreMLRunnerError.cancelled {
            stages.executed = Stage(ok: false, detail: "cancelled")
            errors.append(ReportError(stage: "executed", message: "cancelled by caller"))
        } catch {
            stages.executed = Stage(ok: false, detail: error.localizedDescription)
            errors.append(ReportError(stage: "executed", code: String((error as NSError).code),
                                      message: error.localizedDescription,
                                      domain: (error as NSError).domain))
        }

        return finish(identity: identity, experiment: experiment, stages: stages,
                      plan: plan, metrics: metrics, correctness: correctness,
                      errors: errors, thermalStart: thermalStart)
    }

    static func finish(identity: DeviceIdentity, experiment: ExperimentId,
                       stages: Stages, plan: ComputePlan?, metrics: Metrics,
                       correctness: Correctness?,
                       errors: [ReportError], thermalStart: String) -> Report {
        let executed = stages.executed?.ok == true
        let status: RuntimeStatus = executed ? .ok : (stages.loaded == nil && stages.compiled == nil
                                                      ? .failed : .failed)
        // Placement is not execution: backend_verified stays false until a
        // profiler shows the work landed on the accelerator. The only other
        // evidence we can offer is that the plan named the Neural Engine while
        // the policy excluded the CPU fallback.
        let planOnNeuralEngine = plan?.usesNeuralEngine == true
        let runtime = RuntimeSection(
            status: status,
            backendVerified: false,
            backendEvidence: planOnNeuralEngine
                ? "compute plan assigns \(plan!.neuralEngine)/\(plan!.totalOperations) operations to the Neural Engine; not confirmed by a profiler"
                : (plan?.isCpuOnly == true ? "compute plan is CPU-only" : nil),
            thermalStateAtStart: thermalStart,
            thermalStateAtEnd: ThermalProbe.current.rawValue,
            lowPowerMode: ThermalProbe.lowPowerMode
        )
        return Report(device: identity.asReport(), experiment: experiment,
                      runtime: runtime, stages: stages, computePlan: plan,
                      metrics: metrics, correctness: correctness, errors: errors,
                      generator: GeneratorInfo(name: "ResearchCore", version: "1",
                                               hardwareKind: identity.hardwareKind))
    }

    static func makeInputs(model: MLModel,
                           reference: ReferenceBundle?) throws -> [String: MLFeatureValue] {
        guard let reference else {
            let descriptions = model.modelDescription.inputDescriptionsByName.values
                .compactMap { $0 }
            return try CoreMLRunner.makeInputs(for: descriptions)
        }
        var inputs: [String: MLFeatureValue] = [:]
        let descriptions = model.modelDescription.inputDescriptionsByName
        for (name, tensor) in reference.inputs {
            let shape = tensor.shape.map { NSNumber(value: $0) }
            // The reference stores every value as a float; the model may still
            // declare an integer input (token ids). Take the element type from
            // the model, not from the JSON, or an int32 input silently receives
            // bit patterns it cannot read.
            let elementType = descriptions[name]?.multiArrayConstraint?.dataType ?? .float32
            let array = try MLMultiArray(shape: shape, dataType: elementType)
            for (i, v) in tensor.values.enumerated() where i < array.count {
                switch elementType {
                case .int32:
                    array[i] = NSNumber(value: Int32(v.rounded()))
                case .double:
                    array[i] = NSNumber(value: Double(v))
                default:
                    array[i] = NSNumber(value: v)
                }
            }
            inputs[name] = MLFeatureValue(multiArray: array)
        }
        return inputs
    }

    static func compareOutputs(_ outputs: [String: MLMultiArray],
                               reference: ReferenceBundle) -> Correctness? {
        var comparisons: [Correctness] = []
        // The generator writes a single reference output under the key
        // "output", while Core ML reports the last op's feature name. A single
        // reference output therefore matches a single model output by position,
        // and only an ambiguous case is skipped.
        let singlePair = reference.outputs.count == 1 && outputs.count == 1
        for (name, tensor) in reference.outputs {
            let array: MLMultiArray?
            if let named = outputs[name] {
                array = named
            } else if singlePair, name == "output" {
                array = outputs.values.first
            } else {
                array = nil
            }
            guard let array else { continue }
            let actual = Numerics.flatten(array)
            if let c = Numerics.compare(actual, tensor.values) { comparisons.append(c) }
        }
        guard !comparisons.isEmpty else { return nil }
        let maxAbs = comparisons.compactMap(\.maxAbsError).max()
        let maxRel = comparisons.compactMap(\.maxRelError).max()
        let cosine = comparisons.compactMap(\.cosineSimilarity).min()
        let tolerance = reference.tolerance ?? 1e-3
        return Correctness(reference: .cpuGenerated, maxAbsError: maxAbs,
                           maxRelError: maxRel, cosineSimilarity: cosine,
                           tolerance: tolerance,
                           passed: maxAbs.map { $0 <= tolerance })
    }

    /// Run every model in a directory under every Core ML policy. Files are
    /// matched as `<id>.mlpackage`/`.mlmodelc` with an optional
    /// `<id>.reference.json` sidecar.
    public static func runDirectory(_ dir: URL, identity: DeviceIdentity,
                                    settings: RunSettings = RunSettings(),
                                    policies: [ComputePolicy] = ComputePolicy.coreMLCases,
                                    isCancelled: @escaping () -> Bool = { false }) async -> [Report] {
        let contents = (try? FileManager.default.contentsOfDirectory(
            at: dir, includingPropertiesForKeys: nil)) ?? []
        let models = contents.filter {
            ["mlmodelc", "mlpackage"].contains($0.pathExtension)
        }.sorted { $0.lastPathComponent < $1.lastPathComponent }

        var reports: [Report] = []
        for model in models {
            if isCancelled() { break }
            let stem = model.deletingPathExtension().lastPathComponent
            let refURL = dir.appendingPathComponent("\(stem).reference.json")
            let reference = try? ReferenceBundle.load(refURL)
            for policy in policies {
                if isCancelled() || (settings.stopOnThermalPressure && ThermalProbe.mustStop) { break }
                let report = await runSingle(model: model, policy: policy,
                                             identity: identity, settings: settings,
                                             reference: reference, isCancelled: isCancelled)
                reports.append(report)
            }
        }
        return reports
    }
}
