#!/bin/bash
#
# collect_system_info.sh - read-only collection of platform facts.
#
# Answers, on the machine that runs it:
#   * OS version and build
#   * CPU architecture, model identifier, SoC marketing name, core counts, RAM
#   * whether the process runs inside a virtual machine
#   * Metal device properties
#   * whether a Neural Engine is exposed at all (public Core ML API + I/O Kit)
#   * whether the Apple Intelligence stack (frameworks, asset roots, model
#     catalogs) is installed on this system
#
# It never writes outside the output directory, never touches the network and
# never reads identifiers (serial, UDID, Apple ID, hardware UUID, MAC).
#
# Usage: collect_system_info.sh [OUT_DIR]
#
set -uo pipefail

OUT_DIR="${1:-results/system-info}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$OUT_DIR" || exit 1

TSV="$OUT_DIR/system-info.tsv"
: > "$TSV"

kv() { printf '%s\t%s\n' "$1" "${2:-unknown}" >> "$TSV"; }

# ---------------------------------------------------------------- OS / kernel
kv os.product_name "$(sw_vers -productName 2>/dev/null)"
kv os.product_version "$(sw_vers -productVersion 2>/dev/null)"
kv os.build_version "$(sw_vers -buildVersion 2>/dev/null)"
kv kernel.version "$(uname -r 2>/dev/null)"
kv kernel.arch "$(uname -m 2>/dev/null)"

# ------------------------------------------------------------------ hardware
sc() { sysctl -n "$1" 2>/dev/null || echo "n/a"; }
kv hw.model "$(sc hw.model)"                       # e.g. MacBookPro18,3 / VirtualMac2,1
kv hw.machine "$(sc hw.machine)"
kv hw.ncpu "$(sc hw.ncpu)"
kv hw.physicalcpu "$(sc hw.physicalcpu)"
kv hw.logicalcpu "$(sc hw.logicalcpu)"
kv hw.memsize_bytes "$(sc hw.memsize)"
kv hw.cpufamily "$(sc hw.cpufamily)"
kv hw.cputype "$(sc hw.cputype)"
kv hw.optional.arm64 "$(sc hw.optional.arm64)"
kv hw.optional.neon "$(sc hw.optional.neon)"
kv machdep.cpu.brand_string "$(sc machdep.cpu.brand_string)"
kv machdep.cpu.vendor "$(sc machdep.cpu.vendor)"
kv kern.osproductversion "$(sc kern.osproductversion)"

# SoC marketing name (M1/M2/... on Apple silicon, empty on Intel)
SOC_NAME=""
if [ -x /usr/sbin/system_profiler ]; then
  SOC_NAME=$(system_profiler SPHardwareDataType 2>/dev/null \
    | awk -F': ' '/Chip:|Chipset Model:/{print $2; exit}' | sed 's/^ *//')
fi
kv hw.soc_name "${SOC_NAME:-unknown}"

# --------------------------------------------------------------- virtualisation
VMM="$(sc kern.hv_vmm_present)"
kv virt.hv_vmm_present "$VMM"
VMM_SERVICES=""
if command -v ioreg >/dev/null 2>&1; then
  VMM_SERVICES=$(ioreg -l 2>/dev/null | grep -c -i "virtual\|hv_vmm\|VZVirtualMachine")
fi
kv virt.ioreg_virtual_marker_hits "${VMM_SERVICES:-0}"
case "$(sc hw.model)" in
  VirtualMac*|VMA*) kv virt.model_indicates_vm "true" ;;
  *) kv virt.model_indicates_vm "false" ;;
esac
# Apple Virtualization.framework exposes a virtual SMC/system type
kv virt.hw_target_subtype "$(sc hw.target_subtype)"
kv virt.kern.hv_support "$(sc kern.hv_support)"

# ---------------------------------------------------------------------- Metal
METAL_PROBE="$SCRIPT_DIR/probes/metal_probe.swift"
if command -v swiftc >/dev/null 2>&1 && [ -f "$METAL_PROBE" ]; then
  BIN="$OUT_DIR/.metal_probe"
  if swiftc -O "$METAL_PROBE" -o "$BIN" >"$OUT_DIR/metal-compile.log" 2>&1; then
    "$BIN" 2>/dev/null | while IFS=$'\t' read -r k v; do kv "metal.$k" "$v"; done
  else
    kv metal.probe "compile-failed"
  fi
else
  kv metal.probe "unavailable"
fi

# ------------------------------------------------------- Neural Engine (public)
ANE_PROBE="$SCRIPT_DIR/probes/ane_probe.swift"
if command -v swiftc >/dev/null 2>&1 && [ -f "$ANE_PROBE" ]; then
  BIN="$OUT_DIR/.ane_probe"
  if swiftc -O "$ANE_PROBE" -o "$BIN" >"$OUT_DIR/ane-compile.log" 2>&1; then
    "$BIN" 2>/dev/null | while IFS=$'\t' read -r k v; do kv "ane.$k" "$v"; done
  else
    kv ane.probe "compile-failed"
  fi
else
  kv ane.probe "unavailable"
fi

# I/O Kit side: the ANE driver class name carries the hardware generation on
# some releases (e.g. AppleH13ANEIn). Only names are recorded, never registers.
if command -v ioreg >/dev/null 2>&1; then
  ANE_CLASSES=$(ioreg -l -w0 2>/dev/null | grep -o -E "AppleH[0-9]+[A-Z]?ANE[A-Za-z]*|H1[0-9][A-Z]?ANE" | sort -u | paste -sd, -)
  kv ane.iokit_driver_classes "${ANE_CLASSES:-none}"
  ANE_NODES=$(ioreg -l -w0 2>/dev/null | grep -c "IOClass\" = \"AppleARMIODevice\"")
  kv ane.iokit_armio_devices "${ANE_NODES:-0}"
fi
if command -v kmutil >/dev/null 2>&1; then
  ANE_KEXTS=$(kmutil showloaded --list-only 2>/dev/null | grep -i "ane" | awk '{print $NF}' | sort -u | paste -sd, -)
  kv ane.kernel_extensions "${ANE_KEXTS:-none}"
fi
# sysctl keys that exist only when the ANE driver is present
kv ane.sysctl_ane_present "$(sc kern.ane.supported)"

# ------------------------------------------------ Apple Intelligence presence
AI_FRAMEWORKS="GenerativeModels GenerativeExperiences ModelCatalog IntelligenceFlow
IntelligenceFlowPlannerRuntime TokenGeneration ModelManager AppleIntelligenceReporting
Espresso MPSGraph UnifiedAssetFramework MobileAsset"
for fw in $AI_FRAMEWORKS; do
  if [ -d "/System/Library/PrivateFrameworks/$fw.framework" ] ||
     [ -d "/System/Library/Frameworks/$fw.framework" ]; then
    kv "framework.$fw" "present"
  else
    kv "framework.$fw" "absent"
  fi
done

# Model asset roots. Only names and sizes, never contents.
for root in /System/Library/AssetsV2 /private/var/MobileAsset /Library/AssetsV2; do
  if [ -d "$root" ]; then
    kv "assetroot.$root" "present"
  else
    kv "assetroot.$root" "absent"
  fi
done

if [ -d /System/Library/AssetsV2 ]; then
  ls -1 /System/Library/AssetsV2 2>/dev/null | sort > "$OUT_DIR/assetsv2-entries.txt"
  kv assetsv2.entry_count "$(wc -l < "$OUT_DIR/assetsv2-entries.txt" | tr -d ' ')"
  AI_ASSET_DIRS=$(grep -c -i -E "UAF|AppleIntelligence|GenerativeModels|FM_|Siri" "$OUT_DIR/assetsv2-entries.txt" 2>/dev/null || echo 0)
  kv assetsv2.ai_related_entry_count "${AI_ASSET_DIRS:-0}"
fi

# UnifiedAssetFramework / ModelCatalog metadata trees (plists only).
UAF_PLIST_COUNT=$(find /System/Library/AssetsV2 -maxdepth 6 -name "*.plist" 2>/dev/null | wc -l | tr -d ' ')
kv uaf.plist_count "$UAF_PLIST_COUNT"
MODELCAT_PLISTS=$(find /System/Library/AssetsV2 -maxdepth 7 -path "*AssetSets*" -name "*.plist" 2>/dev/null | wc -l | tr -d ' ')
kv uaf.assetset_plist_count "$MODELCAT_PLISTS"

# Eligibility state (no identifiers inside; only booleans/enums)
if [ -r /private/var/db/os_eligibility/eligibility.plist ]; then
  plutil -convert json -o "$OUT_DIR/eligibility.json" /private/var/db/os_eligibility/eligibility.plist 2>/dev/null \
    && kv os_eligibility.dump "ok" || kv os_eligibility.dump "read-failed"
else
  kv os_eligibility.dump "unreadable"
fi

# ------------------------------------------------------------- JSON rendering
PY=python3
command -v $PY >/dev/null 2>&1 || PY=""
if [ -n "$PY" ]; then
  "$PY" - "$TSV" "$OUT_DIR/system-info.json" <<'PYEOF'
import json, sys
tsv, out = sys.argv[1], sys.argv[2]
data = {}
with open(tsv, encoding="utf-8", errors="replace") as fh:
    for line in fh:
        line = line.rstrip("\n")
        if not line or "\t" not in line:
            continue
        key, _, value = line.partition("\t")
        data[key] = value
with open(out, "w", encoding="utf-8") as fh:
    json.dump(data, fh, indent=2, sort_keys=True)
    fh.write("\n")
print("wrote", out, len(data), "keys")
PYEOF
fi

echo "system info collected in $OUT_DIR"
