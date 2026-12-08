#!/usr/bin/env python3
"""Aggregate a model inventory into a compact, publishable summary.

Input:  the TSV from ``discover_models.sh`` and optionally the JSON from
        ``inspect_metadata.py``.
Output: ``summary.json`` plus an optional Markdown report.

The summary answers the questions a compatibility investigation asks first:
which architecture variants exist on this system, for which model families,
and whether any Apple Intelligence model payloads are present at all.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
from typing import Any, Dict, Iterable, List

ARCH_RE = re.compile(r"^(H[0-9]+[A-Za-z]?|universal|jit|intel|M[0-9]+)$")

AI_PAYLOAD_HINTS = (
    "instruct_3b",
    "instruct_300m",
    "nlrouter",
    "tool_retrieval",
    "detokenizer",
    "AppleEmbeddingModel",
    "tokenizer_v1",
)

MODEL_FAMILY_HINTS = (
    ("apple-intelligence-planner", ("planner", "nlrouter", "tool_retrieval")),
    ("apple-foundation-model", ("instruct_3b", "instruct_300m", "fm.language")),
    ("speech", ("detokenizer", "tokenizer", "asr", "tts", "voiceactions", "wavernn")),
    ("vision", ("imagesegmentation", "objectdetection", "imagesaliency",
                "textrecognition", "coresceneunderstanding", "vlk", "captioning")),
    ("dictation", ("megatron", "u2head", "ctc", "sfspeech")),
)


def read_tsv(path: str) -> List[Dict[str, str]]:
    rows: List[Dict[str, str]] = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        header = fh.readline().rstrip("\n").split("\t")
        for line in fh:
            line = line.rstrip("\n")
            if not line:
                continue
            values = line.split("\t")
            if len(values) < len(header):
                values += [""] * (len(header) - len(values))
            rows.append(dict(zip(header, values)))
    return rows


def family_of(path: str) -> str:
    lowered = path.lower()
    for name, hints in MODEL_FAMILY_HINTS:
        if any(hint in lowered for hint in hints):
            return name
    return "other"


def gather_variants(rows: Iterable[Dict[str, str]],
                    metadata: Dict[str, Any] | None) -> Dict[str, List[str]]:
    """Map every model container to the architecture variants it carries."""
    rows = list(rows)
    variants: Dict[str, set] = collections.defaultdict(set)

    for row in rows:
        cell = (row.get("arch_variants") or "").strip()
        if not cell:
            continue
        key = row["path"].rstrip("/")
        for token in cell.split(","):
            token = token.strip()
            if not token:
                continue
            token = token.split(".")[0]
            if ARCH_RE.match(token):
                variants[key].add(token)

    if metadata:
        for entry in metadata.get("entries", []):
            key = entry["path"].rstrip("/")
            own = entry.get("arch_variant")
            if own:
                variants[key].add(own)
            for variant in entry.get("arch_variants", []) or []:
                name = variant.get("variant")
                if name:
                    variants[key].add(name)

    # Split weight files carry the chip in their own name, next to the model:
    # ``cnn_frame_enhancer_1080p.H13.espresso.hwx``.
    for row in rows:
        key = row["path"].rstrip("/")
        for token in re.split(r"[/.]", row["path"]):
            if ARCH_RE.match(token) and token not in ("model",):
                variants[key].add(token)

    return {key: sorted(value) for key, value in variants.items()}


def summarize(rows: List[Dict[str, str]], metadata: Dict[str, Any] | None) -> Dict[str, Any]:
    kinds = collections.Counter()
    sizes: Dict[str, int] = collections.Counter()
    variant_counter: collections.Counter = collections.Counter()
    per_family: Dict[str, Dict[str, Any]] = collections.defaultdict(
        lambda: {"assets": 0, "bytes": 0, "variants": collections.Counter()})
    ai_hits: List[Dict[str, Any]] = []

    variants = gather_variants(rows, metadata)

    for row in rows:
        kind = row.get("kind") or "unknown"
        path = row.get("path") or ""
        size_kib = int(row.get("size_kib") or 0)
        kinds[kind] += 1
        sizes[kind] += size_kib
        family = family_of(path)
        per_family[family]["assets"] += 1
        per_family[family]["bytes"] += size_kib * 1024
        for variant in variants.get(path.rstrip("/"), []):
            variant_counter[variant] += 1
            per_family[family]["variants"][variant] += 1
        lowered = path.lower()
        if any(hint in lowered for hint in AI_PAYLOAD_HINTS):
            ai_hits.append({
                "path": path,
                "kind": kind,
                "size_kib": size_kib,
                "family": family,
                "variants": variants.get(path.rstrip("/"), []),
            })

    families = {}
    for name, info in per_family.items():
        families[name] = {
            "assets": info["assets"],
            "bytes": info["bytes"],
            "variants": dict(info["variants"].most_common()),
        }

    arch_union = sorted(variant_counter, key=_arch_sort_key)
    return {
        "counts_by_kind": dict(kinds.most_common()),
        "bytes_by_kind": dict(sizes.most_common()),
        "arch_variant_histogram": dict(variant_counter.most_common()),
        "arch_variants_present": arch_union,
        "families": dict(sorted(families.items(), key=lambda kv: -kv[1]["assets"])),
        "apple_intelligence_payload_hits": ai_hits,
        "apple_intelligence_payload_count": len(ai_hits),
        "containers_with_arch_variants": len(variants),
        "variant_matrix": [
            {"container": key, "variants": value}
            for key, value in sorted(variants.items(),
                                     key=lambda kv: -len(kv[1]))[:200]
        ],
    }


def _arch_sort_key(name: str):
    match = re.match(r"^([HM])([0-9]+)([A-Za-z]?)$", name)
    if match:
        return (0, match.group(1), int(match.group(2)), match.group(3))
    order = {"universal": (1, "", 0, ""), "jit": (2, "", 0, ""), "intel": (3, "", 0, "")}
    return order.get(name, (9, name, 0, ""))


def render_markdown(summary: Dict[str, Any], title: str) -> str:
    lines = ["# %s" % title, ""]
    lines.append("Generated by `scripts/analyze_inventory.py`.")
    lines.append("")
    lines.append("## Counts by artefact kind")
    lines.append("")
    lines.append("| kind | entries | MiB |")
    lines.append("| --- | ---: | ---: |")
    for kind, count in summary["counts_by_kind"].items():
        mib = summary["bytes_by_kind"].get(kind, 0) / 1024.0
        lines.append("| `%s` | %d | %.1f |" % (kind, count, mib))
    lines.append("")
    lines.append("## Architecture variants found")
    lines.append("")
    if summary["arch_variants_present"]:
        lines.append("| variant | containers |")
        lines.append("| --- | ---: |")
        for variant, count in summary["arch_variant_histogram"].items():
            lines.append("| `%s` | %d |" % (variant, count))
    else:
        lines.append("_No per-architecture sub-bundles were found._")
    lines.append("")
    lines.append("## Model families")
    lines.append("")
    lines.append("| family | artefacts | MiB | variants |")
    lines.append("| --- | ---: | ---: | --- |")
    for name, info in summary["families"].items():
        variant_text = ", ".join("`%s`" % v for v in info["variants"]) or "—"
        lines.append("| %s | %d | %.1f | %s |"
                     % (name, info["assets"], info["bytes"] / 1048576.0, variant_text))
    lines.append("")
    lines.append("## Apple Intelligence payloads")
    lines.append("")
    if summary["apple_intelligence_payload_hits"]:
        lines.append("| path | kind | MiB | variants |")
        lines.append("| --- | --- | ---: | --- |")
        for hit in summary["apple_intelligence_payload_hits"][:100]:
            variant_text = ", ".join("`%s`" % v for v in hit["variants"]) or "—"
            lines.append("| `%s` | %s | %.1f | %s |"
                         % (hit["path"], hit["kind"], hit["size_kib"] / 1024.0, variant_text))
    else:
        lines.append("No Apple Intelligence model payload was found on this system.")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", help="TSV from discover_models.sh")
    parser.add_argument("--metadata", help="JSON from inspect_metadata.py")
    parser.add_argument("-o", "--output", default="results/analysis/summary.json")
    parser.add_argument("--markdown", help="write a Markdown report here")
    parser.add_argument("--title", default="Model inventory summary")
    args = parser.parse_args()

    rows = read_tsv(args.inventory)
    metadata = None
    if args.metadata and os.path.exists(args.metadata):
        with open(args.metadata, encoding="utf-8") as fh:
            metadata = json.load(fh)

    summary = summarize(rows, metadata)
    summary["inventory_rows"] = len(rows)
    summary["source_inventory"] = os.path.basename(args.inventory)
    summary["source_metadata"] = os.path.basename(args.metadata) if args.metadata else None

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
        fh.write("\n")
    print("wrote %s" % args.output)

    if args.markdown:
        os.makedirs(os.path.dirname(os.path.abspath(args.markdown)), exist_ok=True)
        with open(args.markdown, "w", encoding="utf-8") as fh:
            fh.write(render_markdown(summary, args.title))
        print("wrote %s" % args.markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
