import SwiftUI
import ResearchCore

struct MPSGraphSection: View {
    @EnvironmentObject private var store: ExperimentStore

    var body: some View {
        VStack(alignment: .leading, spacing: 20) {
            Panel(title: "MPSGraph", subtitle: "small graphs from public API calls, each checked against a CPU reference") {
                Rows(items: [
                    ("metal device", MPSGraphProbe.deviceName ?? "none"),
                    ("gpu family", MPSGraphProbe.gpuFamily ?? "unavailable"),
                    ("families", MPSGraphProbe.capabilities
                        .filter { $0.value }
                        .keys.sorted()
                        .joined(separator: ", ")),
                ])
                Text("This suite does not reproduce the TGOnDeviceInferenceProviderService crash. It builds its own graphs, keeps them small, and records a failure as a failure.")
                    .font(.system(.caption2, design: .monospaced))
                    .foregroundStyle(Theme.muted)
                    .padding(.top, 4)
            }

            Panel(title: "Run", subtitle: "eight graphs, one process each") {
                HStack(spacing: 10) {
                    Button("Run graph suite") { store.runMPSGraph() }
                        .disabled(store.running)
                    Spacer(minLength: 0)
                    Text(store.statusLine.isEmpty ? "idle" : store.statusLine)
                        .font(.system(.caption2, design: .monospaced))
                        .foregroundStyle(Theme.muted)
                }
                .font(.system(.caption, design: .monospaced))
            }

            Panel(title: "Results", subtitle: "built, compiled and executed are separate facts") {
                if store.mpsResults.isEmpty {
                    Text("Nothing run yet.")
                        .font(.system(.caption, design: .monospaced))
                        .foregroundStyle(Theme.muted)
                } else {
                    VStack(alignment: .leading, spacing: 8) {
                        ForEach(Array(store.mpsResults.enumerated()), id: \.offset) { _, r in
                            VStack(alignment: .leading, spacing: 4) {
                                HStack(spacing: 10) {
                                    Text(r.name)
                                        .font(.system(.caption, design: .monospaced))
                                        .foregroundStyle(Theme.ink)
                                    Text(r.dataType)
                                        .font(.system(.caption2, design: .monospaced))
                                        .foregroundStyle(Theme.muted)
                                    Spacer(minLength: 0)
                                    StatusDot(ok: r.executed ? (r.passed ?? false) : false,
                                              label: r.executed ? (r.passed == true ? "numeric pass" : "numeric fail") : "not executed")
                                }
                                HStack(spacing: 12) {
                                    flag("built", r.built)
                                    flag("compiled", r.compiled)
                                    flag("executed", r.executed)
                                    if let ms = r.latencyMs {
                                        Text(String(format: "%.3f ms", ms))
                                            .font(.system(.caption2, design: .monospaced))
                                            .foregroundStyle(Theme.muted)
                                    }
                                }
                                if let err = r.error {
                                    Text(err)
                                        .font(.system(.caption2, design: .monospaced))
                                        .foregroundStyle(Theme.bad)
                                        .lineLimit(2)
                                } else if let maxAbs = r.maxAbsError {
                                    Text(String(format: "max |Δ| %.2e · cosine %.6f · tol %.1e",
                                                maxAbs, r.cosineSimilarity ?? 0, r.tolerance))
                                        .font(.system(.caption2, design: .monospaced))
                                        .foregroundStyle(Theme.muted)
                                }
                            }
                            .padding(.vertical, 5)
                        }
                    }
                }
            }
        }
    }

    private func flag(_ label: String, _ ok: Bool) -> some View {
        HStack(spacing: 4) {
            Circle().fill(ok ? Theme.accent : Theme.bad).frame(width: 5, height: 5)
            Text(label)
                .font(.system(size: 9, design: .monospaced))
                .foregroundStyle(Theme.muted)
        }
    }
}
