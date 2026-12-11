import SwiftUI
import ResearchCore

struct ReportsSection: View {
    @EnvironmentObject private var store: ExperimentStore
    @State private var expanded: Set<String> = []

    var body: some View {
        VStack(alignment: .leading, spacing: 20) {
            Panel(title: "History", subtitle: "stored in the app container; nothing leaves the device unless you export it") {
                HStack(spacing: 10) {
                    Text("\(store.reports.count) reports")
                        .font(.system(.caption, design: .monospaced))
                        .foregroundStyle(Theme.muted)
                    Spacer(minLength: 0)
                    if let url = store.exportURL() {
                        ShareLink(item: url) { Text("Export JSON") }
                            .font(.system(.caption, design: .monospaced))
                    }
                    Button("Clear") { store.clearHistory() }
                        .font(.system(.caption, design: .monospaced))
                        .disabled(store.reports.isEmpty)
                }
            }

            if store.reports.isEmpty {
                Panel(title: "No reports", subtitle: nil) {
                    Text("Run something in the Core ML Lab first.")
                        .font(.system(.caption, design: .monospaced))
                        .foregroundStyle(Theme.muted)
                }
            } else {
                Panel(title: "Reports", subtitle: "tap a row for the full record") {
                    VStack(alignment: .leading, spacing: 2) {
                        header
                        ForEach(Array(store.reports.enumerated()), id: \.offset) { _, report in
                            row(report)
                        }
                    }
                }
            }
        }
    }

    private var header: some View {
        HStack(spacing: 0) {
            cell("id", width: 70, head: true)
            cell("policy", width: 130, head: true)
            cell("plan ane", width: 80, head: true)
            cell("median ms", width: 90, head: true)
            cell("max |Δ|", width: 90, head: true)
            cell("status", width: .infinity, head: true)
        }
        .padding(.bottom, 6)
        .overlay(alignment: .bottom) {
            Rectangle().fill(Theme.hairline).frame(height: 1)
        }
    }

    private func row(_ report: Report) -> some View {
        let key = report.reportId
        return VStack(alignment: .leading, spacing: 0) {
            Button {
                if expanded.contains(key) { expanded.remove(key) } else { expanded.insert(key) }
            } label: {
                HStack(spacing: 0) {
                    cell(report.experiment.id, width: 70)
                    cell(report.experiment.computePolicy.rawValue, width: 130)
                    cell(report.computePlan.map { "\($0.neuralEngine)/\($0.totalOperations)" } ?? "—",
                         width: 80)
                    cell(report.metrics?.medianLatencyMs.map { String(format: "%.2f", $0) } ?? "—",
                         width: 90)
                    cell(report.correctness?.maxAbsError.map { String(format: "%.2e", $0) } ?? "—",
                         width: 90)
                    cell(report.runtime.status.rawValue, width: .infinity)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)

            if expanded.contains(key) {
                detail(report)
                    .padding(.vertical, 8)
            }
            Rectangle().fill(Theme.hairline).frame(height: 1)
        }
    }

    private func detail(_ report: Report) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Rows(items: [
                ("report id", report.reportId),
                ("model sha256", report.experiment.modelSha256.map { String($0.prefix(16)) + "…" } ?? "—"),
                ("reference sha256", report.experiment.referenceSha256.map { String($0.prefix(16)) + "…" } ?? "—"),
                ("backend verified", report.runtime.backendVerified ? "yes" : "no"),
                ("evidence", report.runtime.backendEvidence ?? "none"),
                ("thermal", "\(report.runtime.thermalStateAtStart ?? "?") → \(report.runtime.thermalStateAtEnd ?? "?")"),
                ("shapes", report.metrics?.iterations.map { "\($0) iterations" } ?? "not run"),
            ])
            if !report.errors.isEmpty {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(Array(report.errors.enumerated()), id: \.offset) { _, e in
                        Text("\(e.stage): \(e.message)")
                            .font(.system(.caption2, design: .monospaced))
                            .foregroundStyle(Theme.bad)
                    }
                }
            }
        }
        .padding(.leading, 8)
    }

    private func cell(_ text: String, width: CGFloat?, head: Bool = false) -> some View {
        Group {
            if let width {
                Text(text).frame(width: width, alignment: .leading)
            } else {
                Text(text).frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .font(.system(size: head ? 9 : 10,
                      design: .monospaced))
        .foregroundStyle(head ? Theme.muted : Theme.ink)
        .lineLimit(1)
    }
}
