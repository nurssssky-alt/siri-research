#!/usr/bin/env python3
"""Compare two model inventories and report meaningful differences.

The comparison works on the JSON documents produced by
``scripts/inspect_metadata.py`` (or the summaries from
``scripts/analyze_inventory.py``). Containers are matched by a normalised key,
so the same model can be compared across machines with different paths, for
example a GitHub Actions runner and an M1 laptop, or macOS and iOS.

Usage:
    compare_models.py baseline.json candidate.json [-o comparison.json] [--markdown out.md]
"""
from __future__ import annotations

import argparse
import json
import os
import re
from typing import Any, Dict, List, Optional

A14_EXPECTED = ["H13", "H13P", "H13G", "H13S", "H13C", "H13D", "universal", "jit"]

_VOLATILE = re.compile(r"^(/System/Library/|/Library/|/usr/|/private/var/|/opt/|/Users/[^/]+/)")


GENERIC_COMPONENTS = {
    "assetdata", "assetsets", "usagealiases", "prestage", "resources",
    "versions", "contents", "system", "library", "privateframeworks",
    "frameworks", "assetsv2", "purpose_auto",
}
HASH_COMPONENT = re.compile(r"[0-9a-f]{16,}(\.asset)?$", re.IGNORECASE)


def normalise_key(path: str) -> str:
    """Reduce a path to a stable model identity.

    Build identifiers, hashes and absolute prefixes differ between machines;
    the trailing meaningful components do not. Generic containers such as
    ``AssetData`` and ``Resources`` are dropped so that the same model in two
    installations maps to the same key.
    """
    parts = [part for part in path.rstrip("/").split("/") if part]
    parts = [part for part in parts if not HASH_COMPONENT.match(part)]
    meaningful = [part for part in parts if part.lower() not in GENERIC_COMPONENTS]
    if len(meaningful) >= 2:
        return "/".join(meaningful[-2:])
    return "/".join(meaningful or parts[-2:] or parts)


def load_entries(path: str) -> Dict[str, Dict[str, Any]]:
    with open(path, encoding="utf-8") as fh:
        document = json.load(fh)
    entries = document.get("entries")
    if entries is None:
        raise SystemExit("%s: expected an inspect_metadata.py document with 'entries'" % path)
    result: Dict[str, Dict[str, Any]] = {}
    for entry in entries:
        key = normalise_key(entry.get("path", ""))
        if not key:
            continue
        # Keep the largest/most detailed entry when a key repeats.
        previous = result.get(key)
        if previous is None or entry.get("size_kib", 0) > previous.get("size_kib", 0):
            result[key] = entry
    return result


def variants_of(entry: Dict[str, Any]) -> List[str]:
    names = [v.get("variant") for v in entry.get("arch_variants", []) or []]
    if not names and entry.get("arch_variants"):
        names = entry["arch_variants"]
    return sorted({n for n in names if n})


def compare(baseline: Dict[str, Dict[str, Any]],
            candidate: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    only_baseline = sorted(set(baseline) - set(candidate))
    only_candidate = sorted(set(candidate) - set(baseline))
    shared = sorted(set(baseline) & set(candidate))

    variant_changes = []
    for key in shared:
        left = variants_of(baseline[key])
        right = variants_of(candidate[key])
        if left != right:
            variant_changes.append({
                "key": key,
                "baseline": left,
                "candidate": right,
                "added": sorted(set(right) - set(left)),
                "removed": sorted(set(left) - set(right)),
            })

    a14 = {}
    for key in sorted(set(baseline) | set(candidate)):
        entry = candidate.get(key) or baseline.get(key) or {}
        found = set(variants_of(entry))
        if not found:
            continue
        a14[key] = {
            "expected_by_a14_loader": A14_EXPECTED,
            "present": sorted(found),
            "missing_expected": sorted(set(A14_EXPECTED) - found),
            "usable_on_a14": "unknown" if "universal" not in found else "universal-fallback",
        }

    return {
        "baseline_entries": len(baseline),
        "candidate_entries": len(candidate),
        "shared_entries": len(shared),
        "only_in_baseline": only_baseline[:400],
        "only_in_candidate": only_candidate[:400],
        "variant_changes": variant_changes[:400],
        "variant_change_count": len(variant_changes),
        "a14_readiness": a14,
    }


def render_markdown(result: Dict[str, Any], left: str, right: str) -> str:
    lines = ["# Inventory comparison", "",
             "| | entries |", "| --- | ---: |",
             "| `%s` | %d |" % (left, result["baseline_entries"]),
             "| `%s` | %d |" % (right, result["candidate_entries"]),
             "| shared | %d |" % result["shared_entries"], ""]

    lines.append("## Only in `%s` (%d)" % (left, len(result["only_in_baseline"])))
    lines.append("")
    for key in result["only_in_baseline"][:60]:
        lines.append("- `%s`" % key)
    lines.append("")

    lines.append("## Only in `%s` (%d)" % (right, len(result["only_in_candidate"])))
    lines.append("")
    for key in result["only_in_candidate"][:60]:
        lines.append("- `%s`" % key)
    lines.append("")

    lines.append("## Architecture variants that differ (%d)" % result["variant_change_count"])
    lines.append("")
    if result["variant_changes"]:
        lines.append("| container | only left | only right |")
        lines.append("| --- | --- | --- |")
        for change in result["variant_changes"][:60]:
            lines.append("| `%s` | %s | %s |" % (
                change["key"],
                ", ".join(change["removed"]) or "—",
                ", ".join(change["added"]) or "—"))
    else:
        lines.append("_None._")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline")
    parser.add_argument("candidate")
    parser.add_argument("-o", "--output", default="results/analysis/comparison.json")
    parser.add_argument("--markdown")
    args = parser.parse_args()

    baseline = load_entries(args.baseline)
    candidate = load_entries(args.candidate)
    result = compare(baseline, candidate)
    result["baseline_file"] = os.path.basename(args.baseline)
    result["candidate_file"] = os.path.basename(args.candidate)

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)
        fh.write("\n")
    print("wrote %s" % args.output)

    if args.markdown:
        with open(args.markdown, "w", encoding="utf-8") as fh:
            fh.write(render_markdown(result, result["baseline_file"],
                                     result["candidate_file"]))
        print("wrote %s" % args.markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
