// Load one Core ML model and report where every operation runs.
//
// This is the device-side half of the cross-device test: it answers "does the
// platform put this graph on the Neural Engine, and does the arithmetic come
// out the same" without needing Apple Intelligence, a jailbreak or any private
// API. The model is supplied by the caller, so the same binary can be run on an
// M1 Mac, an iPad with an M1 and an A14 phone and the answers compared.
//
// Reported per model: the compute units requested, the number of operations
// the plan assigns to cpu / gpu / neuralEngine, the input and output shapes,
// and the first output values and per-run latency.
//
// Usage:
//   xplat_probe <model.mlmodelc|.mlpackage> [--compute-units all|cpu|gpu|ane]
//               [--iterations N] [--json out.json]
//
// Notes:
//   * `MLComputePlan` needs macOS 14 / iOS 17; on older systems the per-op
//     section is skipped and the rest is still reported.
//   * Values are printed, not the model: no weights leave the device.

import Foundation
import CoreML

#if canImport(Darwin)
import Darwin
#endif

struct Summary: Encodable {
    var model: String
    var computeUnits: String
    var planAvailable: Bool
    var operationsByDevice: [String: Int]
    var inputShapes: [String: String]
    var outputShapes: [String: String]
    var outputValues: [String: [Float]]
    var milliseconds: [Double]
    var operatorDevices: [String: String]

    enum CodingKeys: String, CodingKey {
        case model, computeUnits, planAvailable, operationsByDevice
        case inputShapes, outputShapes, outputValues, milliseconds
        case operatorDevices
    }
}

func computeUnits(named name: String) -> MLComputeUnits {
    switch name.lowercased() {
    case "cpu": return .cpuOnly
    case "gpu": return .cpuAndGPU
    case "ane", "neuralengine": return .cpuAndNeuralEngine
    default: return .all
    }
}

func describe(_ feature: MLFeatureDescription) -> String {
    guard let constraint = feature.multiArrayConstraint else {
        return feature.type == .image ? "image" : "\(feature.type)"
    }
    let shape = constraint.shape.map { $0.stringValue }.joined(separator: "x")
    return "\(shape) \(typeName(constraint.dataType))"
}

func typeName(_ type: MLMultiArrayDataType) -> String {
    switch type {
    case .float32: return "fp32"
    case .float16: return "fp16"
    case .double: return "fp64"
    case .int32: return "int32"
    default: return "other"
    }
}

/// Deterministic input so two devices compute the same arithmetic.
func fill(_ array: MLMultiArray) {
    let count = array.count
    var state: UInt64 = 0x2545_F491_4F6C_DD1D
    for index in 0..<count {
        state = state &* 6_364_136_223_846_793_005 &+ 1_442_695_040_888_963_407
        let unit = Float((state >> 33) & 0xFFFF) / Float(0xFFFF)
        let value = (unit - 0.5) * 2.0
        // MLMultiArray converts the NSNumber to the storage type itself, so a
        // float value is enough for fp16, fp32 and fp64 alike.
        if array.dataType == .int32 {
            array[index] = NSNumber(value: Int32(value * 8))
        } else {
            array[index] = NSNumber(value: value)
        }
    }
}

func firstValues(_ array: MLMultiArray, limit: Int = 8) -> [Float] {
    let count = min(limit, array.count)
    var out: [Float] = []
    out.reserveCapacity(count)
    for index in 0..<count {
        out.append(array[index].floatValue)
    }
    return out
}

@available(macOS 14.4, iOS 17.4, tvOS 17.4, watchOS 10.4, *)
func classify(_ usage: MLComputePlan.DeviceUsage?, into counts: inout [String: Int]) {
    guard let device = usage?.preferred else {
        counts["unknown", default: 0] += 1
        return
    }
    switch device {
    case .cpu: counts["cpu", default: 0] += 1
    case .gpu: counts["gpu", default: 0] += 1
    case .neuralEngine: counts["neuralEngine", default: 0] += 1
    @unknown default: counts["unknown", default: 0] += 1
    }
}

func deviceName(_ usage: MLComputePlan.DeviceUsage?) -> String {
    guard let device = usage?.preferred else { return "unassigned" }
    switch device {
    case .cpu: return "cpu"
    case .gpu: return "gpu"
    case .neuralEngine: return "neuralEngine"
    @unknown default: return "unknown"
    }
}

@available(macOS 14.4, iOS 17.4, tvOS 17.4, watchOS 10.4, *)
func countProgram(_ plan: MLComputePlan, block: MLModelStructure.Program.Block,
                  into counts: inout [String: Int],
                  operators: inout [String: String]) {
    for operation in block.operations {
        let usage = plan.deviceUsage(for: operation)
        classify(usage, into: &counts)
        // Keep the first assignment per operator: it is enough to say which
        // device the platform prefers for that kind of work.
        if operators[operation.operatorName] == nil {
            operators[operation.operatorName] = deviceName(usage)
        }
        for nested in operation.blocks {
            countProgram(plan, block: nested, into: &counts, operators: &operators)
        }
    }
}

@available(macOS 14.4, iOS 17.4, tvOS 17.4, watchOS 10.4, *)
func deviceCounts(_ url: URL, configuration: MLModelConfiguration)
    async -> ([String: Int], [String: String])? {
    guard let plan = try? await MLComputePlan.load(contentsOf: url,
                                                   configuration: configuration) else {
        return nil
    }
    var counts: [String: Int] = ["cpu": 0, "gpu": 0, "neuralEngine": 0, "unknown": 0]
    var operators: [String: String] = [:]
    switch plan.modelStructure {
    case .program(let program):
        for function in program.functions.values {
            countProgram(plan, block: function.block, into: &counts, operators: &operators)
        }
    case .neuralNetwork(let network):
        for layer in network.layers {
            classify(plan.deviceUsage(for: layer), into: &counts)
            if operators[layer.name] == nil {
                operators[layer.name] = deviceName(plan.deviceUsage(for: layer))
            }
        }
    default:
        return nil
    }
    return (counts, operators)
}

func main() -> Int32 {
    let arguments = Array(CommandLine.arguments.dropFirst())
    var unitsName = "all"
    var iterations = 3
    var jsonPath: String?
    var modelPath: String?

    var index = 0
    while index < arguments.count {
        let argument = arguments[index]
        switch argument {
        case "--compute-units":
            index += 1
            if index < arguments.count { unitsName = arguments[index] }
        case "--iterations":
            index += 1
            if index < arguments.count { iterations = Int(arguments[index]) ?? 3 }
        case "--json":
            index += 1
            if index < arguments.count { jsonPath = arguments[index] }
        default:
            modelPath = argument
        }
        index += 1
    }

    guard let path = modelPath else {
        FileHandle.standardError.write(
            Data("usage: xplat_probe <model> [--compute-units all|cpu|gpu|ane] [--iterations N]\n"
                .utf8))
        return 2
    }

    let url = URL(fileURLWithPath: path)
    let configuration = MLModelConfiguration()
    configuration.computeUnits = computeUnits(named: unitsName)

    let model: MLModel
    do {
        model = try MLModel(contentsOf: url, configuration: configuration)
    } catch {
        FileHandle.standardError.write(Data("load failed: \(error)\n".utf8))
        return 3
    }

    let description = model.modelDescription
    var inputShapes: [String: String] = [:]
    for (name, feature) in description.inputDescriptionsByName {
        inputShapes[name] = describe(feature)
    }
    var outputShapes: [String: String] = [:]
    for (name, feature) in description.outputDescriptionsByName {
        outputShapes[name] = describe(feature)
    }

    var provider: MLFeatureProvider = try! MLDictionaryFeatureProvider(dictionary: [:])
    var inputs: [String: MLFeatureValue] = [:]
    for (name, feature) in description.inputDescriptionsByName {
        guard let constraint = feature.multiArrayConstraint else { continue }
        guard let array = try? MLMultiArray(shape: constraint.shape,
                                            dataType: constraint.dataType) else { continue }
        fill(array)
        inputs[name] = MLFeatureValue(multiArray: array)
    }
    if !inputs.isEmpty {
        provider = try! MLDictionaryFeatureProvider(dictionary: inputs)
    }

    var timings: [Double] = []
    var outputValues: [String: [Float]] = [:]
    for _ in 0..<max(1, iterations) {
        let start = DispatchTime.now().uptimeNanoseconds
        guard let result = try? model.prediction(from: provider) else {
            FileHandle.standardError.write(Data("prediction failed\n".utf8))
            return 4
        }
        let elapsed = Double(DispatchTime.now().uptimeNanoseconds - start) / 1_000_000.0
        timings.append((elapsed * 1000).rounded() / 1000)
        for name in result.featureNames.sorted() {
            guard let value = result.featureValue(for: name),
                  let array = value.multiArrayValue, outputValues[name] == nil else { continue }
            outputValues[name] = firstValues(array)
        }
    }

    var counts: [String: Int] = [:]
    var operators: [String: String] = [:]
    var planAvailable = false
    if #available(macOS 14.4, iOS 17.4, tvOS 17.4, watchOS 10.4, *) {
        let semaphore = DispatchSemaphore(value: 0)
        Task {
            if let (devices, ops) = await deviceCounts(url, configuration: configuration) {
                counts = devices
                operators = ops
                planAvailable = true
            }
            semaphore.signal()
        }
        semaphore.wait()
    }

    let summary = Summary(model: url.deletingPathExtension().lastPathComponent,
                          computeUnits: unitsName,
                          planAvailable: planAvailable,
                          operationsByDevice: counts,
                          inputShapes: inputShapes,
                          outputShapes: outputShapes,
                          outputValues: outputValues,
                          milliseconds: timings,
                          operatorDevices: operators)

    let encoder = JSONEncoder()
    encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
    let data = (try? encoder.encode(summary)) ?? Data()
    if let jsonPath = jsonPath {
        try? data.write(to: URL(fileURLWithPath: jsonPath))
    } else {
        FileHandle.standardOutput.write(data)
        FileHandle.standardOutput.write(Data("\n".utf8))
    }
    return 0
}

exit(main())
