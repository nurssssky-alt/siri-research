import XCTest
@testable import ResearchCore

final class PlanInterpretationTests: XCTestCase {

    func testNeuralEngineOnlyPlanIsNotCpuFallback() {
        let plan = ComputePlan(totalOperations: 10, cpu: 0, gpu: 0,
                               neuralEngine: 10, unassigned: 0)
        XCTAssertTrue(plan.usesNeuralEngine)
        XCTAssertFalse(plan.isCpuOnly)
    }

    func testCpuOnlyPlanIsDetected() {
        // This is what an Intel host produces: every operation falls back to the
        // CPU, so a successful compile says nothing about the Neural Engine.
        let plan = ComputePlan(totalOperations: 42, cpu: 42, gpu: 0,
                               neuralEngine: 0, unassigned: 0)
        XCTAssertTrue(plan.isCpuOnly)
        XCTAssertFalse(plan.usesNeuralEngine)
    }

    func testUnassignedOperationsDisqualifyCpuOnly() {
        let plan = ComputePlan(totalOperations: 3, cpu: 2, gpu: 0,
                               neuralEngine: 0, unassigned: 1)
        XCTAssertFalse(plan.isCpuOnly,
                       "an unassigned operation is not evidence of CPU fallback")
    }

    func testEmptyPlanIsNotAMeasurement() {
        let plan = ComputePlan(totalOperations: 0, cpu: 0, gpu: 0,
                               neuralEngine: 0, unassigned: 0)
        XCTAssertFalse(plan.usesNeuralEngine)
        XCTAssertTrue(plan.isCpuOnly, "vacuous, but must not claim Neural Engine use")
    }
}

final class StatisticsTests: XCTestCase {
    func testMedianOddAndEven() {
        XCTAssertEqual(Metrics.median([3, 1, 2]), 2)
        XCTAssertEqual(Metrics.median([4, 1, 3, 2]), 2.5)
    }

    func testMedianOfEmptyIsNil() {
        XCTAssertNil(Metrics.median([]))
        XCTAssertNil(Metrics.p95([]))
    }

    func testP95NearestRank() throws {
        let samples = (1...20).map(Double.init)
        XCTAssertEqual(try XCTUnwrap(Metrics.p95(samples)), 19, accuracy: 1e-9)
        let hundred = (1...100).map(Double.init)
        XCTAssertEqual(try XCTUnwrap(Metrics.p95(hundred)), 95, accuracy: 1e-9)
    }

    func testSingleSampleIsItsOwnP95() {
        XCTAssertEqual(Metrics.p95([7.5]), 7.5)
    }
}

final class NumericsTests: XCTestCase {
    func testCompareIdentical() {
        let c = Numerics.compare([1, 2, 3], [1, 2, 3])
        XCTAssertEqual(c?.maxAbsError, 0)
        XCTAssertEqual(c?.cosineSimilarity ?? 0, 1, accuracy: 1e-6)
    }

    func testCompareDetectsError() {
        let c = Numerics.compare([1, 2, 4], [1, 2, 3])
        XCTAssertEqual(c?.maxAbsError, 1)
        XCTAssertEqual(c?.maxRelError ?? 0, 1.0 / 3.0, accuracy: 1e-5)
    }

    func testLengthMismatchIsNilNotTruncated() {
        XCTAssertNil(Numerics.compare([1, 2, 3], [1, 2]),
                     "a length mismatch must not silently compare a prefix")
    }

    func testEmptyIsNil() {
        XCTAssertNil(Numerics.compare([], []))
    }

    func testCosineOfOrthogonalVectors() {
        let c = Numerics.compare([1, 0], [0, 1])
        XCTAssertEqual(c?.cosineSimilarity ?? 1, 0, accuracy: 1e-6)
    }
}

final class HalfTests: XCTestCase {
    func testExactValues() {
        XCTAssertEqual(Half.toFloat(Half.fromFloat(1.0)), 1.0)
        XCTAssertEqual(Half.toFloat(Half.fromFloat(-2.5)), -2.5)
        XCTAssertEqual(Half.fromFloat(1.0), 0x3C00)
        XCTAssertEqual(Half.fromFloat(-2.0), 0xC000)
    }

    func testZeroAndSign() {
        XCTAssertEqual(Half.fromFloat(0), 0x0000)
        XCTAssertEqual(Half.fromFloat(-0.0), 0x8000)
    }

    func testInfinityAndOverflow() {
        XCTAssertEqual(Half.fromFloat(.infinity), 0x7C00)
        XCTAssertEqual(Half.fromFloat(70000), 0x7C00, "values above the half range become infinity")
        XCTAssertTrue(Half.toFloat(0x7C00).isInfinite)
    }

    func testSubnormalRoundTrip() {
        // Smallest positive subnormal half is 2^-24.
        let smallest = Half.toFloat(0x0001)
        XCTAssertEqual(smallest, Float(sign: .plus, exponent: -24, significand: 1), accuracy: 1e-30)
        XCTAssertEqual(Half.fromFloat(smallest), 0x0001)
    }

    func testNaNFractionIsPreserved() {
        let bits = Half.fromFloat(Float.nan)
        XCTAssertEqual(bits & 0x7C00, 0x7C00)
        XCTAssertNotEqual(bits & 0x03FF, 0, "a NaN must not be encoded as infinity")
    }

    func testRoundTripBounds() {
        for i in stride(from: -1000, through: 1000, by: 37) {
            let value = Float(i) / 16
            let half = Half.fromFloat(value)
            XCTAssertEqual(Half.toFloat(half), value, accuracy: abs(value) * 1e-3 + 1e-6)
        }
    }
}

final class DeviceIdentityTests: XCTestCase {
    func testKnownPhoneMapsToSoC() {
        XCTAssertEqual(DeviceProbe.socName(hwModel: "iPhone13,3", cpuBrand: nil), "A14")
        XCTAssertEqual(DeviceProbe.socName(hwModel: "iPad13,4", cpuBrand: nil), "M1",
                       "an M1 iPad must not be reported as an A-series part")
    }

    func testIntelHostHasNoNeuralEngine() {
        let id = DeviceIdentity(model: "MacPro7,1", soc: "Intel", osName: "macOS",
                                osVersion: "26.7.1", osBuild: nil, architecture: "x86_64",
                                memoryBytes: nil, processorCount: nil)
        XCTAssertFalse(id.hasNeuralEngine)
        XCTAssertEqual(id.hardwareKind, .neuralEngineAbsent)
    }

    func testUnknownSoCDegradesToUnknownNotAbsent() {
        let id = DeviceIdentity(model: "VirtualMac2,1", soc: "Unknown", osName: "macOS",
                                osVersion: "26.0", osBuild: nil, architecture: "arm64",
                                memoryBytes: nil, processorCount: nil)
        XCTAssertEqual(id.hardwareKind, .unknown,
                       "an unrecognised SoC must not be reported as missing an accelerator")
    }

    func testA14AndM1BothReportNeuralEngine() {
        for soc in ["A14", "M1", "M1Pro", "A17Pro"] {
            let id = DeviceIdentity(model: "x", soc: soc, osName: nil, osVersion: "1",
                                    osBuild: nil, architecture: "arm64",
                                    memoryBytes: nil, processorCount: nil)
            XCTAssertEqual(id.hardwareKind, .neuralEnginePresent, soc)
        }
    }

    func testVirtualMachineModelDoesNotClaimASoC() {
        XCTAssertEqual(DeviceProbe.socName(hwModel: "VirtualMac2,1", cpuBrand: nil), "Unknown")
    }
}

final class MPSReferenceTests: XCTestCase {
    func testMatMulReferenceIsCorrectOnAKnownCase() {
        let a: [Float] = [1, 2, 3, 4]
        let b: [Float] = [5, 6, 7, 8]
        let out = MPSGraphProbe.cpuMatMul(a, b, m: 2, k: 2, n: 2)
        XCTAssertEqual(out, [19, 22, 43, 50])
    }

    func testSoftmaxSumsToOne() {
        let out = MPSGraphProbe.cpuSoftmax([1, 2, 3, 4])
        XCTAssertEqual(out.reduce(0, +), 1, accuracy: 1e-5)
        XCTAssertEqual(out, out.sorted())
    }

    func testLayerNormHasZeroMeanUnitVariance() {
        let input = MPSGraphProbe.matrix(64, seed: 42)
        let out = MPSGraphProbe.cpuLayerNorm(input)
        let mean = out.reduce(0, +) / Float(out.count)
        let variance = out.map { ($0 - mean) * ($0 - mean) }.reduce(0, +) / Float(out.count)
        XCTAssertEqual(mean, 0, accuracy: 1e-4)
        XCTAssertEqual(variance, 1, accuracy: 1e-3)
    }

    func testRMSNormHasUnitRootMeanSquare() {
        let input = MPSGraphProbe.matrix(64, seed: 43)
        let out = MPSGraphProbe.cpuRMSNorm(input)
        let ms = out.map { $0 * $0 }.reduce(0, +) / Float(out.count)
        XCTAssertEqual(ms, 1, accuracy: 1e-3)
    }

    func testDeterministicMatricesAreReproducible() {
        XCTAssertEqual(MPSGraphProbe.matrix(16, seed: 7), MPSGraphProbe.matrix(16, seed: 7))
        XCTAssertNotEqual(MPSGraphProbe.matrix(16, seed: 7), MPSGraphProbe.matrix(16, seed: 8))
    }

    func testAttentionReferenceMatchesScaledDotProduct() {
        let seq = 2, dim = 2
        // Both query rows are identical to both key rows, so every score is
        // equal and attention degenerates to a mean of the value rows.
        let q: [Float] = [1, 0, 1, 0]
        let k: [Float] = [1, 0, 1, 0]
        let v: [Float] = [10, 0, 0, 10]
        let out = MPSGraphProbe.cpuAttention(q, k, v, seq: seq, dim: dim)
        // With identical q and k rows the scores are equal, so the output is the
        // average of the value rows.
        XCTAssertEqual(out[0], 5, accuracy: 1e-4)
        XCTAssertEqual(out[3], 5, accuracy: 1e-4)
    }
}
