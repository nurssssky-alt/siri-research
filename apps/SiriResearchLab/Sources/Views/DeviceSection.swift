import SwiftUI
import ResearchCore
import Metal

struct DeviceSection: View {
    @EnvironmentObject private var store: ExperimentStore
    @State private var metalFamily: String = "querying"

    private var id: DeviceIdentity { store.device }

    var body: some View {
        VStack(alignment: .leading, spacing: 20) {
            Panel(title: "Device", subtitle: "what the platform reports about itself") {
                Rows(items: [
                    ("model", id.model),
                    ("soc (derived)", id.soc.map { "\($0)\(id.hasNeuralEngine ? "" : " (no Neural Engine on this part)")" }
                        ?? "not exposed by the platform"),
                    ("os", "\(id.osName ?? "unknown") \(id.osVersion)"),
                    ("build", id.osBuild ?? "unavailable"),
                    ("architecture", id.architecture),
                    ("memory", id.memoryBytes.map { "\($0 / 1_048_576) MiB" } ?? "unavailable"),
                    ("cpus", id.processorCount.map(String.init) ?? "unavailable"),
                ])
                Text("The SoC is derived from hw.model through a static table, not probed: no public API reports it. An unknown model yields unknown, never a guess.")
                    .font(.system(.caption2, design: .monospaced))
                    .foregroundStyle(Theme.muted)
                    .padding(.top, 4)
            }

            Panel(title: "Thermal and memory", subtitle: "sampled at launch") {
                Rows(items: [
                    ("thermal state", ThermalProbe.current.rawValue),
                    ("long runs allowed", ThermalProbe.allowsLongRun ? "yes" : "no"),
                    ("low power mode", ThermalProbe.lowPowerMode.map { $0 ? "on" : "off" } ?? "n/a"),
                    ("resident", MemoryProbe.residentBytes().map { "\($0 / 1_048_576) MiB" } ?? "unavailable"),
                    ("budget", "the lab stops at a serious thermal state rather than measure a throttled part"),
                ])
            }

            Panel(title: "Accelerators", subtitle: "as declared by the platform, not proven by a successful load") {
                Rows(items: [
                    ("core ml devices", coreMLDevices),
                    ("metal device", MPSGraphProbe.deviceName ?? "none"),
                    ("gpu family", metalFamily),
                    ("simulator", MPSGraphProbe.isSimulator ? "yes" : "no"),
                ])
                Text("neural_engine as an available compute device is reported by Core ML; whether a given operation runs there is a separate question, answered per experiment in Reports.")
                    .font(.system(.caption2, design: .monospaced))
                    .foregroundStyle(Theme.muted)
                    .padding(.top, 4)
            }
        }
        .task {
            metalFamily = MPSGraphProbe.gpuFamily ?? "unavailable"
        }
    }

    private var coreMLDevices: String {
        // Core ML exposes the policy, and MLComputeDevice is only reachable
        // through MLComputePlan, so this lists what can be requested. A part
        // without a Neural Engine still accepts the request and falls back.
        id.hardwareKind == .neuralEnginePresent
            ? "cpu, gpu, neural engine (requestable)"
            : "cpu, gpu (no Neural Engine on \(id.soc ?? "this part"))"
    }
}
