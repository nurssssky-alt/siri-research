import Foundation
import ResearchCore

// researchctl: run the Core ML experiments from a terminal.
//
// The app and this tool share ResearchCore, so a report produced on a phone by
// tapping Run and a report produced on an M1 by ssh are the same format and
// come from the same measurement code.
//
// Usage:
//   researchctl device
//   researchctl models <dir> [--json out.json]
//   researchctl run <model.mlmodelc|.mlpackage> [--policy cpu|gpu|ane|all]
//                   [--iterations N] [--json out.json] [--compact]

struct Options {
    var command = ""
    var model: URL?
    var modelsDir: URL?
    var policy: ComputePolicy = .all
    var iterations = 20
    var json: URL?
    var oneCase: String?
}

func parseArguments(_ args: [String]) -> Options? {
    guard let command = args.first else { return nil }
    var o = Options(command: command)
    var i = 1
    while i < args.count {
        let a = args[i]
        switch a {
        case "--policy":
            guard i + 1 < args.count else { return nil }
            switch args[i + 1] {
            case "cpu": o.policy = .cpuOnly
            case "gpu": o.policy = .cpuAndGPU
            case "ane": o.policy = .cpuAndNeuralEngine
            case "all": o.policy = .all
            default: return nil
            }
            i += 2
        case "--iterations":
            guard i + 1 < args.count, let n = Int(args[i + 1]), n > 0, n <= 10_000 else { return nil }
            o.iterations = n
            i += 2
        case "--json":
            guard i + 1 < args.count else { return nil }
            o.json = URL(fileURLWithPath: args[i + 1])
            i += 2
        case "--one":
            guard i + 1 < args.count else { return nil }
            o.oneCase = args[i + 1]
            i += 2
        case "--compact":
            i += 1
        default:
            if command == "run" && o.model == nil {
                o.model = URL(fileURLWithPath: a)
            } else if command == "models" && o.modelsDir == nil {
                o.modelsDir = URL(fileURLWithPath: a)
            } else {
                return nil
            }
            i += 1
        }
    }
    return o
}

let options = parseArguments(Array(CommandLine.arguments.dropFirst()))

guard let options else {
    FileHandle.standardError.write(Data("""
    usage: researchctl <device|models|run> [...]

      device                    print this machine's identity as JSON
      models <dir>              run every model in a directory, all policies
      run <model> [--policy]    run one model
        --policy cpu|gpu|ane|all
        --iterations N
        --json path             write the report here

    """.utf8))
    exit(2)
}

func value(_ f: Float) -> String { String(format: "%.6f", f) }

func describe(_ identity: DeviceIdentity) -> String {
    let soc = identity.soc ?? "unknown (derived from hw.model; not a probe)"
    return """
    model        \(identity.model)
    soc          \(soc)
    os           \(identity.osName ?? "unknown") \(identity.osVersion) (\(identity.osBuild ?? "-"))
    arch         \(identity.architecture)
    memory       \(identity.memoryBytes.map { "\($0 / 1024 / 1024) MiB" } ?? "unavailable")
    cpus         \(identity.processorCount.map(String.init) ?? "unavailable")
    ane          \(identity.hardwareKind.rawValue)
    thermal      \(ThermalProbe.current.rawValue)
    """
}

let identity = DeviceProbe.identity()

switch options.command {
case "device":
    print(describe(identity))

case "run":
    guard let modelURL = options.model else {
        FileHandle.standardError.write(Data("run: missing model path\n".utf8))
        exit(2)
    }
    // Look for the reference next to the model: <id>.reference.json, and the
    // un-suffixed id for the precision variants (-fp16, -int8).
    let stem = modelURL.deletingPathExtension().lastPathComponent
    let dir = modelURL.deletingLastPathComponent()
    let candidates = [
        dir.appendingPathComponent("\(stem).reference.json"),
        dir.appendingPathComponent("\(stem.split(separator: "-").first ?? "").reference.json"),
    ]
    let reference = candidates.lazy.compactMap { try? ReferenceBundle.load($0) }.first
    let report = await ExperimentRunner.runSingle(
        model: modelURL, policy: options.policy, identity: identity,
        settings: RunSettings(iterations: options.iterations), reference: reference
    )
    let data = try report.encoded()
    if let json = options.json {
        try data.write(to: json)
        print("wrote \(json.path)")
    } else {
        FileHandle.standardOutput.write(data)
        FileHandle.standardOutput.write(Data("\n".utf8))
    }
    exit(report.runtime.status == .ok ? 0 : 1)

case "mps":
    // --one runs a single case in this process; that is how the parent isolates
    // a case that aborts the runtime.
    if let one = options.oneCase {
        MPSCommand.runElectron(one)
        exit(0)
    }
    let reports = MPSCommand.runIsolated(identity: identity)
    let data = try JSONEncoder.research.encode(reports)
    if let json = options.json {
        try data.write(to: json)
        let ok = reports.filter { $0.runtime.status == .ok }.count
        print("wrote \(json.path) (\(reports.count) reports, \(ok) executed)")
    } else {
        FileHandle.standardOutput.write(data)
        FileHandle.standardOutput.write(Data("\n".utf8))
    }
    exit(0)

case "models":
    guard let dir = options.modelsDir else {
        FileHandle.standardError.write(Data("models: missing directory\n".utf8))
        exit(2)
    }
    let reports = await ExperimentRunner.runDirectory(
        dir, identity: identity, settings: RunSettings(iterations: options.iterations)
    )
    let encoder = JSONEncoder.research
    let data = try encoder.encode(reports)
    if let json = options.json {
        try data.write(to: json)
        print("wrote \(json.path) (\(reports.count) reports)")
    } else {
        FileHandle.standardOutput.write(data)
        FileHandle.standardOutput.write(Data("\n".utf8))
    }
    exit(0)

default:
    FileHandle.standardError.write(Data("unknown command \(options.command)\n".utf8))
    exit(2)
}
