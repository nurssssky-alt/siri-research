import SwiftUI
import ResearchCore

// The lab is a measuring instrument, not a showcase. One screen per job, the
// numbers in a monospaced table, and no colour that is not carrying data.

@main
struct SiriResearchLabApp: App {
    @StateObject private var store = ExperimentStore()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(store)
        }
        #if os(macOS)
        .defaultSize(width: 980, height: 720)
        #endif
    }
}

struct RootView: View {
    @EnvironmentObject private var store: ExperimentStore

    var body: some View {
        NavigationSplitView {
            // A plain button list, not List(selection:): the selection
            // initialiser of List is macOS-only and this must compile for iOS.
            VStack(alignment: .leading, spacing: 2) {
                ForEach(Section.allCases) { section in
                    Button {
                        store.section = section
                    } label: {
                        HStack(spacing: 8) {
                            Image(systemName: section.symbol)
                                .frame(width: 18)
                            Text(section.title)
                            Spacer(minLength: 0)
                        }
                        .font(.system(.callout, design: .monospaced))
                        .foregroundStyle(store.section == section ? Theme.ink : Theme.muted)
                        .padding(.vertical, 7)
                        .padding(.horizontal, 10)
                        .background(store.section == section
                                    ? Theme.panel
                                    : Color.clear)
                        .clipShape(RoundedRectangle(cornerRadius: 5))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
                Spacer(minLength: 0)
            }
            .padding(10)
            .navigationTitle("Siri Research Lab")
            #if os(iOS)
            .navigationSplitViewColumnWidth(min: 200, ideal: 220)
            #endif
        } detail: {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    switch store.section {
                    case .device: DeviceSection()
                    case .coreML: CoreMLSection()
                    case .mpsGraph: MPSGraphSection()
                    case .reports: ReportsSection()
                    }
                }
                .padding(20)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .background(Theme.canvas)
        }
        .task {
            // Headless entry point; see ExperimentStore.autoRun.
            if store.autoRun && !store.running {
                store.section = .coreML
                store.runAllPolicies()
            }
        }
    }
}

enum Section: String, CaseIterable, Identifiable, Hashable {
    case device, coreML, mpsGraph, reports

    var id: String { rawValue }
    var title: String {
        switch self {
        case .device: return "Device"
        case .coreML: return "Core ML Lab"
        case .mpsGraph: return "MPSGraph Lab"
        case .reports: return "Reports"
        }
    }
    var symbol: String {
        switch self {
        case .device: return "cpu"
        case .coreML: return "square.stack.3d.up"
        case .mpsGraph: return "point.3.connected.trianglepath.dotted"
        case .reports: return "tablecells"
        }
    }
}

enum Theme {
    static let canvas = Color(white: 0.07)
    static let panel = Color(white: 0.11)
    static let hairline = Color(white: 1).opacity(0.10)
    static let ink = Color(white: 0.93)
    static let muted = Color(white: 0.55)
    static let accent = Color(red: 0.42, green: 0.78, blue: 0.72)
    static let warn = Color(red: 0.92, green: 0.66, blue: 0.30)
    static let bad = Color(red: 0.88, green: 0.40, blue: 0.38)
}

/// A titled block with a hairline border. Used for every panel in the app so
/// the sections read as one instrument rather than four pages.
struct Panel<Content: View>: View {
    let title: String
    var subtitle: String?
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.system(.headline, design: .monospaced))
                    .foregroundStyle(Theme.ink)
                if let subtitle {
                    Text(subtitle)
                        .font(.system(.caption, design: .monospaced))
                        .foregroundStyle(Theme.muted)
                }
            }
            content
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.panel)
        .overlay(
            RoundedRectangle(cornerRadius: 6)
                .stroke(Theme.hairline, lineWidth: 1)
        )
        .clipShape(RoundedRectangle(cornerRadius: 6))
    }
}

/// key — value rows with the key in a fixed column, so a long report stays
/// scannable instead of turning into prose.
struct Rows: View {
    let items: [(String, String)]

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    Text(item.0)
                        .font(.system(.caption, design: .monospaced))
                        .foregroundStyle(Theme.muted)
                        .frame(width: 168, alignment: .leading)
                    Text(item.1)
                        .font(.system(.caption, design: .monospaced))
                        .foregroundStyle(Theme.ink)
                        .textSelection(.enabled)
                    Spacer(minLength: 0)
                }
            }
        }
    }
}

struct StatusDot: View {
    let ok: Bool?
    var label: String

    var body: some View {
        HStack(spacing: 6) {
            Circle()
                .fill(ok == nil ? Theme.muted : (ok! ? Theme.accent : Theme.bad))
                .frame(width: 7, height: 7)
            Text(label)
                .font(.system(.caption, design: .monospaced))
                .foregroundStyle(ok == nil ? Theme.muted : Theme.ink)
        }
    }
}
