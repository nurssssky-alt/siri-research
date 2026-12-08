#!/usr/bin/env python3
"""Read-only probe of the Apple Intelligence model catalog on this machine.

On macOS 26 the system ships two diagnostic tools that describe the model
catalog without downloading anything, without entitlements and without
touching the network:

* ``modelcatalogdump``  - per-language availability of every model asset
* ``modelmanagerdump``  - state of the model manager

This script records their output, plus the on-disk asset directories that back
them. It never fetches, installs or enables anything.

Usage:
    apple_intelligence_probe.py [-o results/apple-intelligence/probe.json]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from typing import Any, Dict, List

TOOLS = ("modelcatalogdump", "modelmanagerdump")

ASSET_ROOTS = (
    "/System/Library/AssetsV2",
    "/Library/Assets",
    "/private/var/MobileAsset",
)

ASSET_PREFIXES = (
    "com_apple_MobileAsset_UAF_",
    "com_apple_MobileAsset_FM",
    "com_apple_MobileAsset_Model",
    "com_apple_MobileAsset_Generative",
    "com_apple_MobileAsset_Dictation",
    "com_apple_MobileAsset_Autonaming",
)

AVAILABILITY_RE = re.compile(r"^\s*([│|])\s*(com\.apple\.[A-Za-z0-9_.]+)\s*(.*)$")


def run_tool(name: str, timeout: int = 300) -> Dict[str, Any]:
    path = shutil.which(name)
    if not path:
        return {"tool": name, "available": False}
    try:
        proc = subprocess.run([path], capture_output=True, timeout=timeout, check=False)
        return {
            "tool": name,
            "available": True,
            "path": path,
            "exit_code": proc.returncode,
            "stdout": proc.stdout.decode("utf-8", "replace"),
            "stderr": proc.stderr.decode("utf-8", "replace")[-2000:],
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {"tool": name, "available": True, "path": path, "error": str(exc)}


def parse_availability(text: str) -> Dict[str, Any]:
    """Extract the asset/language matrix from modelcatalogdump output."""
    result: Dict[str, Any] = {"headers": [], "rows": {}, "ready_anywhere": []}
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("┃") and "Required Resource Name" in stripped:
            cells = [cell.strip() for cell in stripped.strip("┃").split("┃")]
            result["headers"] = cells[1:]
            continue
        match = AVAILABILITY_RE.match(line)
        if not match:
            continue
        name = match.group(2)
        if name in {"com.apple.Settings.AppleIntelligence"}:
            continue
        rest = line.strip().strip("│").strip()
        cells = [cell.strip() for cell in rest.split("│")]
        if len(cells) < 2:
            continue
        marks = [cell for cell in cells[1:]]
        if "✅" in marks:
            result["ready_anywhere"].append(name)
        result["rows"][name] = {
            "marks": marks,
            "downloaded": marks.count("✅"),
            "not_fetchable": marks.count("❌"),
            "not_required": len(marks) - marks.count("✅") - marks.count("❌"),
        }
    result["asset_count"] = len(result["rows"])
    return result


def scan_asset_roots() -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    for root in ASSET_ROOTS:
        if not os.path.isdir(root):
            continue
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            if not name.startswith(ASSET_PREFIXES):
                continue
            path = os.path.join(root, name)
            entry = {"path": path, "name": name, "payload_bytes": 0, "asset_versions": []}
            try:
                for base, dirs, files in os.walk(path):
                    depth = base[len(path):].count(os.sep)
                    if depth > 4:
                        dirs[:] = []
                        continue
                    for filename in files:
                        try:
                            entry["payload_bytes"] += os.path.getsize(os.path.join(base, filename))
                        except OSError:
                            pass
                    for dirname in dirs:
                        if dirname in {"AssetData", "AssetSets", "UsageAliases"}:
                            entry["asset_versions"].append(os.path.join(base, dirname))
            except OSError:
                pass
            found.append(entry)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output",
                        default="results/apple-intelligence/probe.json")
    args = parser.parse_args()

    report: Dict[str, Any] = {
        "tools": {},
        "availability": {},
        "asset_directories": scan_asset_roots(),
        "notes": [
            "Read-only: no asset download, no entitlement use, no network call.",
            "modelcatalogdump availability is per language and reflects the "
            "current device class, not just the installed OS.",
        ],
    }

    for tool in TOOLS:
        outcome = run_tool(tool)
        report["tools"][tool] = {
            key: value for key, value in outcome.items() if key != "stdout"
        }
        if tool == "modelcatalogdump" and outcome.get("available"):
            report["availability"] = parse_availability(outcome.get("stdout", ""))
            report["tools"][tool]["stdout_bytes"] = len(outcome.get("stdout", ""))

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
        fh.write("\n")

    availability = report["availability"]
    print("wrote %s" % args.output)
    print("assets in catalog: %s" % availability.get("asset_count", "unknown"))
    print("languages: %s" % ", ".join(availability.get("headers", [])[:5]))
    print("ready assets: %s" % (availability.get("ready_anywhere") or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
