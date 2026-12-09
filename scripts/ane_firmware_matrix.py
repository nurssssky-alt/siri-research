#!/usr/bin/env python3
"""Pairwise comparison matrix for ANE coprocessor firmware images.

Takes a JSON manifest that names each extracted ``.im4p`` file, its SoC, its
platform identifier and the OS it was shipped in, and reports how many bytes
differ for every pair. That turns "is the Neural Engine firmware the same on an
A14 iPhone and an M1 iPad" into a number instead of an opinion.

Example manifest:

    {
      "samples": [
        {"label": "a14_ios", "file": "/tmp/ane/a14_ios.im4p", "soc": "t8101",
         "platform": "H13", "os": "iOS 27.0.1", "device": "iPhone 12 Pro"},
        {"label": "m1_ipados", "file": "/tmp/ane/m1_ipados.im4p", "soc": "t8103",
         "platform": "H13G", "os": "iPadOS 27.2.1", "device": "iPad Pro M1"}
      ]
    }
"""

import argparse
import itertools
import json
import re
import sys

from ane_firmware_diff import compare, parse_im4p, printable_runs, banner


def load_manifest(path):
    with open(path) as handle:
        manifest = json.load(handle)
    samples = manifest.get("samples", manifest if isinstance(manifest, list) else [])
    if not samples:
        raise SystemExit(f"{path}: no samples found")
    return samples


def describe(sample):
    info = parse_im4p(sample["file"])
    return {
        "label": sample["label"],
        "path": sample["file"],
        "file": sample["file"].split("/")[-1],
        "size": info["size"],
        "sha256": info["sha256"],
        "tag": " ".join(re.findall(r"__[A-Za-z0-9]+__",
                                   " ".join(banner(printable_runs(
                                       info["payload"], info["payload_offset"]))))),
        "soc": sample.get("soc", ""),
        "platform": sample.get("platform", ""),
        "os": sample.get("os", ""),
        "device": sample.get("device", ""),
    }


def matrix(samples):
    """Compare every pair whose payload sizes match; report the rest as such."""
    described = [describe(sample) for sample in samples]
    pairs = []
    for left, right in itertools.combinations(described, 2):
        if left["size"] != right["size"]:
            pairs.append({"left": left["label"], "right": right["label"],
                          "state": "size differs", "same_length": False,
                          "differing_bytes": None, "percent_differing": None,
                          "range_count": None})
            continue
        result = compare(left["path"], right["path"], limit=0)
        pairs.append({"left": left["label"], "right": right["label"],
                      "state": "compared",
                      "same_length": result["same_length"],
                      "differing_bytes": result["differing_bytes"],
                      "percent_differing": result["percent_differing"],
                      "range_count": result["range_count"]})
    return described, pairs


def render_markdown(described, pairs):
    labels = [item["label"] for item in described]
    lookup = {(pair["left"], pair["right"]): pair for pair in pairs}
    lines = ["| sample | size | tag | SoC | platform | OS |", "| --- | --- | --- | --- | --- | --- |"]
    for item in described:
        lines.append(f"| `{item['label']}` | {item['size']} | {item['tag']} | "
                     f"{item['soc']} | {item['platform']} | {item['os']} |")

    lines += ["", "Differing bytes per pair (percent of the file):", "",
              "| |" + "|".join(f" `{label}` " for label in labels) + "|",
              "| --- |" + "|".join(" --- " for _ in labels) + "|"]
    for left in labels:
        row = [f"**{left}**"]
        for right in labels:
            if left == right:
                row.append("—")
                continue
            pair = lookup.get((left, right)) or lookup.get((right, left))
            if pair["state"] != "compared":
                row.append(pair["state"])
            else:
                row.append(f"{pair['differing_bytes']} ({pair['percent_differing']} %)")
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("manifest", help="JSON manifest of samples")
    parser.add_argument("--json", metavar="PATH", help="write the matrix as JSON")
    parser.add_argument("--markdown", metavar="PATH", help="write the matrix as Markdown")
    args = parser.parse_args(argv)

    samples = load_manifest(args.manifest)
    described, pairs = matrix(samples)

    print(f"{len(described)} samples, {len(pairs)} pairs\n")
    for item in described:
        print(f"  {item['label']:14s} {item['size']:>8}  {item['tag']:8s} "
              f"{item['soc']:8s} {item['platform']:6s} {item['os']}")
    print()
    by_bytes = sorted(pairs, key=lambda pair: pair["percent_differing"])
    for pair in by_bytes:
        print(f"  {pair['left']:>14s} vs {pair['right']:<14s} "
              f"{pair['differing_bytes']:>8} ({pair['percent_differing']} %)")

    if args.json:
        with open(args.json, "w") as handle:
            json.dump({"samples": described, "pairs": pairs}, handle, indent=2)
            handle.write("\n")
    if args.markdown:
        with open(args.markdown, "w") as handle:
            handle.write(render_markdown(described, pairs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
