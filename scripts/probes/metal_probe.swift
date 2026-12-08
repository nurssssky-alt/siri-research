// metal_probe.swift - report Metal device capabilities.
//
// Tab separated key/value output. Read only; creates no files.
import Foundation
import Metal

func out(_ key: String, _ value: Any) {
    print("\(key)\t\(value)")
}

let all = MTLCopyAllDevices()
out("device_count", all.count)

guard let device = MTLCreateSystemDefaultDevice() else {
    out("available", "false")
    exit(0)
}

out("available", "true")
out("name", device.name)
out("is_low_power", device.isLowPower)
out("is_headless", device.isHeadless)
out("is_removable", device.isRemovable)
out("has_unified_memory", device.hasUnifiedMemory)
out("max_threads_per_threadgroup", device.maxThreadsPerThreadgroup.width)
out("recommended_max_working_set", device.recommendedMaxWorkingSetSize)
out("current_allocated_size", device.currentAllocatedSize)
out("registry_id", device.registryID)

if #available(macOS 13.0, *) {
    out("family.metal3", device.supportsFamily(.metal3))
    out("family.common3", device.supportsFamily(.common3))
    out("family.apple7", device.supportsFamily(.apple7))
    out("family.apple8", device.supportsFamily(.apple8))
    out("family.apple9", device.supportsFamily(.apple9))
}
for (index, candidate) in all.enumerated() {
    out("all.\(index).name", candidate.name)
    out("all.\(index).low_power", candidate.isLowPower)
}
