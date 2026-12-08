// coreml_load.swift - load a compiled .mlmodelc, report device usage, run once.
//
// Usage: coreml_load <model.mlmodelc> <cpu|gpu|ane|all>
//
// Loading an ML Program makes Core ML specialize it for the current hardware.
// After the run the model directory may contain
//   model.specialization.bundle/<PLATFORM>.bundle/...
// where <PLATFORM> is the E5 platform name of this machine (H13, H13G, ...,
// universal, jit). That directory name is the empirical answer to the question
// "which E5 architecture does this SoC belong to".
//
// Output: tab separated key/value lines. "op.<device>.<opname>" rows form a
// device-usage histogram for the model.
import Foundation
import CoreML

func out(_ key: String, _ value: Any) { print("\(key)\t\(value)") }

let args = CommandLine.arguments
guard args.count >= 3 else {
    out("error", "usage: coreml_load <model.mlmodelc> <cpu|gpu|ane|all>")
    exit(2)
}
let url = URL(fileURLWithPath: args[1])
let mode = args[2]

let config = MLModelConfiguration()
switch mode {
case "cpu": config.computeUnits = .cpuOnly
case "gpu": config.computeUnits = .cpuAndGPU
case "ane": config.computeUnits = .cpuAndNeuralEngine
default:    config.computeUnits = .all
}
out("compute_units", mode)

// 1. Compute plan: which device Core ML picks for every operation.
if #available(macOS 14.4, *) {
    let sem = DispatchSemaphore(value: 0)
    Task {
        do {
            let plan = try await MLComputePlan.load(contentsOf: url, configuration: config)
            if case let .program(program) = plan.modelStructure {
                var histogram: [String: Int] = [:]
                for (_, function) in program.functions {
                    walk(function.block, plan: plan, histogram: &histogram, depth: 0)
                }
                for (key, value) in histogram.sorted(by: { $0.key < $1.key }) {
                    out("op.\(key)", value)
                }
                out("plan.operation_count", histogram.values.reduce(0, +))
            } else {
                out("plan.available", "no-program-structure")
            }
        } catch {
            out("plan.error", error.localizedDescription)
        }
        sem.signal()
    }
    sem.wait()
} else {
    out("plan.available", "requires-macos14.4")
}

// 2. Load the model (this triggers hardware specialization) and run one pass.
do {
    let model = try MLModel(contentsOf: url, configuration: config)
    out("model.loaded", "true")
    guard let description = model.modelDescription.inputDescriptionsByName.first,
          let constraint = description.value.multiArrayConstraint else {
        out("model.predict", "skipped-no-multiarray-input")
        exit(0)
    }
    let lengths = constraint.shape.map { $0.intValue }
    let input = try MLMultiArray(shape: lengths as [NSNumber], dataType: .float32)
    for index in 0..<input.count { input[index] = NSNumber(value: Float(index % 7) / 7.0) }
    let provider = try MLDictionaryFeatureProvider(
        dictionary: [description.key: MLFeatureValue(multiArray: input)])
    let start = Date()
    _ = try model.prediction(from: provider)
    out("model.predict_seconds", String(format: "%.6f", Date().timeIntervalSince(start)))
} catch {
    out("model.loaded", "false")
    out("model.error", error.localizedDescription)
}

// Recursively walk a program block, counting the preferred device per op.
@available(macOS 14.4, *)
func walk(_ block: MLModelStructure.Program.Block,
          plan: MLComputePlan,
          histogram: inout [String: Int],
          depth: Int) {
    if depth > 32 { return }
    for operation in block.operations {
        let name = operation.operatorName
        var device = "unknown"
        if let usage = plan.deviceUsage(for: operation) {
            switch usage.preferred {
            case .neuralEngine: device = "ne"
            case .gpu:          device = "gpu"
            case .cpu:          device = "cpu"
            @unknown default:   device = "other"
            }
        }
        histogram["\(device).\(name)", default: 0] += 1
        for nested in operation.blocks {
            walk(nested, plan: plan, histogram: &histogram, depth: depth + 1)
        }
    }
}
