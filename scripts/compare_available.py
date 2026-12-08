#!/usr/bin/env python3
"""Compare every pair of collected inventories found in an artifact tree.

The CI runner downloads its artifacts into a directory; this script locates
``metadata.json`` files inside it and diffs each pair with
``scripts/compare_models.py`` logic, writing ``comparison.md`` next to them.

Usage:
    compare_available.py artifacts/ [-o artifacts/comparison]
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from compare_models import compare, load_entries, render_markdown  # noqa: E402


def find_inventories(root: str) -> dict:
    found = {}
    for base, _dirs, files in os.walk(root):
        if "metadata.json" in files:
            path = os.path.join(base, "metadata.json")
            label = os.path.basename(os.path.dirname(base)) or base
            found[label] = path
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", help="artifact directory")
    parser.add_argument("-o", "--output-dir", default=None)
    args = parser.parse_args()

    output_dir = args.output_dir or args.root
    os.makedirs(output_dir, exist_ok=True)

    inventories = find_inventories(args.root)
    print("inventories found: %s" % ", ".join(sorted(inventories)) or "none")
    if len(inventories) < 2:
        with open(os.path.join(output_dir, "comparison.md"), "w", encoding="utf-8") as fh:
            fh.write("# Inventory comparison\n\n"
                     "Fewer than two inventories were collected, so there is "
                     "nothing to compare.\n\nCollected: %s\n"
                     % (", ".join(sorted(inventories)) or "none"))
        return 0

    sections = []
    for (left_label, left_path), (right_label, right_path) in itertools.combinations(
            sorted(inventories.items()), 2):
        try:
            left = load_entries(left_path)
            right = load_entries(right_path)
        except SystemExit as exc:
            sections.append("## %s vs %s\n\n%s\n" % (left_label, right_label, exc))
            continue
        result = compare(left, right)
        with open(os.path.join(output_dir,
                               "comparison-%s-vs-%s.json" % (left_label, right_label)),
                  "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=2)
            fh.write("\n")
        sections.append(render_markdown(result, left_label, right_label))

    with open(os.path.join(output_dir, "comparison.md"), "w", encoding="utf-8") as fh:
        fh.write("\n\n".join(sections))
    print("wrote %s" % os.path.join(output_dir, "comparison.md"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
