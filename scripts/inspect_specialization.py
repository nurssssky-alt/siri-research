#!/usr/bin/env python3
"""Inspect the per-chip specialisation bundles of a Core ML container.

``model.specialization.bundle`` is where Core ML stores the compiled graph for
each ANE platform. It is written by the compiler (for shipping models) or by
the runtime (when a model is first loaded on a device). Its structure answers
two questions directly:

* which chips Apple compiled this model for in the first place;
* whether the payload for a chip is a real graph (``.hwx``, ``.e5``,
  ``.bnnsir``) or a deferred on-device compilation (``jit_call.mil``).

Only names, sizes and short hex headers are read. No weight is decoded and no
payload is copied, so the result is safe to publish.

Usage:
    inspect_specialization.py <container.mlmodelc> [more containers ...]
        [-o specialization.json] [--markdown out.md]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from typing import Any, Dict, List, Optional

PAYLOAD_SUFFIXES = (".e5", ".hwx", ".bnnsir", ".hwx.json", ".mil", ".bin")

INTERESTING_NAMES = {
    "model.hwx": "espresso-ane-graph",
    "model.espresso.net": "espresso-network",
    "model.espresso.shape": "espresso-shape",
    "model.mil": "ml-program",
    "jit_call.mil": "jit-graph-source",
    "bnns_program.bnnsir": "bnns-ir",
    "weights.bin": "weights",
}


def payload_role(name: str) -> str:
    if name in INTERESTING_NAMES:
        return INTERESTING_NAMES[name]
    if name.endswith(".e5"):
        return "e5-bundle-payload"
    if name.endswith(".bnnsir"):
        return "bnns-ir"
    if name.endswith(".hwx"):
        return "espresso-ane-graph"
    if name.endswith(".mil"):
        return "ml-program"
    if name.endswith(".bin"):
        return "blob"
    return "other"


BUILD_FLAGS = ("--e5-platforms", "--e5-platform-families", "--e5-compute-units",
               "--ane-options", "--mil-entry-points", "--e5-segmenter",
               "--e5-on-device-compilation", "--e5-require-ane-resident")


def read_hwx_header(path: str) -> Dict[str, Any]:
    """First 16 bytes of an Espresso HWX graph.

    ``cefaefbe 0000 0080 04 000000`` is the magic; the dword that follows
    moves with the ANE generation and is identical for the phone and the
    Mac variant of one family (H13/H13G both read 4).
    """
    try:
        with open(path, "rb") as fh:
            head = fh.read(16)
    except OSError:
        return {}
    if len(head) < 12:
        return {}
    return {
        "magic_hex": head[:4].hex(),
        "layout_dword": int.from_bytes(head[8:12], "little"),
        "head_hex": head.hex(),
    }


def build_info(path: str) -> Dict[str, Any]:
    """Read the ``compilation-command`` strings out of an ``.e5`` bundle.

    The E5 bundle is a flatbuffer that keeps the compiler invocation that
    produced it, so the list of target platforms for this payload is recorded
    by Apple itself instead of being guessed from directory names.
    """
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError:
        return {}
    # The values sit in front of their keys, so the whole small buffer is
    # scanned instead of slicing at the first key.
    text = raw
    printable = []
    run = bytearray()
    for byte in text:
        if 32 <= byte < 127 or byte == 9:
            run.append(byte)
        else:
            # ``false``/``true``/version strings are short, so the minimum is
            # low; the keys are distinctive enough to keep the noise out.
            if len(run) >= 4:
                printable.append(run.decode("ascii", "replace"))
            run = bytearray()
    if len(run) >= 4:
        printable.append(run.decode("ascii", "replace"))

    info: Dict[str, Any] = {}
    for chunk in printable:
        if "espressoc" in chunk and "--" in chunk:
            info["compilation_command"] = chunk
            for flag in BUILD_FLAGS:
                position = chunk.find(flag)
                if position < 0:
                    continue
                rest = chunk[position + len(flag):].split(" --")[0].strip()
                info[flag.lstrip("-").replace("-", "_")] = [part for part in rest.split(",") if part]
    # In the flatbuffer the value is stored just before its key.
    lowered = [chunk.strip().lower() for chunk in printable]

    def value_before(key: str) -> Optional[str]:
        if key.lower() not in lowered:
            return None
        position = lowered.index(key.lower())
        for candidate in reversed(lowered[max(0, position - 3):position]):
            if candidate and candidate not in ("true", "false") and len(candidate) < 40:
                return candidate
            if candidate in ("true", "false"):
                return candidate
        return None

    # The last words of the descriptor identify the exact SoC it was built for.
    # ``0x8103`` is t8103 (Apple M1), ``0x8130`` is t8130 (A17 Pro).
    if len(raw) >= 16:
        soc = int.from_bytes(raw[-8:-4], "little")
        if 0 < soc < 0x100000:
            info["soc_id"] = "0x%04x" % soc
            if soc >= 0x8000:
                info["soc_name"] = "t%04x" % soc

    flag = value_before("on-device-compilation")
    if flag in ("true", "false"):
        info["on_device_compilation"] = flag == "true"
    for key, name in (("espressoc-version", "espressoc_version"),
                      ("espressoc-component-ANEHostCompiler", "ane_host_compiler_version"),
                      ("espressoc-component-MILHost", "mil_host_version")):
        value = value_before(key)
        if value:
            info[name] = value
    return info


def hex_head(path: str, length: int = 32) -> Optional[str]:
    try:
        with open(path, "rb") as fh:
            return fh.read(length).hex()
    except OSError:
        return None


def sha256_prefix(path: str, limit: int = 1 << 20) -> Optional[str]:
    """Hash of the first MiB: enough to tell two payloads apart."""
    try:
        digest = hashlib.sha256()
        with open(path, "rb") as fh:
            digest.update(fh.read(limit))
        return digest.hexdigest()[:16]
    except OSError:
        return None


def walk_payloads(root: str, base: str) -> List[Dict[str, Any]]:
    payloads: List[Dict[str, Any]] = []
    for current, _dirs, files in os.walk(root):
        for filename in sorted(files):
            full = os.path.join(current, filename)
            try:
                size = os.path.getsize(full)
            except OSError:
                continue
            payloads.append({
                "relative_path": os.path.relpath(full, base),
                "bytes": size,
                "role": payload_role(filename),
                "head_hex": hex_head(full) if size <= (1 << 26) else None,
                "sha256_prefix": sha256_prefix(full),
            })
    return payloads


def inspect_container(path: str) -> Dict[str, Any]:
    result: Dict[str, Any] = {"container": path, "exists": os.path.isdir(path)}
    if not result["exists"]:
        return result

    spec = os.path.join(path, "model.specialization.bundle")
    result["specialization_bundle"] = os.path.isdir(spec)

    basenames = sorted(os.listdir(path))
    result["top_level"] = basenames[:40]

    variants: List[Dict[str, Any]] = []
    search_root = spec if os.path.isdir(spec) else path
    for name in sorted(os.listdir(search_root)):
        if not name.endswith(".bundle"):
            continue
        platform = name[:-len(".bundle")]
        full = os.path.join(search_root, name)
        payloads = walk_payloads(full, full)
        total = sum(item["bytes"] for item in payloads)
        roles = sorted({item["role"] for item in payloads})
        e5_files = [item for item in payloads if item["role"] == "e5-bundle-payload"]
        info = build_info(os.path.join(full, e5_files[0]["relative_path"])) if e5_files else {}
        graphs = [item for item in payloads if item["role"] == "espresso-ane-graph"]
        header = read_hwx_header(os.path.join(full, graphs[0]["relative_path"])) if graphs else {}
        variants.append({
            "platform": platform,
            "bytes": total,
            "file_count": len(payloads),
            "roles": roles,
            "build": info,
            "graph_header": header,
            "has_ane_graph": "espresso-ane-graph" in roles,
            "has_e5_payload": "e5-bundle-payload" in roles,
            "has_ml_program": "ml-program" in roles or "jit-graph-source" in roles,
            "has_bnns_ir": "bnns-ir" in roles,
            "deferred_compilation": any(item["relative_path"].endswith("jit_call.mil")
                                        for item in payloads),
            "payloads": payloads[:24],
        })

    result["variants"] = variants
    result["platforms"] = [variant["platform"] for variant in variants]

    # Do different chips get byte-identical graphs? That is the question that
    # decides whether one payload can serve another chip.
    signatures: Dict[str, List[str]] = {}
    for variant in variants:
        key = "|".join(sorted("%s:%s" % (item["role"], item["sha256_prefix"])
                              for item in variant["payloads"]
                              if item["role"] != "other"))
        signatures.setdefault(key, []).append(variant["platform"])
    result["identical_payload_groups"] = [group for group in signatures.values()
                                          if len(group) > 1]
    return result


def compare_payloads(left_dir: str, right_dir: str, name: str,
                     right_name: Optional[str] = None) -> Dict[str, Any]:
    """Byte-compare the same payload under two chip bundles."""
    left = os.path.join(left_dir, name)
    right = os.path.join(right_dir, right_name or name)
    result: Dict[str, Any] = {"payload": name, "comparable": False}
    if not (os.path.isfile(left) and os.path.isfile(right)):
        return result
    left_size = os.path.getsize(left)
    right_size = os.path.getsize(right)
    result["left_bytes"] = left_size
    result["right_bytes"] = right_size
    if left_size != right_size or left_size > (1 << 31):
        return result

    chunk = 1 << 20
    differing = 0
    differing_chunks = 0
    first_offset: Optional[int] = None
    with open(left, "rb") as lh, open(right, "rb") as rh:
        offset = 0
        while True:
            a = lh.read(chunk)
            b = rh.read(chunk)
            if not a:
                break
            if a != b:
                differing_chunks += 1
                for index in range(len(a)):
                    if a[index] != b[index]:
                        differing += 1
                        if first_offset is None:
                            first_offset = offset + index
            offset += len(a)
    result.update({
        "comparable": True,
        "differing_bytes": differing,
        "differing_percent": round(100.0 * differing / left_size, 6),
        "differing_mib_chunks": differing_chunks,
        "first_difference_offset": first_offset,
        "identical": differing == 0,
    })
    return result


def diff_platforms(container: str) -> List[Dict[str, Any]]:
    """Compare each chip payload with every later chip payload."""
    document = inspect_container(container)
    variants = document.get("variants") or []
    root = os.path.join(container, "model.specialization.bundle")
    if not os.path.isdir(root):
        root = container
    rows: List[Dict[str, Any]] = []
    for index, variant in enumerate(variants):
        for other in variants[index + 1:]:
            pairs = match_payloads(variant, other)
            left_dir = os.path.join(root, "%s.bundle" % variant["platform"])
            right_dir = os.path.join(root, "%s.bundle" % other["platform"])
            for left_name, right_name in pairs:
                comparison = compare_payloads(left_dir, right_dir, left_name,
                                              right_name=right_name)
                if comparison.get("comparable"):
                    comparison["left"] = variant["platform"]
                    comparison["right"] = other["platform"]
                    rows.append(comparison)
    return rows


def match_payloads(left: Dict[str, Any], right: Dict[str, Any]) -> List[tuple]:
    """Pair payloads of two bundles: same path first, then a unique role."""
    left_items = [item for item in left["payloads"] if item["role"] != "other"]
    right_items = [item for item in right["payloads"] if item["role"] != "other"]
    by_path = {item["relative_path"]: item for item in right_items}
    by_role: Dict[str, List[Dict[str, Any]]] = {}
    for item in right_items:
        by_role.setdefault(item["role"], []).append(item)

    pairs = []
    for item in left_items:
        other = by_path.get(item["relative_path"])
        if other is not None:
            pairs.append((item["relative_path"], other["relative_path"]))
            continue
        # ``<PLATFORM>.e5`` is named after its chip, so the path never matches
        # across platforms even though the descriptor describes the same graph.
        candidates = by_role.get(item["role"]) or []
        if len(candidates) == 1 and len([candidate for candidate in left_items
                                        if candidate["role"] == item["role"]]) == 1:
            pairs.append((item["relative_path"], candidates[0]["relative_path"]))
    return pairs


def render_diff_markdown(rows: List[Dict[str, Any]], title: str) -> str:
    if not rows:
        return "# %s\n\n_No comparable payloads._\n" % title
    lines = ["# %s" % title, "",
             "Byte comparison of the graph that Apple compiled for each chip. "
             "A same-family pair that differs in a handful of bytes carries the "
             "same graph; a different-family pair is a real recompile.", "",
             "| payload | left | right | MiB | differing bytes | % | first offset |",
             "| --- | --- | --- | ---: | ---: | ---: | ---: |"]
    for row in rows:
        lines.append("| `%s` | `%s` | `%s` | %.2f | %d | %.4f | %s |" % (
            row["payload"], row["left"], row["right"], row["left_bytes"] / 1048576.0,
            row["differing_bytes"], row["differing_percent"],
            row["first_difference_offset"]))
    lines.append("")
    return "\n".join(lines)


def render_markdown(documents: List[Dict[str, Any]], title: str) -> str:
    lines = ["# %s" % title, ""]
    for document in documents:
        lines.append("## `%s`" % document["container"])
        lines.append("")
        if not document.get("exists"):
            lines.append("_Container not found._")
            lines.append("")
            continue
        if not document.get("variants"):
            lines.append("_No per-chip bundles._")
            lines.append("")
            continue
        lines.append("| platform | MiB | files | ANE graph | E5 | ML Program | BNNS-IR | deferred |")
        lines.append("| --- | ---: | ---: | --- | --- | --- | --- | --- |")
        for variant in document["variants"]:
            lines.append("| `%s` | %.2f | %d | %s | %s | %s | %s | %s |" % (
                variant["platform"], variant["bytes"] / 1048576.0, variant["file_count"],
                "yes" if variant["has_ane_graph"] else "no",
                "yes" if variant["has_e5_payload"] else "no",
                "yes" if variant["has_ml_program"] else "no",
                "yes" if variant["has_bnns_ir"] else "no",
                "yes" if variant["deferred_compilation"] else "no"))
        lines.append("")
        groups = document.get("identical_payload_groups") or []
        if groups:
            lines.append("Chips that received byte-identical payloads: %s"
                         % "; ".join(", ".join(group) for group in groups))
        else:
            lines.append("Every chip received a distinct payload.")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("containers", nargs="+")
    parser.add_argument("-o", "--output", default="results/specialization/specialization.json")
    parser.add_argument("--markdown")
    parser.add_argument("--title", default="Specialisation bundles")
    parser.add_argument("--diff", action="store_true",
                        help="byte-compare payloads between chips of each container")
    parser.add_argument("--diff-markdown")
    args = parser.parse_args()

    documents = [inspect_container(path) for path in args.containers]
    report = {"containers": documents, "count": len(documents)}

    if args.diff:
        report["differences"] = []
        for path in args.containers:
            rows = diff_platforms(path)
            report["differences"].extend({"container": path, **row} for row in rows)
        if args.diff_markdown:
            rows = report["differences"]
            with open(args.diff_markdown, "w", encoding="utf-8") as fh:
                fh.write(render_diff_markdown(rows, args.title + ": byte comparison"))

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
        fh.write("\n")
    print("wrote %s" % args.output)

    if args.markdown:
        with open(args.markdown, "w", encoding="utf-8") as fh:
            fh.write(render_markdown(documents, args.title))
        print("wrote %s" % args.markdown)

    for document in documents:
        print("%s: %s" % (os.path.basename(document["container"]),
                          ", ".join(document.get("platforms") or ["none"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
