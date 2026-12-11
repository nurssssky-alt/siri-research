import Foundation

// The on-disk report. It mirrors schemas/experiment-report.schema.json field for
// field; scripts/validate_reports.py checks the emitted JSON against that
// schema, so the two must be changed together.
//
// The guiding rule for the whole file: a measurement that did not happen is
// `nil` and is dropped on encode (see Report.encode). It is never 0. A zero
// latency and a missing latency must not look the same in a diff.

public enum ComputePolicy: String, Codable, CaseIterable {
    case cpuOnly
    case cpuAndGPU
    case cpuAndNeuralEngine
    case all
    case mpsGraphDevice

    /// The Core ML policies, in the order the UI and CI present them.
    public static var coreMLCases: [ComputePolicy] {
        [.cpuOnly, .cpuAndGPU, .cpuAndNeuralEngine, .all]
    }
}

public enum Precision: String, Codable {
    case fp32, fp16, int8, mixed, unknown
}

public enum HardwareKind: String, Codable {
    case neuralEnginePresent = "neural_engine_present"
    case neuralEngineAbsent = "neural_engine_absent"
    case unknown
}

public enum RuntimeStatus: String, Codable {
    case notRun = "not_run"
    case ok
    case failed
    case cancelled
    case skipped
}

public enum Backend: String, Codable {
    case cpu, gpu
    case neuralEngine = "neural_engine"
    case unassigned
    case unknown
}

public struct Stage: Codable {
    public var ok: Bool
    public var durationMs: Double?
    public var detail: String?
    public init(ok: Bool, durationMs: Double? = nil, detail: String? = nil) {
        self.ok = ok
        self.durationMs = durationMs
        self.detail = detail
    }
}

public struct Stages: Codable {
    public var generated: Stage?
    public var compiled: Stage?
    public var loaded: Stage?
    public var planBuilt: Stage?
    public var executed: Stage?

    enum CodingKeys: String, CodingKey {
        case generated, compiled, loaded, executed
        case planBuilt = "plan_built"
    }

    public init() {}
}

public struct OperatorPlacement: Codable {
    public var preferred: Backend
    public var supported: [Backend]
    public var count: Int
    public init(preferred: Backend, supported: [Backend], count: Int = 1) {
        self.preferred = preferred
        self.supported = supported
        self.count = count
    }
}
public struct ComputePlan: Codable {
    public var totalOperations: Int
    public var cpu: Int
    public var gpu: Int
    public var neuralEngine: Int
    public var unassigned: Int
    public var operators: [String: OperatorPlacement]?

    enum CodingKeys: String, CodingKey {
        case cpu, gpu, unassigned, operators
        case totalOperations = "total_operations"
        case neuralEngine = "neural_engine"
    }
    public init(totalOperations: Int, cpu: Int, gpu: Int, neuralEngine: Int, unassigned: Int,
                operators: [String: OperatorPlacement]? = nil) {
        self.totalOperations = totalOperations
        self.cpu = cpu
        self.gpu = gpu
        self.neuralEngine = neuralEngine
        self.unassigned = unassigned
        self.operators = operators
    }

    /// Whether the plan put any operation on the Neural Engine. This is a
    /// statement about planning only; see Report.runtime.backendVerified.
    public var usesNeuralEngine: Bool { neuralEngine > 0 }

    /// A plan where every operation fell to the CPU is the signature of a
    /// silent BNNS fallback, which is what an Intel host produces.
    public var isCpuOnly: Bool { unassigned == 0 && gpu == 0 && neuralEngine == 0 }
}

public struct DeviceReport: Codable {
    public var model: String
    public var soc: String?
    public var osName: String?
    public var osVersion: String
    public var osBuild: String?
    public var architecture: String
    public var memoryBytes: Int?
    public var processorCount: Int?

    enum CodingKeys: String, CodingKey {
        case model, soc, architecture
        case osName = "os_name"
        case osVersion = "os_version"
        case osBuild = "os_build"
        case memoryBytes = "memory_bytes"
        case processorCount = "processor_count"
    }
    public init(model: String, soc: String?, osName: String?, osVersion: String,
                osBuild: String?, architecture: String,
                memoryBytes: Int? = nil, processorCount: Int? = nil) {
        self.model = model
        self.soc = soc
        self.osName = osName
        self.osVersion = osVersion
        self.osBuild = osBuild
        self.architecture = architecture
        self.memoryBytes = memoryBytes
        self.processorCount = processorCount
    }
}

public struct ExperimentId: Codable {
    public var id: String
    public var kind: String
    public var title: String?
    public var modelSha256: String?
    public var inputSha256: String?
    public var referenceSha256: String?
    public var computePolicy: ComputePolicy
    public var precision: Precision?

    enum CodingKeys: String, CodingKey {
        case id, kind, title, precision
        case modelSha256 = "model_sha256"
        case inputSha256 = "input_sha256"
        case referenceSha256 = "reference_sha256"
        case computePolicy = "compute_policy"
    }

    public init(id: String, kind: String, title: String? = nil,
                modelSha256: String? = nil, inputSha256: String? = nil,
                referenceSha256: String? = nil,
                computePolicy: ComputePolicy, precision: Precision? = nil) {
        self.id = id
        self.kind = kind
        self.title = title
        self.modelSha256 = modelSha256
        self.inputSha256 = inputSha256
        self.referenceSha256 = referenceSha256
        self.computePolicy = computePolicy
        self.precision = precision
    }
}

public struct RuntimeSection: Codable {
    public var status: RuntimeStatus
    public var backendVerified: Bool
    public var backendEvidence: String?
    public var thermalStateAtStart: String?
    public var thermalStateAtEnd: String?
    public var lowPowerMode: Bool?

    enum CodingKeys: String, CodingKey {
        case status
        case backendVerified = "backend_verified"
        case backendEvidence = "backend_evidence"
        case thermalStateAtStart = "thermal_state_at_start"
        case thermalStateAtEnd = "thermal_state_at_end"
        case lowPowerMode = "low_power_mode"
    }
    public init(status: RuntimeStatus, backendVerified: Bool,
                backendEvidence: String? = nil,
                thermalStateAtStart: String? = nil,
                thermalStateAtEnd: String? = nil,
                lowPowerMode: Bool? = nil) {
        self.status = status
        self.backendVerified = backendVerified
        self.backendEvidence = backendEvidence
        self.thermalStateAtStart = thermalStateAtStart
        self.thermalStateAtEnd = thermalStateAtEnd
        self.lowPowerMode = lowPowerMode
    }
}

public struct Metrics: Codable {
    public var compileMs: Double?
    public var loadMs: Double?
    public var firstInferenceMs: Double?
    public var warmLatencyMs: [Double]?
    public var medianLatencyMs: Double?
    public var p95LatencyMs: Double?
    public var iterations: Int?
    public var processMemoryBytes: Int?
    public var peakProcessMemoryBytes: Int?

    enum CodingKeys: String, CodingKey {
        case iterations
        case compileMs = "compile_ms"
        case loadMs = "load_ms"
        case firstInferenceMs = "first_inference_ms"
        case warmLatencyMs = "warm_latency_ms"
        case medianLatencyMs = "median_latency_ms"
        case p95LatencyMs = "p95_latency_ms"
        case processMemoryBytes = "process_memory_bytes"
        case peakProcessMemoryBytes = "peak_process_memory_bytes"
    }

    public init(compileMs: Double? = nil, loadMs: Double? = nil,
                firstInferenceMs: Double? = nil, warmLatencyMs: [Double]? = nil,
                medianLatencyMs: Double? = nil, p95LatencyMs: Double? = nil,
                iterations: Int? = nil, processMemoryBytes: Int? = nil,
                peakProcessMemoryBytes: Int? = nil) {
        self.compileMs = compileMs
        self.loadMs = loadMs
        self.firstInferenceMs = firstInferenceMs
        self.warmLatencyMs = warmLatencyMs
        self.medianLatencyMs = medianLatencyMs
        self.p95LatencyMs = p95LatencyMs
        self.iterations = iterations
        self.processMemoryBytes = processMemoryBytes
        self.peakProcessMemoryBytes = peakProcessMemoryBytes
    }

    /// Median of a set of samples. Nil for an empty set, never 0.
    public static func median(_ samples: [Double]) -> Double? {
        guard !samples.isEmpty else { return nil }
        let s = samples.sorted()
        let mid = s.count / 2
        return s.count % 2 == 0 ? (s[mid - 1] + s[mid]) / 2 : s[mid]
    }

    /// Nearest-rank p95: the smallest sample with at least 95 % of samples at or
    /// below it, i.e. index ceil(0.95 * n) in a sorted list. For 20 samples that
    /// is the 19th value, not the maximum; the method is stated here so the
    /// number can be reproduced by hand.
    public static func p95(_ samples: [Double]) -> Double? {
        guard !samples.isEmpty else { return nil }
        let s = samples.sorted()
        let rank = Int((0.95 * Double(s.count)).rounded(.up))
        return s[min(max(rank, 1), s.count) - 1]
    }
}

public enum ReferenceSource: String, Codable {
    case cpuGenerated = "cpu_generated"
    case cpuOnDevice = "cpu_on_device"
    case none
}

public struct Correctness: Codable {
    public var reference: ReferenceSource
    public var maxAbsError: Double?
    public var maxRelError: Double?
    public var cosineSimilarity: Double?
    public var tolerance: Double?
    public var passed: Bool?

    enum CodingKeys: String, CodingKey {
        case reference, tolerance, passed
        case maxAbsError = "max_abs_error"
        case maxRelError = "max_rel_error"
        case cosineSimilarity = "cosine_similarity"
    }

    public init(reference: ReferenceSource, maxAbsError: Double? = nil,
                maxRelError: Double? = nil, cosineSimilarity: Double? = nil,
                tolerance: Double? = nil, passed: Bool? = nil) {
        self.reference = reference
        self.maxAbsError = maxAbsError
        self.maxRelError = maxRelError
        self.cosineSimilarity = cosineSimilarity
        self.tolerance = tolerance
        self.passed = passed
    }
}

public struct ReportError: Codable {
    public var stage: String
    public var code: String?
    public var message: String
    public var domain: String?
    public init(stage: String, code: String? = nil, message: String,
                domain: String? = nil) {
        self.stage = stage
        self.code = code
        self.message = message
        self.domain = domain
    }
}

public struct MemoryStep: Codable {
    public var step: Int
    public var weightBytes: Int
    public var inputBytes: Int
    public var loadMs: Double?
    public var firstInferenceMs: Double?
    public var medianLatencyMs: Double?
    public var processMemoryBytes: Int?
    public var correctnessPassed: Bool?

    enum CodingKeys: String, CodingKey {
        case step
        case weightBytes = "weight_bytes"
        case inputBytes = "input_bytes"
        case loadMs = "load_ms"
        case firstInferenceMs = "first_inference_ms"
        case medianLatencyMs = "median_latency_ms"
        case processMemoryBytes = "process_memory_bytes"
        case correctnessPassed = "correctness_passed"
    }

    public init(step: Int, weightBytes: Int, inputBytes: Int,
                loadMs: Double? = nil, firstInferenceMs: Double? = nil,
                medianLatencyMs: Double? = nil, processMemoryBytes: Int? = nil,
                correctnessPassed: Bool? = nil) {
        self.step = step
        self.weightBytes = weightBytes
        self.inputBytes = inputBytes
        self.loadMs = loadMs
        self.firstInferenceMs = firstInferenceMs
        self.medianLatencyMs = medianLatencyMs
        self.processMemoryBytes = processMemoryBytes
        self.correctnessPassed = correctnessPassed
    }
}

public struct GeneratorInfo: Codable {
    public var name: String
    public var version: String
    public var hardwareKind: HardwareKind

    enum CodingKeys: String, CodingKey {
        case name, version
        case hardwareKind = "hardware_kind"
    }
    public init(name: String, version: String, hardwareKind: HardwareKind) {
        self.name = name
        self.version = version
        self.hardwareKind = hardwareKind
    }
}

public struct Report: Codable {
    public var schemaVersion: Int = 1
    public var reportId: String
    public var generatedAt: Date
    public var generator: GeneratorInfo?
    public var device: DeviceReport
    public var experiment: ExperimentId
    public var stages: Stages?
    public var computePlan: ComputePlan?
    public var runtime: RuntimeSection
    public var metrics: Metrics?
    public var correctness: Correctness?
    public var memoryScaling: [MemoryStep]?
    public var errors: [ReportError]
    public var notes: String?

    public init(device: DeviceReport, experiment: ExperimentId,
                runtime: RuntimeSection, reportId: String = UUID().uuidString,
                generatedAt: Date = Date(), stages: Stages? = nil,
                computePlan: ComputePlan? = nil, metrics: Metrics? = nil,
                correctness: Correctness? = nil,
                memoryScaling: [MemoryStep]? = nil,
                errors: [ReportError] = [], notes: String? = nil,
                generator: GeneratorInfo? = GeneratorInfo.current) {
        self.device = device
        self.experiment = experiment
        self.runtime = runtime
        self.reportId = reportId
        self.generatedAt = generatedAt
        self.stages = stages
        self.computePlan = computePlan
        self.metrics = metrics
        self.correctness = correctness
        self.memoryScaling = memoryScaling
        self.errors = errors
        self.notes = notes
        self.generator = generator
    }

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case reportId = "report_id"
        case generatedAt = "generated_at"
        case generator, device, experiment, stages
        case computePlan = "compute_plan"
        case runtime, metrics, correctness
        case memoryScaling = "memory_scaling"
        case errors, notes
    }

    /// Encode with snake_case keys and ISO-8601 timestamps, so Python can read
    /// the file with no bridging code, and drop keys whose value is nil.
    public func encoded() throws -> Data {
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        enc.dateEncodingStrategy = .iso8601
        return try enc.encode(self)
    }

    public static func decoded(from data: Data) throws -> Report {
        let dec = JSONDecoder()
        dec.dateDecodingStrategy = .iso8601
        return try dec.decode(Report.self, from: data)
    }
}

extension GeneratorInfo {
    public static var current: GeneratorInfo {
        GeneratorInfo(name: "ResearchCore", version: "1", hardwareKind: .unknown)
    }
}

extension JSONEncoder {
    /// The single encoder configuration used for every artefact this package
    /// writes, so byte-for-byte comparison of two reports is meaningful.
    public static var research: JSONEncoder {
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        enc.dateEncodingStrategy = .iso8601
        return enc
    }
}
