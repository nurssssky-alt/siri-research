#!/usr/bin/env python3
"""Compare device reports across two machines or two configurations.

The whole research question is a comparison — A14 against M1, iOS against
iPadOS, Neural Engine against CPU — so the comparison has to be as strict about
what it does not know as about what it measured.

Rules this tool follows:

  * A model measured on one side only is reported as `missing`, never as
    zero-difference or as a win for the side that happened to run.
  * A timing is compared only when both sides executed the model with the same
    policy and the same iteration count. Otherwise the pair is `not comparable`
    and no ratio is printed.
  * Ratios below 1 are printed as a speedup, above 1 as a slowdown, so the
    direction is never read backwards.
  * A report that never executed is excluded from timing, but still listed, so
    a failed run cannot quietly vanish from the record.

    python3 scripts/compare_device_reports.py results/a14 results/m1
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load_reports(paths: list[Path]) -> dict[str, list[dict]]:
    """Group reports by a key that is (model, policy, iterations).

    A single file may hold one report or an array, and a directory may hold any
    number of files, because the CLI writes arrays and the app writes one report
    at a time.
    """
    grouped: dict[str, list[dict]] = {}
    for path in paths:
        files = sorted(path.glob("*.json")) if path.is_dir() else [path]
        for file in files:
            try:
                data = json.loads(file.read_text())
            except (json.JSONDecodeError, OSError):
                continue
            items = data if isinstance(data, list) else [data]
            for report in items:
                if not isinstance(report, dict):
                    continue
                key = report_key(report)
                grouped.setdefault(key, []).append(report)
    return grouped


def report_key(report: dict) -> str:
    experiment = report.get("experiment") or {}
    metrics = report.get("metrics") or {}
    iterations = metrics.get("iterations")
    policy = experiment.get("compute_policy", "?")
    model = experiment.get("id", "?")
    return f"{model}|{policy}|{iterations if iterations is not None else '?'}"


def label(report: dict) -> str:
    runtime = report.get("runtime") or {}
    device = runtime.get("device") or {}
    return device.get("model") or runtime.get("os_name") or "unknown"


def executed(report: dict) -> bool:
    return ((report.get("stages") or {}).get("executed") or {}).get("ok") is True


def finding(a: list[dict], b: list[dict]) -> dict:
    """Compare one group of reports from side A against side B."""
    a_ok = [r for r in a if executed(r)]
    b_ok = [r for r in b if executed(r)]

    result: dict = {"a_runs": len(a), "b_runs": len(b),
                    "a_executed": len(a_ok), "b_executed": len(b_ok)}

    if not a_ok and not b_ok:
        result["status"] = "neither side executed"
        return result
    if not a_ok or not b_ok:
        result["status"] = "missing"
        result["missing_on"] = "a" if not a_ok else "b"
        return result

    def median(reports: list[dict]) -> float | None:
        values = [(r.get("metrics") or {}).get("median_latency_ms") for r in reports]
        values = [v for v in values if isinstance(v, (int, float))]
        return sorted(values)[len(values) // 2] if values else None

    a_ms, b_ms = median(a_ok), median(b_ok)
    if a_ms is None or b_ms is None:
        result["status"] = "no timing"
        return result

    result["a_median_ms"] = round(a_ms, 4)
    result["b_median_ms"] = round(b_ms, 4)
    if a_ms <= 0 or b_ms <= 0:
        result["status"] = "invalid timing"
        return result
    ratio = b_ms / a_ms
    result["ratio_b_over_a"] = round(ratio, 4)
    result["reading"] = (f"B is {1 / ratio:.2f}x faster" if ratio < 1
                         else f"B is {ratio:.2f}x slower")
    result["status"] = "compared"

    # Correctness travels with the timing: a faster run that computes the wrong
    # answer is not an improvement.
    for side, reports in (("a", a_ok), ("b", b_ok)):
        verdicts = [(r.get("correctness") or {}).get("passed") for r in reports]
        result[f"{side}_correct"] = all(v is True for v in verdicts) if verdicts else None
    return result


def summarise(grouped_a: dict, grouped_b: dict) -> dict:
    keys = sorted(set(grouped_a) | set(grouped_b))
    rows = []
    for key in keys:
        rows.append({"key": key,
                     **finding(grouped_a.get(key, []), grouped_b.get(key, []))})
    counted = [r for r in rows if r.get("status") == "compared"]
    return {
        "pairs": len(rows),
        "compared": len(counted),
        "missing": sum(1 for r in rows if r.get("status") == "missing"),
        "not_executed": sum(1 for r in rows if r.get("status") == "neither side executed"),
        "rows": rows,
    }


def render(summary: dict, title_a: str, title_b: str) -> str:
    lines = [f"A = {title_a}", f"B = {title_b}", ""]
    lines.append(f"{'model | policy | iters':44} {'A ms':>9} {'B ms':>9}  verdict")
    lines.append("-" * 100)
    for row in summary["rows"]:
        left = row.get("a_median_ms")
        right = row.get("b_median_ms")
        verdict = row.get("reading") or row.get("status", "")
        if row.get("status") == "missing":
            verdict = f"missing on {row['missing_on'].upper()}"
        lines.append(
            f"{row['key']:44} "
            f"{(f'{left:.2f}' if left is not None else '—'):>9} "
            f"{(f'{right:.2f}' if right is not None else '—'):>9}  {verdict}")
    lines.append("")
    lines.append(f"{summary['compared']} of {summary['pairs']} pairs compared; "
                 f"{summary['missing']} missing on one side; "
                 f"{summary['not_executed']} never executed")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("a", help="directory or file for side A")
    parser.add_argument("b", help="directory or file for side B")
    parser.add_argument("--json", default=None)
    parser.add_argument("--label-a", default=None)
    parser.add_argument("--label-b", default=None)
    args = parser.parse_args()

    grouped_a = load_reports([Path(args.a)])
    grouped_b = load_reports([Path(args.b)])
    if not grouped_a and not grouped_b:
        print("no reports found on either side", file=sys.stderr)
        return 1

    summary = summarise(grouped_a, grouped_b)
    name_a = args.label_a or Path(args.a).name
    name_b = args.label_b or Path(args.b).name
    print(render(summary, name_a, name_b))
    if args.json:
        Path(args.json).write_text(json.dumps(summary, indent=1))

    # A pair missing on one side is not a failure of the tool, but it is the one
    # thing a reader must not miss.
    return 0 if summary["compared"] else 2


if __name__ == "__main__":
    sys.exit(main())
