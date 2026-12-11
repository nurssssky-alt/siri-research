import Foundation
import CoreML
import CryptoKit

// The Core ML half of the lab: compile, load, plan, run, measure.
//
// Every step is reported separately because they fail for different reasons and
// only the last two say anything about the accelerator. A model that compiles
// and loads has told you the file is well-formed; it has not told you the graph
// runs on the Neural Engine, and it has not told you the arithmetic is right.

public struct ModelArtifact {
    public var url: URL
    public var sha256: String
    public init(url: URL) throws {
        self.url = url
        self.sha256 = try SHA256.fileHash(url)
    }
}

public enum SHA256 {
    /// Hash a file, or a directory of files the way an .mlpackage is laid out.
    ///
    /// A directory hash covers relative paths as well as bytes, sorted by path,
    /// so two .mlpackage bundles hash equal only when they hold the same files
    /// with the same contents. This mirrors scripts/generate_test_models.py, so
    /// the manifest's hash and the report's hash can be compared directly.
    public static func fileHash(_ url: URL) throws -> String {
        var isDirectory: ObjCBool = false
        guard FileManager.default.fileExists(atPath: url.path, isDirectory: &isDirectory) else {
            throw CocoaError(.fileNoSuchFile)
        }
        var hasher = SHA256Hasher()
        if isDirectory.boolValue {
            let base = url.standardizedFileURL.path
            let enumerator = FileManager.default.enumerator(
                at: url, includingPropertiesForKeys: [.isRegularFileKey],
                options: [.skipsHiddenFiles]
            )
            var files: [(relative: String, url: URL)] = []
            while let child = enumerator?.nextObject() as? URL {
                guard (try? child.resourceValues(forKeys: [.isRegularFileKey]))?.isRegularFile == true
                else { continue }
                var relative = child.standardizedFileURL.path
                if relative.hasPrefix(base) { relative.removeFirst(base.count) }
                files.append((relative.hasPrefix("/") ? String(relative.dropFirst()) : relative, child))
            }
            for file in files.sorted(by: { $0.relative < $1.relative }) {
                hasher.update(Data(file.relative.utf8))
                hasher.update(try Data(contentsOf: file.url, options: .mappedIfSafe))
            }
        } else {
            let handle = try FileHandle(forReadingFrom: url)
            defer { try? handle.close() }
            while autoreleasepool(invoking: { () -> Bool in
                let chunk = try? handle.read(upToCount: 1 << 20)
                guard let chunk, !chunk.isEmpty else { return false }
                hasher.update(chunk)
                return true
            }) {}
        }
        return hasher.finalize()
    }

    public static func dataHash(_ data: Data) -> String {
        var h = SHA256Hasher()
        h.update(data)
        return h.finalize()
    }

    /// Stable hash of a float array: the bytes of the values in order, so two
    /// runs that produce the same numbers hash the same regardless of printing.
    public static func floatHash(_ values: [Float]) -> String {
        var hasher = SHA256Hasher()
        var le = values.map { $0.bitPattern.littleEndian }
        le.withUnsafeBufferPointer { buf in
            hasher.update(UnsafeRawBufferPointer(buf).baseAddress!, count: buf.count * 4)
        }
        return hasher.finalize()
    }
}

private struct SHA256Hasher {
    private var inner = CryptoKit.SHA256()
    mutating func update(_ data: Data) { inner.update(data: data) }
    mutating func update(_ bytes: UnsafeRawPointer, count: Int) {
        inner.update(bufferPointer: UnsafeRawBufferPointer(start: bytes, count: count))
    }
    mutating func finalize() -> String {
        inner.finalize().map { String(format: "%02x", $0) }.joined()
    }
}

public struct RunSettings {
    public var iterations: Int
    public var warmupIterations: Int
    public var stopOnThermalPressure: Bool
    public init(iterations: Int = 20, warmupIterations: Int = 2,
                stopOnThermalPressure: Bool = true) {
        self.iterations = iterations
        self.warmupIterations = warmupIterations
        self.stopOnThermalPressure = stopOnThermalPressure
    }
}

public struct PredictionResult {
    public var outputs: [String: MLMultiArray]
    public var firstInferenceMs: Double
    public var warmLatencyMs: [Double]
    public var cancelled: Bool
    public var thermalStop: String?
}

public enum CoreMLRunnerError: Error, LocalizedError {
    case cancelled
    case thermalStop(String)
    case noInputFeature(String)

    public var errorDescription: String? {
        switch self {
        case .cancelled: return "cancelled by caller"
        case .thermalStop(let s): return "thermal state reached \(s); run stopped early"
        case .noInputFeature(let n): return "model has no feature named \(n)"
        }
    }
}

public enum CoreMLRunner {

    /// Compile a source model (.mlpackage or .mlmodel) or return an already
    /// compiled .mlmodelc unchanged. Compilation is timed separately because on
    /// device it is often the most expensive step and it happens once.
    public static func prepare(_ source: URL, into directory: URL?) throws -> (URL, Double) {
        let started = DispatchTime.now().uptimeNanoseconds
        defer { }
        if source.pathExtension == "mlmodelc" {
            return (source, 0)
        }
        let compiled = try MLModel.compileModel(at: source)
        let ms = Double(DispatchTime.now().uptimeNanoseconds - started) / 1_000_000
        if let directory {
            let dest = directory.appendingPathComponent(compiled.lastPathComponent)
            try? FileManager.default.removeItem(at: dest)
            try FileManager.default.copyItem(at: compiled, to: dest)
            return (dest, ms)
        }
        return (compiled, ms)
    }

    public static func configuration(_ policy: ComputePolicy) -> MLModelConfiguration {
        let cfg = MLModelConfiguration()
        cfg.computeUnits = {
            switch policy {
            case .cpuOnly: return .cpuOnly
            case .cpuAndGPU: return .cpuAndGPU
            case .cpuAndNeuralEngine: return .cpuAndNeuralEngine
            case .all: return .all
            case .mpsGraphDevice: return .all
            }
        }()
        return cfg
    }

    /// Ask the model where it intends to run each operation. Available from
    /// iOS 17.4 / macOS 14.4; on anything older the caller gets nil and must
    /// report the plan as unavailable rather than as an empty plan.
    public static func inspectPlan(modelURL: URL, policy: ComputePolicy) async -> ComputePlan? {
        guard #available(iOS 17.4, macOS 14.4, *) else { return nil }
        do {
            let plan = try await MLComputePlan.load(
                contentsOf: modelURL,
                configuration: configuration(policy)
            )
            guard case let .program(program) = plan.modelStructure,
                  let main = program.functions["main"] else {
                return nil
            }
            var counts: [Backend: Int] = [:]
            var operators: [String: OperatorPlacement] = [:]
            // `const` nodes carry weights, not computation. Counting them as
            // unassigned would make every plan look partly unplaced.
            let constantOperators: Set<String> = ["const"]

            // A program block nests: an op may own blocks, whose operations
            // count toward the same totals.
            func walk(_ block: MLModelStructure.Program.Block) {
                for operation in block.operations {
                    let usage = plan.deviceUsage(for: operation)
                    let preferred = Self.backend(of: usage?.preferred)
                    let supported = (usage?.supported ?? []).map(Self.backend(of:))
                    let name = operation.operatorName
                    if !constantOperators.contains(name) {
                        counts[preferred, default: 0] += 1
                    }
                    if var existing = operators[name] {
                        existing.count += 1
                        for s in supported where !existing.supported.contains(s) {
                            existing.supported.append(s)
                        }
                        if existing.preferred == .unassigned { existing.preferred = preferred }
                        operators[name] = existing
                    } else {
                        operators[name] = OperatorPlacement(
                            preferred: preferred,
                            supported: supported.isEmpty ? [preferred] : supported,
                            count: 1
                        )
                    }
                    for nested in operation.blocks { walk(nested) }
                }
            }
            walk(main.block)

            let total = counts.values.reduce(0, +)
            return ComputePlan(
                totalOperations: total,
                cpu: counts[.cpu] ?? 0,
                gpu: counts[.gpu] ?? 0,
                neuralEngine: counts[.neuralEngine] ?? 0,
                unassigned: (counts[.unassigned] ?? 0) + (counts[.unknown] ?? 0),
                operators: operators.isEmpty ? nil : operators
            )
        } catch {
            return nil
        }
    }

    /// `MLComputeDevice` is an enum of the three device kinds, so a missing
    /// usage is the only ambiguous case, and it maps to `unassigned`.
    @available(iOS 17.4, macOS 14.4, *)
    static func backend(of device: MLComputeDevice?) -> Backend {
        guard let device else { return .unassigned }
        switch device {
        case .cpu: return .cpu
        case .gpu: return .gpu
        case .neuralEngine: return .neuralEngine
        @unknown default: return .unknown
        }
    }

    /// Deterministic fake input for a feature description: a fixed seed drives
    /// every element, so the same model gets the same input on A14 and on M1.
    public static func makeInputs(for descriptions: [MLFeatureDescription],
                                 seed: UInt64 = 0x5EED_1234) throws -> [String: MLFeatureValue] {
        var inputs: [String: MLFeatureValue] = [:]
        for desc in descriptions where desc.type == .multiArray {
            guard let constraint = desc.multiArrayConstraint else { continue }
            let shape = constraint.shape
            let count = shape.reduce(1) { $0 * $1.intValue }
            let array = try MLMultiArray(shape: shape, dataType: constraint.dataType)
            var state = seed &+ UInt64(desc.name.hashValue.magnitude & 0xFFFF)
            for i in 0..<count {
                state = state &* 6364136223846793005 &+ 1442695040888963407
                let unit = Float((state >> 11) & 0xFFFF) / 65535.0 - 0.5  // [-0.5, 0.5)
                let value = NSNumber(value: unit)
                if constraint.dataType == .double {
                    array[i] = NSNumber(value: Double(unit))
                } else {
                    array[i] = value
                }
            }
            inputs[desc.name] = MLFeatureValue(multiArray: array)
        }
        return inputs
    }

    /// Run the model for warmup + N iterations, stopping on cancellation or on
    /// a thermal state that would corrupt the measurements.
    public static func run(model: MLModel,
                           inputs: [String: MLFeatureValue],
                           settings: RunSettings,
                           isCancelled: () -> Bool = { false },
                           progress: ((Int, Int) -> Void)? = nil) throws -> PredictionResult {
        guard let provider = try? MLDictionaryFeatureProvider(dictionary: inputs) else {
            throw CoreMLRunnerError.noInputFeature(inputs.keys.sorted().joined(separator: ","))
        }

        // The first call includes lazy preparation; it is reported on its own
        // and excluded from the warm statistics.
        let firstStarted = DispatchTime.now().uptimeNanoseconds
        _ = try model.prediction(from: provider)
        let firstMs = Double(DispatchTime.now().uptimeNanoseconds - firstStarted) / 1_000_000

        var latencies: [Double] = []
        var outputs: [String: MLMultiArray] = [:]
        for _ in 0..<settings.warmupIterations {
            _ = try model.prediction(from: provider)
        }
        for i in 0..<settings.iterations {
            if isCancelled() { throw CoreMLRunnerError.cancelled }
            if settings.stopOnThermalPressure, ThermalProbe.mustStop {
                return PredictionResult(outputs: outputs, firstInferenceMs: firstMs,
                                        warmLatencyMs: latencies,
                                        cancelled: false,
                                        thermalStop: ThermalProbe.current.rawValue)
            }
            let start = DispatchTime.now().uptimeNanoseconds
            let out = try model.prediction(from: provider)
            latencies.append(Double(DispatchTime.now().uptimeNanoseconds - start) / 1_000_000)
            if i == settings.iterations - 1 {
                for (name, value) in out.featureNames.compactMap({ n in
                    out.featureValue(for: n)?.multiArrayValue.map { (n, $0) }
                }) {
                    outputs[name] = value
                }
            }
            progress?(i + 1, settings.iterations)
        }
        return PredictionResult(outputs: outputs, firstInferenceMs: firstMs,
                                warmLatencyMs: latencies, cancelled: false, thermalStop: nil)
    }
}

// MARK: - Numerical comparison

public enum Numerics {
    /// Element-wise comparison against a reference of the same length. A length
    /// mismatch is an error, not a silently truncated comparison.
    public static func compare(_ actual: [Float], _ reference: [Float]) -> Correctness? {
        guard actual.count == reference.count, !actual.isEmpty else { return nil }
        var maxAbs: Float = 0
        var maxRel: Float = 0
        var dot: Double = 0
        var na: Double = 0
        var nr: Double = 0
        for i in 0..<actual.count {
            let a = actual[i], r = reference[i]
            let diff = abs(a - r)
            maxAbs = max(maxAbs, diff)
            let denom = max(abs(r), 1e-6)
            maxRel = max(maxRel, diff / denom)
            dot += Double(a) * Double(r)
            na += Double(a) * Double(a)
            nr += Double(r) * Double(r)
        }
        let cosine = (na > 0 && nr > 0) ? dot / (na.squareRoot() * nr.squareRoot()) : nil
        return Correctness(reference: .cpuGenerated, maxAbsError: Double(maxAbs),
                           maxRelError: Double(maxRel), cosineSimilarity: cosine,
                           tolerance: nil, passed: nil)
    }

    /// Read an MLMultiArray into element order.
    ///
    /// `MLMultiArray` may pad rows: an array of shape [1, 8, 24] can sit in a
    /// buffer with a 32-element row pitch, and `strides` reports that. Reading
    /// `dataPointer` linearly then permutes every row after the first, and
    /// `array[i]` cannot be used to walk it because its subscript is bounded by
    /// the logical element count, not the buffer. So the walk goes through the
    /// raw pointer with the reported strides.
    public static func flatten(_ array: MLMultiArray) -> [Float] {
        let shape = array.shape.map { $0.intValue }
        let strides = array.strides.map { $0.intValue }
        let count = array.count
        guard shape.count == strides.count, count > 0 else { return [] }

        // Highest reachable element index, used to bound the pointer.
        var span = 1
        for d in 0..<shape.count where shape[d] > 0 {
            span += (shape[d] - 1) * max(strides[d], 0)
        }
        guard span > 0 else { return [] }

        var out = [Float](repeating: 0, count: count)
        let base = array.dataPointer
        var index = [Int](repeating: 0, count: shape.count)

        switch array.dataType {
        case .double:
            let p = base.bindMemory(to: Double.self, capacity: span)
            for flat in 0..<count {
                out[flat] = Float(p[offset(index, strides)])
                advance(&index, shape)
            }
        case .float32:
            let p = base.bindMemory(to: Float.self, capacity: span)
            for flat in 0..<count {
                out[flat] = p[offset(index, strides)]
                advance(&index, shape)
            }
        case .float16:
            let p = base.bindMemory(to: UInt16.self, capacity: span)
            for flat in 0..<count {
                out[flat] = Half.toFloat(p[offset(index, strides)])
                advance(&index, shape)
            }
        case .int32:
            let p = base.bindMemory(to: Int32.self, capacity: span)
            for flat in 0..<count {
                out[flat] = Float(p[offset(index, strides)])
                advance(&index, shape)
            }
        @unknown default:
            return []
        }
        return out
    }

    @inline(__always)
    static func offset(_ index: [Int], _ strides: [Int]) -> Int {
        var o = 0
        for d in 0..<index.count { o += index[d] * strides[d] }
        return o
    }

    @inline(__always)
    static func advance(_ index: inout [Int], _ shape: [Int]) {
        var d = shape.count - 1
        while d >= 0 {
            index[d] += 1
            if index[d] < shape[d] { return }
            index[d] = 0
            d -= 1
        }
    }

}
