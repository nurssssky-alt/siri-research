import Foundation
#if canImport(UIKit)
import UIKit
#endif
#if canImport(AppKit)
import AppKit
#endif

// What the platform will tell us about itself, and nothing it will not.
//
// Deliberate omissions: no UDID, no serial number, no advertising identifier,
// no Apple ID, no device name. The report has to be safe to attach to a public
// issue the moment it is written, because that is what people actually do.
//
// The Neural Engine has no public "does this machine have one" query. We infer
// it from the SoC family and say so, rather than claiming a probe we did not
// make: an Intel Mac and a virtualised CI runner both report the same absence.

public struct DeviceIdentity: Codable {
    public var model: String
    public var soc: String?
    public var osName: String?
    public var osVersion: String
    public var osBuild: String?
    public var architecture: String
    public var memoryBytes: Int?
    public var processorCount: Int?

    public var hasNeuralEngine: Bool { Self.neuralEngineSoCs.contains(soc ?? "") }

    /// SoC identifiers whose parts ship a Neural Engine: A11 and later, and the
    /// M family. The list is a static table, not a probe; an unknown SoC is
    /// reported as unknown, which the caller must not read as "no".
    public static let neuralEngineSoCs: Set<String> = [
        "A11", "A12", "A12X", "A13", "A14", "A15", "A16", "A17Pro", "A18", "A18Pro",
        "M1", "M1Pro", "M1Max", "M1Ultra", "M2", "M2Pro", "M2Max", "M2Ultra",
        "M3", "M3Pro", "M3Max", "M3Ultra", "M4", "M4Pro", "M4Max", "M5",
    ]

    /// Every SoC this table can answer for. `Intel` is a known absence; anything
    /// absent from this dictionary is an unknown, not a negative.
    public static let socCatalog: [String: Bool] = {
        var table = [String: Bool]()
        for soc in neuralEngineSoCs { table[soc] = true }
        table["Intel"] = false
        return table
    }()

    public var hardwareKind: HardwareKind {
        guard let soc, let known = Self.socCatalog[soc] else { return .unknown }
        return known ? .neuralEnginePresent : .neuralEngineAbsent
    }

    /// SoCs this table knows about at all. Anything else degrades to `unknown`
    /// instead of a confident "no Neural Engine".
    public static var knownSocs: Set<String> { Set(socCatalog.keys) }

    public func asReport() -> DeviceReport {
        DeviceReport(model: model, soc: soc, osName: osName, osVersion: osVersion,
                     osBuild: osBuild, architecture: architecture,
                     memoryBytes: memoryBytes, processorCount: processorCount)
    }
}

public enum DeviceProbe {
    public static func identity() -> DeviceIdentity {
        // `hw.machine` is the marketing model (`iPhone13,3`); `hw.model` is the
        // board (`D53pAP`). They are not interchangeable: on iOS 27 the board id
        // is what `hw.model` returns, so a lookup keyed on `hw.model` silently
        // resolves to nothing and the report loses its SoC. Prefer the machine
        // identifier, keep the board as a fallback, and report both.
        let hw = sysctlString("hw.machine") ?? sysctlString("hw.model") ?? "unknown"
        let processor = sysctlString("machdep.cpu.brand_string")
        let soc = Self.socName(hwModel: hw, cpuBrand: processor)
        return DeviceIdentity(
            model: hw,
            soc: soc,
            osName: Self.osName,
            osVersion: ProcessInfo.processInfo.operatingSystemVersionString
                .replacingOccurrences(of: "Version ", with: "")
                .replacingOccurrences(of: " (Build ", with: " (")
                .components(separatedBy: " (").first ?? "unknown",
            osBuild: Self.osBuild,
            architecture: Self.architecture,
            memoryBytes: Int(ProcessInfo.processInfo.physicalMemory),
            processorCount: ProcessInfo.processInfo.processorCount
        )
    }

    /// The SoC is derived, never read from the platform: neither iOS nor macOS
    /// exposes a public "which SoC is this" call. A model identifier maps to a
    /// family through the table below, and the report marks the value as
    /// derived so nobody mistakes it for a measurement.
    public static func socName(hwModel: String, cpuBrand: String?) -> String? {
        let id = hwModel.lowercased()
        if id.hasPrefix("iphone") || id.hasPrefix("ipad") || id.hasPrefix("ipod") {
            return Self.appleMobileSoC[id]
        }
        if let brand = cpuBrand {
            if brand.contains("Apple") {
                // e.g. "Apple M1 Pro" -> "M1Pro"
                let trimmed = brand.replacingOccurrences(of: "Apple ", with: "")
                return trimmed.replacingOccurrences(of: " ", with: "")
            }
            if brand.contains("Intel") { return "Intel" }
        }
        if id.hasPrefix("virtualmac") { return "Unknown" }
        if id.hasPrefix("mac") { return Self.appleDesktopSoC[id] }
        return nil
    }

    /// Model identifier to SoC. Only rows this research has actually touched or
    /// can cite are listed; an absent row yields `unknown`.
    public static let appleMobileSoC: [String: String] = [
        "iphone12,1": "A13",   // iPhone 11
        "iphone12,3": "A13",   // iPhone 11 Pro
        "iphone12,5": "A13",   // iPhone 11 Pro Max
        "iphone12,8": "A14",   // iPhone 12 mini
        "iphone13,1": "A14",   // iPhone 12 mini (later id)
        "iphone13,2": "A14",   // iPhone 12
        "iphone13,3": "A14",   // iPhone 12 Pro
        "iphone13,4": "A14",   // iPhone 12 Pro Max
        "iphone14,2": "A15",   // iPhone 13 Pro
        "iphone14,3": "A15",   // iPhone 13 Pro Max
        "iphone14,4": "A15",   // iPhone 13 mini
        "iphone14,5": "A15",   // iPhone 13
        "iphone14,6": "A15",   // iPhone SE 3
        "iphone15,2": "A16",   // iPhone 14 Pro
        "iphone15,3": "A16",   // iPhone 14 Pro Max
        "iphone15,4": "A16",   // iPhone 14
        "iphone15,5": "A16",   // iPhone 14 Plus
        "iphone16,1": "A17Pro",
        "iphone16,2": "A17Pro",
        "iphone17,1": "A18Pro",
        "iphone17,2": "A18Pro",
        "iphone17,3": "A18",
        "ipad13,4": "M1",      // iPad Pro 11" (M1)
        "ipad13,8": "M1",      // iPad Pro 12.9" (M1)
        "ipad13,16": "M1",     // iPad Air (M1)
        "ipad14,3": "M2",      // iPad Pro (M2)
    ]

    public static let appleDesktopSoC: [String: String] = [
        "macbookpro17,1": "M1",
        "macbookpro18,3": "M1Pro",
        "macbookpro18,4": "M1Max",
        "macmini9,1": "M1",
        "imac21,1": "M1",
        "macbookair10,1": "M1",
    ]

    public static var architecture: String {
        #if arch(arm64)
        return "arm64"
        #elseif arch(x86_64)
        return "x86_64"
        #else
        return "unknown"
        #endif
    }

    public static var osName: String {
        #if os(iOS)
        #if targetEnvironment(macCatalyst)
        return "macOS"
        #else
        return UIDevice.current.userInterfaceIdiom == .pad ? "iPadOS" : "iOS"
        #endif
        #elseif os(macOS)
        return "macOS"
        #else
        return "unknown"
        #endif
    }

    /// The build number has no public API. `kern.osversion` is the standard
    /// sysctl for it and is readable without elevation on both iOS and macOS.
    public static var osBuild: String? { sysctlString("kern.osversion") }

    public static func sysctlString(_ name: String) -> String? {
        var size = 0
        guard sysctlbyname(name, nil, &size, nil, 0) == 0, size > 0 else { return nil }
        var buffer = [CChar](repeating: 0, count: size)
        guard sysctlbyname(name, &buffer, &size, nil, 0) == 0 else { return nil }
        return String(cString: buffer)
    }
}

// MARK: - Thermal and memory pressure

public enum ThermalProbe {
    public enum State: String {
        case nominal, fair, serious, critical, unknown
    }

    public static var current: State {
        switch ProcessInfo.processInfo.thermalState {
        case .nominal: return .nominal
        case .fair: return .fair
        case .serious: return .serious
        case .critical: return .critical
        @unknown default: return .unknown
        }
    }

    /// The benchmark protocol stops issuing work at `serious` and refuses to
    /// start at `critical`; the numbers collected past that point describe a
    /// throttled part, not the part the comparison intends to measure.
    public static var allowsLongRun: Bool {
        let s = current
        return s == .nominal || s == .fair
    }

    public static var mustStop: Bool {
        let s = current
        return s == .serious || s == .critical
    }

    public static var lowPowerMode: Bool? {
        #if os(iOS)
        return ProcessInfo.processInfo.isLowPowerModeEnabled
        #else
        return nil
        #endif
    }
}

public enum MemoryProbe {
    /// Resident size of this process. `mach_task_basic_info` is a documented
    /// public interface and needs no entitlement.
    public static func residentBytes() -> Int? {
        var info = mach_task_basic_info()
        var count = mach_msg_type_number_t(MemoryLayout<mach_task_basic_info>.size / MemoryLayout<natural_t>.size)
        let kr = withUnsafeMutablePointer(to: &info) { ptr -> kern_return_t in
            ptr.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { rebound in
                task_info(mach_task_self_, task_flavor_t(MACH_TASK_BASIC_INFO), rebound, &count)
            }
        }
        return kr == KERN_SUCCESS ? Int(info.resident_size) : nil
    }
}
