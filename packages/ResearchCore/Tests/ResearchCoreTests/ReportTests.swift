import XCTest
@testable import ResearchCore

final class ReportTests: XCTestCase {

    func testStageEnvelopeCarriesNoImpliedZero() throws {
        var stages = Stages()
        stages.compiled = Stage(ok: true, durationMs: 12.5)
        // loaded was never attempted. It must round-trip as absent, not as a
        // failed or zero-duration stage.
        let report = Report(
            device: DeviceReport(model: "iPhone13,3", soc: "A14", osName: "iOS",
                                 osVersion: "27.0.1", osBuild: "24A446",
                                 architecture: "arm64"),
            experiment: ExperimentId(id: "M01", kind: "coreml", computePolicy: .all),
            runtime: RuntimeSection(status: .notRun, backendVerified: false),
            stages: stages
        )
        let data = try report.encoded()
        let json = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        let stagesJSON = json?["stages"] as? [String: Any]
        XCTAssertNotNil(stagesJSON?["compiled"])
        XCTAssertNil(stagesJSON?["loaded"], "an unattempted stage must not appear as an empty object")
    }

    func testAbsentMetricsAreOmittedNotZeroed() throws {
        var metrics = Metrics(iterations: 5)
        metrics.loadMs = 3.5
        let report = Report(
            device: DeviceReport(model: "MacPro7,1", soc: nil, osName: "macOS",
                                 osVersion: "26.7.1", osBuild: nil, architecture: "x86_64"),
            experiment: ExperimentId(id: "M02", kind: "coreml", computePolicy: .cpuOnly),
            runtime: RuntimeSection(status: .ok, backendVerified: false),
            metrics: metrics
        )
        let json = try JSONSerialization.jsonObject(with: report.encoded()) as? [String: Any]
        let metricsJSON = json?["metrics"] as? [String: Any]
        XCTAssertEqual(metricsJSON?["load_ms"] as? Double, 3.5)
        XCTAssertNil(metricsJSON?["median_latency_ms"])
        XCTAssertNil(metricsJSON?["p95_latency_ms"])
        // A missing latency must not be encoded as 0, which would read as
        // "instantaneous" in a comparison.
        XCTAssertFalse(metricsJSON?.keys.contains("median_latency_ms") ?? true)
    }

    func testSnakeCaseKeysMatchSchemaNames() throws {
        let report = Report(
            device: DeviceReport(model: "iPad13,4", soc: "M1", osName: "iPadOS",
                                 osVersion: "26.1", osBuild: "23B81", architecture: "arm64"),
            experiment: ExperimentId(id: "M03", kind: "coreml", computePolicy: .cpuAndNeuralEngine),
            runtime: RuntimeSection(status: .ok, backendVerified: false),
            computePlan: ComputePlan(totalOperations: 4, cpu: 1, gpu: 0,
                                     neuralEngine: 3, unassigned: 0)
        )
        let json = try JSONSerialization.jsonObject(with: report.encoded()) as? [String: Any]
        XCTAssertEqual(json?["schema_version"] as? Int, 1)
        XCTAssertNotNil(json?["report_id"])
        XCTAssertNotNil(json?["generated_at"])
        let plan = json?["compute_plan"] as? [String: Any]
        XCTAssertEqual(plan?["neural_engine"] as? Int, 3)
        XCTAssertEqual(plan?["total_operations"] as? Int, 4)
        let exp = json?["experiment"] as? [String: Any]
        XCTAssertEqual(exp?["compute_policy"] as? String, "cpuAndNeuralEngine")
    }

    func testRoundTrip() throws {
        var stages = Stages()
        stages.executed = Stage(ok: true, durationMs: 1.25, detail: nil)
        let original = Report(
            device: DeviceReport(model: "iPhone13,3", soc: "A14", osName: "iOS",
                                 osVersion: "27.0.1", osBuild: "24A446",
                                 architecture: "arm64", memoryBytes: 6_000_000_000,
                                 processorCount: 6),
            experiment: ExperimentId(id: "M05", kind: "coreml", title: "Transformer block",
                                     computePolicy: .all, precision: .fp16),
            runtime: RuntimeSection(status: .ok, backendVerified: false,
                                    backendEvidence: "plan only",
                                    thermalStateAtStart: "nominal",
                                    thermalStateAtEnd: "nominal"),
            stages: stages,
            metrics: Metrics(loadMs: 9, iterations: 3),
            correctness: Correctness(reference: .cpuGenerated, maxAbsError: 1e-4,
                                     tolerance: 1e-3, passed: true)
        )
        let decoded = try Report.decoded(from: original.encoded())
        XCTAssertEqual(decoded.device.model, original.device.model)
        XCTAssertEqual(decoded.experiment.id, "M05")
        XCTAssertEqual(decoded.correctness?.passed, true)
        XCTAssertEqual(decoded.stages?.executed?.durationMs, 1.25)
    }
}
