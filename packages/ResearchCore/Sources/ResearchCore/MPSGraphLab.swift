import Foundation
import Metal
import MetalPerformanceShadersGraph

// MPSGraph tests, separate from Core ML on purpose.
//
// The previous diagnostics on the phone contain a crash in
// TGOnDeviceInferenceProviderService near MPSGraph. This suite does not try to
// reproduce that crash and does not feed the system's own graphs. It builds
// small graphs from public API calls, keeps every tensor tiny, checks the
// arithmetic against a CPU reference computed in plain Swift, and records a
// failure as a failure. If a graph cannot be built or run on this device, that
// is the finding.

public struct MPSGraphTestResult: Codable {
    public var name: String
    public var built: Bool
    public var compiled: Bool
    public var executed: Bool
    public var gpuFamily: String?
    public var deviceName: String?
    public var dataType: String
    public var maxAbsError: Double?
    public var cosineSimilarity: Double?
    public var tolerance: Double
    public var passed: Bool?
    public var latencyMs: Double?
    public var error: String?
}

public enum MPSGraphProbe {

    public static var gpuFamily: String? {
        guard let device = MTLCreateSystemDefaultDevice() else { return nil }
        if device.supportsFamily(.apple9) { return "apple9" }
        if device.supportsFamily(.apple8) { return "apple8" }
        if device.supportsFamily(.apple7) { return "apple7" }
        if device.supportsFamily(.mac2) { return "mac2" }
        if device.supportsFamily(.common3) { return "common3" }
        return "unknown"
    }

    public static var deviceName: String? { MTLCreateSystemDefaultDevice()?.name }

    /// How many test families this device can attempt at all, as a coarse
    /// capability statement separate from any single test result.
    public static var capabilities: [String: Bool] {
        guard let device = MTLCreateSystemDefaultDevice() else { return [:] }
        return [
            "metal_device": true,
            "apple7": device.supportsFamily(.apple7),
            "apple8": device.supportsFamily(.apple8),
            "apple9": device.supportsFamily(.apple9),
            "mac2": device.supportsFamily(.mac2),
            "simulator": isSimulator,
        ]
    }

    public static var isSimulator: Bool {
        #if targetEnvironment(simulator)
        return true
        #else
        return false
        #endif
    }

    // MARK: - Deterministic data and CPU references

    /// A deterministic pseudo-random matrix, identical on every device.
    public static func matrix(_ count: Int, seed: UInt64) -> [Float] {
        var state = seed
        var out = [Float]()
        out.reserveCapacity(count)
        for _ in 0..<count {
            state = state &* 6364136223846793005 &+ 1442695040888963407
            out.append(Float((state >> 11) & 0xFFFF) / 65535.0 - 0.5)
        }
        return out
    }

    public static func cpuMatMul(_ a: [Float], _ b: [Float], m: Int, k: Int, n: Int) -> [Float] {
        var out = [Float](repeating: 0, count: m * n)
        for i in 0..<m {
            for j in 0..<n {
                var acc: Float = 0
                for p in 0..<k { acc += a[i * k + p] * b[p * n + j] }
                out[i * n + j] = acc
            }
        }
        return out
    }

    public static func cpuSoftmax(_ x: [Float]) -> [Float] {
        guard let mx = x.max() else { return x }
        let exps = x.map { exp($0 - mx) }
        let sum = exps.reduce(0, +)
        return exps.map { $0 / sum }
    }

    public static func cpuLayerNorm(_ x: [Float], eps: Float = 1e-5) -> [Float] {
        let mean = x.reduce(0, +) / Float(x.count)
        let variance = x.map { ($0 - mean) * ($0 - mean) }.reduce(0, +) / Float(x.count)
        let denom = (variance + eps).squareRoot()
        return x.map { ($0 - mean) / denom }
    }

    public static func cpuRMSNorm(_ x: [Float], eps: Float = 1e-5) -> [Float] {
        let ms = x.map { $0 * $0 }.reduce(0, +) / Float(x.count)
        let denom = (ms + eps).squareRoot()
        return x.map { $0 / denom }
    }

    public static func cpuAttention(_ q: [Float], _ k: [Float], _ v: [Float],
                                    seq: Int, dim: Int) -> [Float] {
        var out = [Float](repeating: 0, count: seq * dim)
        let scale = 1.0 / Float(dim).squareRoot()
        for i in 0..<seq {
            var row = [Float](repeating: 0, count: seq)
            for j in 0..<seq {
                var acc: Float = 0
                for p in 0..<dim { acc += q[i * dim + p] * k[j * dim + p] }
                row[j] = acc * scale
            }
            let probs = cpuSoftmax(row)
            for d in 0..<dim {
                var acc: Float = 0
                for j in 0..<seq { acc += probs[j] * v[j * dim + d] }
                out[i * dim + d] = acc
            }
        }
        return out
    }

    static func compare(_ actual: [Float], _ expected: [Float],
                        tolerance: Double) -> (Double, Double, Bool)? {
        guard actual.count == expected.count, !actual.isEmpty else { return nil }
        var maxAbs: Float = 0
        var dot: Double = 0, na: Double = 0, nb: Double = 0
        for i in 0..<actual.count {
            maxAbs = max(maxAbs, abs(actual[i] - expected[i]))
            dot += Double(actual[i]) * Double(expected[i])
            na += Double(actual[i]) * Double(actual[i])
            nb += Double(expected[i]) * Double(expected[i])
        }
        let cosine = (na > 0 && nb > 0) ? dot / (na.squareRoot() * nb.squareRoot()) : 1.0
        return (Double(maxAbs), cosine, Double(maxAbs) <= tolerance)
    }

    // MARK: - One graph

    struct Case {
        var name: String
        var dataType: MPSDataType
        var tolerance: Double
        var inputs: [(name: String, shape: [Int], values: [Float])]
        var outputShape: [Int]
        var build: (MPSGraph) -> MPSGraphTensor
        var reference: () -> [Float]
    }

    /// Run one case. Build, compile and execute are recorded separately: a graph
    /// that builds is not a graph that compiles, and a graph that compiles is
    /// not a graph that produces the right numbers.
    static func run(_ c: Case) -> MPSGraphTestResult {
        var result = MPSGraphTestResult(
            name: c.name, built: false, compiled: false, executed: false,
            gpuFamily: gpuFamily, deviceName: deviceName,
            dataType: c.dataType == .float16 ? "fp16" : "fp32",
            tolerance: c.tolerance
        )
        guard let metal = MTLCreateSystemDefaultDevice() else {
            result.error = "no Metal device"
            return result
        }
        let graphDevice = MPSGraphDevice(mtlDevice: metal)
        let graph = MPSGraph()

        // Build.
        let output = c.build(graph)
        let placeholders = c.inputs.map { input in
            graph.placeholder(shape: input.shape.map(NSNumber.init),
                              dataType: c.dataType, name: input.name)
        }
        result.built = true

        var feeds: [MPSGraphTensor: MPSGraphTensorData] = [:]
        for (i, input) in c.inputs.enumerated() {
            let data: Data
            if c.dataType == .float16 {
                let halves = input.values.asHalfBits
                data = halves.withUnsafeBufferPointer { Data(buffer: $0) }
            } else {
                data = input.values.withUnsafeBufferPointer { Data(buffer: $0) }
            }
            feeds[placeholders[i]] = MPSGraphTensorData(
                device: graphDevice, data: data,
                shape: input.shape.map(NSNumber.init), dataType: c.dataType
            )
        }

        // Compile.
        _ = graph.compile(
            with: graphDevice,
            feeds: feeds.mapValues { MPSGraphShapedType(shape: $0.shape ?? [], dataType: c.dataType) },
            targetTensors: [output], targetOperations: nil, compilationDescriptor: nil
        )
        result.compiled = true

        // Execute.
        let started = DispatchTime.now().uptimeNanoseconds
        let results: [MPSGraphTensor: MPSGraphTensorData]
        do {
            results = graph.run(feeds: feeds, targetTensors: [output],
                                targetOperations: nil)
        } catch {
            result.error = "run failed: \(error.localizedDescription)"
            return result
        }
        result.latencyMs = Double(DispatchTime.now().uptimeNanoseconds - started) / 1_000_000
        result.executed = true

        guard let tensorData = results[output] else {
            result.error = "no output tensor data"
            return result
        }
        let ndarray = tensorData.mpsndarray()
        let count = c.outputShape.reduce(1, *)
        var actual = [Float](repeating: 0, count: count)
        if c.dataType == .float16 {
            var halves = [UInt16](repeating: 0, count: count)
            halves.withUnsafeMutableBytes { ndarray.readBytes($0.baseAddress!, strideBytes: nil) }
            actual = halves.asFloats
        } else {
            actual.withUnsafeMutableBytes { ndarray.readBytes($0.baseAddress!, strideBytes: nil) }
        }

        let expected = c.reference()
        if let (maxAbs, cosine, passed) = compare(actual, expected, tolerance: c.tolerance) {
            result.maxAbsError = maxAbs
            result.cosineSimilarity = cosine
            result.passed = passed
        } else {
            result.error = "output length \(actual.count) != reference \(expected.count)"
        }
        return result
    }

    // MARK: - The suite

    /// Names of every case, in the order they run. The CLI uses this to give
    /// each case its own process, so one aborting graph cannot hide the rest.
    public static var caseNames: [String] {
        ["matmul", "batched_matmul", "softmax", "layer_norm", "rms_norm",
         "attention", "reshape_broadcast", "fp16_arithmetic"]
    }

    public static func runAll() -> [MPSGraphTestResult] {
        var results: [MPSGraphTestResult] = []

        let m = 16, k = 32, n = 8
        let a = matrix(m * k, seed: 1), b = matrix(k * n, seed: 2)
        results.append(run(Case(
            name: "matmul", dataType: .float32, tolerance: 0.02,
            inputs: [("a", [m, k], a), ("b", [k, n], b)],
            outputShape: [m, n],
            build: { g in
                let pa = g.placeholder(shape: [m, k].map(NSNumber.init), dataType: .float32, name: "a")
                let pb = g.placeholder(shape: [k, n].map(NSNumber.init), dataType: .float32, name: "b")
                return g.matrixMultiplication(primary: pa, secondary: pb, name: "mm")
            },
            reference: { cpuMatMul(a, b, m: m, k: k, n: n) }
        )))

        let batch = 4
        let ba = matrix(batch * m * k, seed: 3), bb = matrix(batch * k * n, seed: 4)
        results.append(run(Case(
            name: "batched_matmul", dataType: .float32, tolerance: 0.02,
            inputs: [("a", [batch, m, k], ba), ("b", [batch, k, n], bb)],
            outputShape: [batch, m, n],
            build: { g in
                let pa = g.placeholder(shape: [batch, m, k].map(NSNumber.init), dataType: .float32, name: "a")
                let pb = g.placeholder(shape: [batch, k, n].map(NSNumber.init), dataType: .float32, name: "b")
                return g.matrixMultiplication(primary: pa, secondary: pb, name: "bmm")
            },
            reference: {
                var out = [Float]()
                for i in 0..<batch {
                    let sa = Array(ba[(i * m * k)..<((i + 1) * m * k)])
                    let sb = Array(bb[(i * k * n)..<((i + 1) * k * n)])
                    out += cpuMatMul(sa, sb, m: m, k: k, n: n)
                }
                return out
            }
        )))

        let softIn = matrix(64, seed: 5)
        results.append(run(Case(
            name: "softmax", dataType: .float32, tolerance: 2e-3,
            inputs: [("x", [1, 64], softIn)],
            outputShape: [1, 64],
            build: { g in
                let p = g.placeholder(shape: [1, 64].map(NSNumber.init), dataType: .float32, name: "x")
                return g.softMax(with: p, axis: 1, name: "sm")
            },
            reference: { cpuSoftmax(softIn) }
        )))

        let lnIn = matrix(64, seed: 6)
        results.append(run(Case(
            name: "layer_norm", dataType: .float32, tolerance: 4e-3,
            inputs: [("x", [1, 64], lnIn)],
            outputShape: [1, 64],
            build: { g in
                let p = g.placeholder(shape: [1, 64].map(NSNumber.init), dataType: .float32, name: "x")
                let mean = g.mean(of: p, axes: [1], name: "mean")
                let centered = g.subtraction(p, mean, name: "center")
                let sq = g.square(with: centered, name: "sq")
                let variance = g.mean(of: sq, axes: [1], name: "var")
                let eps = g.constant(1e-5, dataType: .float32)
                let denom = g.squareRoot(with: g.addition(variance, eps, name: "var_eps"), name: "sd")
                return g.division(centered, denom, name: "ln")
            },
            reference: { cpuLayerNorm(lnIn) }
        )))

        let rmsIn = matrix(64, seed: 7)
        results.append(run(Case(
            name: "rms_norm", dataType: .float32, tolerance: 4e-3,
            inputs: [("x", [1, 64], rmsIn)],
            outputShape: [1, 64],
            build: { g in
                let p = g.placeholder(shape: [1, 64].map(NSNumber.init), dataType: .float32, name: "x")
                let sq = g.square(with: p, name: "sq")
                let ms = g.mean(of: sq, axes: [1], name: "ms")
                let eps = g.constant(1e-5, dataType: .float32)
                let denom = g.squareRoot(with: g.addition(ms, eps, name: "ms_eps"), name: "rms")
                return g.division(p, denom, name: "rmsnorm")
            },
            reference: { cpuRMSNorm(rmsIn) }
        )))

        let seq = 8, dim = 16
        let q = matrix(seq * dim, seed: 8)
        let kk = matrix(seq * dim, seed: 9)
        let v = matrix(seq * dim, seed: 10)
        results.append(run(Case(
            name: "attention", dataType: .float32, tolerance: 0.02,
            inputs: [("q", [seq, dim], q), ("k", [seq, dim], kk), ("v", [seq, dim], v)],
            outputShape: [seq, dim],
            build: { g in
                let pq = g.placeholder(shape: [seq, dim].map(NSNumber.init), dataType: .float32, name: "q")
                let pk = g.placeholder(shape: [seq, dim].map(NSNumber.init), dataType: .float32, name: "k")
                let pv = g.placeholder(shape: [seq, dim].map(NSNumber.init), dataType: .float32, name: "v")
                let kt = g.transposeTensor(pk, dimension: 0, withDimension: 1, name: "kt")
                let scores = g.matrixMultiplication(primary: pq, secondary: kt, name: "qk")
                let scale = g.constant(Double(1.0 / Double(dim).squareRoot()), dataType: .float32)
                let scaled = g.multiplication(scores, scale, name: "scaled")
                let probs = g.softMax(with: scaled, axis: 1, name: "probs")
                return g.matrixMultiplication(primary: probs, secondary: pv, name: "attn")
            },
            reference: { cpuAttention(q, kk, v, seq: seq, dim: dim) }
        )))

        let rIn = matrix(4 * 16, seed: 11)
        let bias = matrix(16, seed: 12)
        results.append(run(Case(
            name: "reshape_broadcast", dataType: .float32, tolerance: 1e-5,
            inputs: [("x", [4, 16], rIn), ("b", [1, 16], bias)],
            outputShape: [4, 16],
            build: { g in
                let p = g.placeholder(shape: [4, 16].map(NSNumber.init), dataType: .float32, name: "x")
                let pb = g.placeholder(shape: [1, 16].map(NSNumber.init), dataType: .float32, name: "b")
                let reshaped = g.reshape(p, shape: [2, 32].map(NSNumber.init), name: "reshaped")
                let back = g.reshape(reshaped, shape: [4, 16].map(NSNumber.init), name: "back")
                return g.addition(back, pb, name: "bias_add")
            },
            reference: { (0..<(4 * 16)).map { rIn[$0] + bias[$0 % 16] } }
        )))

        let h1 = matrix(32, seed: 13), h2 = matrix(32, seed: 14)
        results.append(run(Case(
            name: "fp16_arithmetic", dataType: .float16, tolerance: 2e-3,
            inputs: [("a", [1, 32], h1), ("b", [1, 32], h2)],
            outputShape: [1, 32],
            build: { g in
                let p1 = g.placeholder(shape: [1, 32].map(NSNumber.init), dataType: .float16, name: "a")
                let p2 = g.placeholder(shape: [1, 32].map(NSNumber.init), dataType: .float16, name: "b")
                return g.multiplication(p1, p2, name: "mul")
            },
            reference: { (0..<32).map { Half.toFloat(Half.fromFloat(h1[$0] * h2[$0])) } }
        )))

        return results
    }
}
