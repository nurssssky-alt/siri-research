// ane_probe.swift - report whether a Neural Engine compute device is exposed.
//
// Uses only public Core ML API (macOS 14+). Nothing is written and no model is
// loaded. Output is tab separated key/value lines.
import Foundation
import CoreML

func out(_ key: String, _ value: Any) { print("\(key)\t\(value)") }

guard #available(macOS 14.0, *) else {
    out("public_api_available", "false")
    out("neural_engine.available", "unknown")
    exit(0)
}

let devices = MLComputeDevice.allComputeDevices
out("public_api_available", "true")
out("compute_device_count", devices.count)

var cpu = 0
var gpu = 0
var ane = 0

for device in devices {
    switch device {
    case .neuralEngine(let neural):
        ane += 1
        out("neural_engine.description", neural.description)
        out("neural_engine.total_core_count", neural.totalCoreCount)
    case .gpu(let graphics):
        gpu += 1
        out("gpu.description", graphics.description)
    case .cpu:
        cpu += 1
    @unknown default:
        out("device.unknown", device.description)
    }
}

out("cpu.count", cpu)
out("gpu.count", gpu)
out("neural_engine.count", ane)
out("neural_engine.available", ane > 0)
