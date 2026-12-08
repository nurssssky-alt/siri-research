#!/usr/bin/env python3
"""Inspect metadata of discovered model artefacts.

Reads the TSV produced by ``scripts/discover_models.sh`` and writes a JSON
document with everything that can be learned *without* reading model data:
directory shape, architecture-variant sub-bundles, property lists, MobileAsset
catalog entries, Espresso network descriptions and file counts.

Nothing proprietary is copied. Binary weights are never opened; only sizes,
names and small metadata files are read.

Usage:
    inspect_metadata.py inventory.tsv -o metadata.json [--max-entries N]
"""
from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import subprocess
import sys
from typing import Any, Dict, Iterable, List, Optional

ARCH_VARIANT_RE = re.compile(r"^(H[0-9]+[A-Za-z]?|universal|jit|intel|M[0-9]+)(\.bundle)?$")
# model.H13.espresso.hwx, H13.e5, ...
HWX_ARCH_RE = re.compile(r"^(?:model\.)?(H[0-9]+[A-Za-z]?|M[0-9]+|universal|jit)(?:\.espresso)?\.hwx$")


def espresso_weight_names(path: str, limit: int = 8) -> List[str]:
    """Names of Espresso weight files directly inside a chip directory."""
    names: List[str] = []
    try:
        for entry in sorted(os.listdir(path)):
            if entry.endswith((".hwx", ".e5")):
                names.append(entry)
            if len(names) >= limit:
                break
    except OSError:
        pass
    return names

# Property list keys that describe a model or an asset without exposing content.
PLIST_INTEREST = (
    "AssetName",
    "AssetType",
    "AssetSpecifier",
    "AssetVersion",
    "AssetVersionGroup",
    "Build",
    "TrainName",
    "Ramp",
    "_DownloadSize",
    "_UnarchivedSize",
    "_IsMAAutoAsset",
    "_CompressionAlgorithm",
    "IgnoreOSCompatibility",
    "RequiredUsageTypes",
    "AutoAssetSpecifierTemplate",
    "UsageAliasName",
    "FileType",
    "FileVersion",
    "ModelName",
    "ModelVersion",
    "ComputeUnit",
    "Precision",
    "ProgrammingLanguage",
    "TargetArchitecture",
    "MinimumDeploymentTarget",
)


def run(cmd: List[str], timeout: int = 60) -> str:
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
        return out.stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return ""


def dir_bytes(path: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def list_children(path: str, limit: int = 40) -> Dict[str, Any]:
    """Describe a model directory without descending into weights."""
    info: Dict[str, Any] = {"entries": [], "file_count": 0, "bytes": 0}
    try:
        names = sorted(os.listdir(path))
    except OSError:
        return info
    for name in names[:limit]:
        full = os.path.join(path, name)
        entry: Dict[str, Any] = {"name": name}
        try:
            if os.path.isdir(full):
                entry["type"] = "dir"
                entry["dir_entries"] = sorted(os.listdir(full))[:limit]
            else:
                entry["type"] = "file"
                entry["bytes"] = os.lstat(full).st_size
                if name.endswith((".plist", ".json", ".mil")):
                    entry["text"] = read_small_text(full)
        except OSError:
            entry["type"] = "unreadable"
        info["entries"].append(entry)
    try:
        info["file_count"] = sum(len(f) for _r, _d, f in os.walk(path))
    except OSError:
        pass
    info["bytes"] = dir_bytes(path)
    return info


def read_small_text(path: str, limit: int = 4000) -> str:
    try:
        if os.lstat(path).st_size > 512 * 1024:
            return "<skipped: larger than 512 KiB>"
        with open(path, "rb") as fh:
            data = fh.read(limit)
        return data.decode("utf-8", "replace")
    except OSError:
        return "<unreadable>"


def path_arch_variant(path: str) -> Optional[str]:
    """Chip named by the container or file itself (``CVM-H13``, ``model.H13.*``)."""
    name = os.path.basename(path.rstrip("/"))
    for candidate in (name, name.split("-")[-1]):
        match = ARCH_VARIANT_RE.match(candidate)
        if match:
            return match.group(1)
    match = HWX_ARCH_RE.match(name)
    return match.group(1) if match else None


def arch_variants(path: str) -> List[Dict[str, Any]]:
    """Collect architecture sub-bundles (H13.bundle, universal.bundle, ...).

    Three naming schemes are used by shipping containers:

    * ``H13.bundle`` - one directory per chip inside a ``.mlmodelc``;
    * ``CVM-H13/model.espresso.hwx`` - a chip directory with Espresso weights
      (``AppleDepth.framework``);
    * ``model.H13.espresso.hwx`` - the chip in the file name
      (``TextRecognition.framework``).
    """
    found: List[Dict[str, Any]] = []
    try:
        names = sorted(os.listdir(path))
    except OSError:
        return found
    for name in names:
        full = os.path.join(path, name)
        match = ARCH_VARIANT_RE.match(name)
        if not match:
            match = ARCH_VARIANT_RE.match(name.split("-")[-1])
        if not match:
            file_match = HWX_ARCH_RE.match(name)
            if file_match:
                found.append({
                    "variant": file_match.group(1),
                    "bundle": name,
                    "bytes": os.lstat(full).st_size if os.path.exists(full) else 0,
                    "e5_files": [],
                    "naming": "espresso-weight-file",
                })
            continue
        variant = {
            "variant": match.group(1),
            "bundle": name,
            "bytes": dir_bytes(full) if os.path.isdir(full) else os.lstat(full).st_size,
        }
        if os.path.isdir(full):
            variant["espresso_weights"] = espresso_weight_names(full)
        variant["e5_files"] = []
        for root, _dirs, files in os.walk(full):
            for filename in files:
                if filename.endswith(".e5"):
                    variant["e5_files"].append(
                        os.path.relpath(os.path.join(root, filename), full))
            if len(variant["e5_files"]) > 8:
                break
        found.append(variant)
    return found


def summarize_plist(data: Any, depth: int = 0) -> Any:
    """Keep only descriptive keys, recursively, with bounded depth."""
    if depth > 3:
        return "<max-depth>"
    if isinstance(data, dict):
        out: Dict[str, Any] = {}
        for key, value in data.items():
            if key in PLIST_INTEREST or key.startswith(("Asset", "Model", "Usage")):
                out[key] = summarize_plist(value, depth + 1)
        if not out:
            out["_keys"] = sorted(data.keys())[:20]
        return out
    if isinstance(data, list):
        return [summarize_plist(item, depth + 1) for item in data[:10]]
    if isinstance(data, (bytes, bytearray)):
        return "<data %d bytes>" % len(data)
    if isinstance(data, str) and len(data) > 200:
        return data[:200] + "..."
    return data


def inspect_plist_file(path: str) -> Dict[str, Any]:
    result: Dict[str, Any] = {"plist": True}
    try:
        with open(path, "rb") as fh:
            data = plistlib.load(fh)
    except Exception as exc:  # noqa: BLE001 - malformed plists are data points
        result["error"] = str(exc)
        return result
    result["summary"] = summarize_plist(data)
    if isinstance(data, dict) and isinstance(data.get("Assets"), list):
        assets = data["Assets"]
        result["asset_count"] = len(assets)
        entries = []
        for asset in assets[:200]:
            if not isinstance(asset, dict):
                continue
            entry = {
                "asset_type": asset.get("AssetType"),
                "asset_specifier": asset.get("AssetSpecifier"),
                "asset_version": asset.get("AssetVersion"),
                "build": asset.get("Build"),
                "train_name": asset.get("TrainName"),
                "download_size": asset.get("_DownloadSize"),
                "unarchived_size": asset.get("_UnarchivedSize"),
                "auto_asset": asset.get("_IsMAAutoAsset"),
            }
            # Device/capability constraints, without any download URL.
            constraints = {
                key: value
                for key, value in asset.items()
                if key.startswith("_") is False
                and key not in entry
                and not isinstance(value, (bytes, bytearray))
                and key not in ("__BaseURL",)
                and len(str(value)) < 120
            }
            if constraints:
                entry["attributes"] = constraints
            entries.append(entry)
        result["assets"] = entries
    return result


def inspect_row(row: Dict[str, str]) -> Dict[str, Any]:
    path = row["path"]
    item: Dict[str, Any] = {
        "kind": row.get("kind"),
        "path": path,
        "size_kib": int(row.get("size_kib") or 0),
        "file_count": int(row.get("file_count") or 0),
        "mtime": row.get("mtime_iso"),
    }

    # The container itself can name the chip (``CVM-H13``, ``model.H13...``).
    own = path_arch_variant(path)
    if own:
        item["arch_variant"] = own

    if os.path.isdir(path):
        variants = arch_variants(path)
        if variants:
            item["arch_variants"] = variants
        if row.get("kind") in ("mlmodelc", "mlpackage", "model-bundle",
                               "specialization-bundle", "e5"):
            item["layout"] = list_children(path)
        if path.endswith((".bundle", ".mlmodelc", ".mlpackage")) and not variants:
            item["layout"] = list_children(path)
    elif path.endswith(".plist"):
        item.update(inspect_plist_file(path))
    elif path.endswith(".xml"):
        item["xml"] = True
    elif path.endswith(".hwx"):
        item["binary_header_hex"] = read_header(path)
    elif path.endswith(".e5"):
        item["binary_header_hex"] = read_header(path)
    return item


def read_header(path: str, count: int = 32) -> str:
    try:
        with open(path, "rb") as fh:
            return fh.read(count).hex()
    except OSError:
        return ""


def read_tsv(path: str) -> Iterable[Dict[str, str]]:
    with open(path, encoding="utf-8", errors="replace") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        for line in fh:
            line = line.rstrip("\n")
            if not line:
                continue
            values = line.split("\t")
            if len(values) < len(header):
                values += [""] * (len(header) - len(values))
            yield dict(zip(header, values))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", help="TSV from discover_models.sh")
    parser.add_argument("-o", "--output", default="-", help="JSON output path")
    parser.add_argument("--max-entries", type=int, default=0,
                        help="limit processed rows (0 = all)")
    args = parser.parse_args()

    items: List[Dict[str, Any]] = []
    for index, row in enumerate(read_tsv(args.inventory)):
        if args.max_entries and index >= args.max_entries:
            break
        try:
            items.append(inspect_row(row))
        except Exception as exc:  # noqa: BLE001 - never abort a survey
            items.append({"path": row.get("path"), "error": str(exc)})

    document = {
        "source_inventory": os.path.basename(args.inventory),
        "entry_count": len(items),
        "entries": items,
    }
    text = json.dumps(document, indent=2, sort_keys=False, default=str)
    if args.output == "-":
        sys.stdout.write(text)
    else:
        os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(text)
        print("wrote %s (%d entries)" % (args.output, len(items)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
