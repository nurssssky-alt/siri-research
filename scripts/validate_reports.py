#!/usr/bin/env python3
"""Validate and compare Siri Research Lab reports.

Two jobs, both of which exist because a report that looks plausible is not the
same as a report that is correct.

    python3 scripts/validate_reports.py results/a14/*.json
    python3 scripts/compare_device_reports.py results/a14 results/m1

`validate` checks every report against schemas/experiment-report.schema.json and
then against a handful of rules the schema cannot express: a report that claims
a runtime but carries no executable stages, a plan whose device counts do not
add up, a correctness claim with no reference, a report that leaks an
identifier. Those cross-field rules are where a broken measurement actually
shows up; the schema only rules out broken syntax.

No third-party validator is required. `jsonschema` is used when installed, and
a small built-in validator covers the subset of the schema this project uses
otherwise, so CI does not need a network install to check its own output.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "experiment-report.schema.json"

# A report is publishable only if it carries nothing that identifies a person or
# a specific device instance.
FORBIDDEN_KEYS = {
    "udid", "serial", "serial_number", "idfa", "idfv", "advertising_id",
    "vendor_id", "apple_id", "email", "hostname", "device_name", "user",
    "username", "account", "imei", "meid", "ecid", "wifi_mac", "bluetooth_mac",
}
FORBIDDEN_PATTERNS = [
    (re.compile(r"\b[0-9a-fA-F]{40}\b"), "40-hex identifier"),
    (re.compile(r"\b[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12}\b", re.I),
     "UUID-shaped identifier"),
    (re.compile(r"/Users/[^\s\"]+"), "home directory path"),
    (re.compile(r"/var/mobile/[^\s\"]+"), "device container path"),
    (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"), "email address"),
]
# report_id and generated_at are excluded: the first is a random label, the
# second is a timestamp, and neither identifies a person.
EXEMPT_KEYS = {"report_id", "generated_at"}


def load_schema() -> dict:
    return json.loads(SCHEMA_PATH.read_text())


def walk(node, key=None, path="$"):
    """Yield (path, key, value) for every leaf and container, keys included."""
    if isinstance(node, dict):
        for k, v in node.items():
            yield f"{path}.{k}", k, v
            yield from walk(v, k, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield f"{path}[{i}]", key, v
            yield from walk(v, key, f"{path}[{i}]")


def check_privacy(report: dict) -> list[str]:
    problems = []
    for path, key, value in walk(report):
        if key and key.lower() in FORBIDDEN_KEYS and key not in EXEMPT_KEYS:
            problems.append(f"{path}: forbidden key '{key}'")
        if isinstance(value, str) and key not in EXEMPT_KEYS:
            for pattern, label in FORBIDDEN_PATTERNS:
                if pattern.search(value):
                    problems.append(f"{path}: looks like a {label}: {value[:60]}")
    return problems


def check_consistency(report: dict) -> list[str]:
    problems = []
    stages = report.get("stages") or {}
    runtime = report.get("runtime") or {}

    executed_ok = (stages.get("executed") or {}).get("ok") is True
    if runtime.get("status") == "ok" and not executed_ok:
        problems.append("runtime.status is 'ok' but stages.executed is not ok")

    if runtime.get("backend_verified") is True and not executed_ok:
        problems.append("backend_verified requires a successful execution")

    plan = report.get("compute_plan")
    if plan:
        parts = sum(plan.get(k, 0) for k in ("cpu", "gpu", "neural_engine", "unassigned"))
        total = plan.get("total_operations")
        if total is not None and parts != total:
            problems.append(
                f"compute_plan device counts sum to {parts} but total_operations is {total}")
        stated = plan.get("neural_engine", 0)
        if stated and not any((stages.get(k) or {}).get("ok") for k in ("compiled", "loaded")):
            problems.append("plan counts Neural Engine operations but the model never loaded")

    correctness = report.get("correctness")
    if correctness:
        if correctness.get("passed") is True and correctness.get("max_abs_error") is None:
            problems.append("correctness.passed without a measured max_abs_error")
        if correctness.get("reference") == "none" and correctness.get("passed") is not None:
            problems.append("a verdict was recorded without a reference to compare against")

    metrics = report.get("metrics") or {}
    for key in ("median_latency_ms", "p95_latency_ms"):
        if metrics.get(key) == 0:
            problems.append(f"metrics.{key} is exactly 0; a missing value must be omitted")
    warm = metrics.get("warm_latency_ms")
    if warm is not None and metrics.get("median_latency_ms") is not None and len(warm) == 0:
        problems.append("median present with an empty sample list")

    if report.get("schema_version") != 1:
        problems.append(f"unknown schema_version {report.get('schema_version')}")
    return problems


def builtin_validate(report: dict, schema: dict) -> list[str]:
    """Check the subset of the schema that this project actually uses.

    Covers required keys, additionalProperties false, scalar types, enums,
    consts, patterns and nullability. Anything more exotic is left to
    `jsonschema` when it is installed.
    """
    problems: list[str] = []

    def type_ok(value, spec) -> bool:
        if value is None:
            return True
        if isinstance(spec, str):
            return {"object": isinstance(value, dict),
                    "array": isinstance(value, list),
                    "string": isinstance(value, str),
                    "integer": isinstance(value, int) and not isinstance(value, bool),
                    "number": isinstance(value, (int, float)) and not isinstance(value, bool),
                    "boolean": isinstance(value, bool)}.get(spec, True)

    def visit(value, spec, path):
        if value is None:
            return
        if "const" in spec and value != spec["const"]:
            problems.append(f"{path}: expected const {spec['const']!r}, got {value!r}")
        if "enum" in spec and value not in spec["enum"]:
            problems.append(f"{path}: {value!r} not in {spec['enum']}")
        if "type" in spec:
            types = spec["type"] if isinstance(spec["type"], list) else [spec["type"]]
            if not any(type_ok(value, t) for t in types):
                problems.append(f"{path}: {type(value).__name__} is not {types}")
                return
        if isinstance(value, str) and "pattern" in spec:
            if not re.search(spec["pattern"], value):
                problems.append(f"{path}: {value!r} does not match {spec['pattern']}")
        if isinstance(value, dict):
            for req in spec.get("required", []):
                if req not in value:
                    problems.append(f"{path}: missing required '{req}'")
            props = spec.get("properties", {})
            if spec.get("additionalProperties") is False:
                for k in value:
                    if k not in props:
                        problems.append(f"{path}: unexpected key '{k}'")
            for k, v in value.items():
                if k in props:
                    visit(v, props[k], f"{path}.{k}")
        if isinstance(value, list):
            if "minItems" in spec and len(value) < spec["minItems"]:
                problems.append(f"{path}: fewer than {spec['minItems']} items")
            item_spec = spec.get("items")
            if item_spec:
                for i, v in enumerate(value):
                    visit(v, item_spec, f"{path}[{i}]")

    visit(report, schema, "$")
    return problems


def validate_one(path: Path, schema: dict, use_jsonschema: bool) -> list[str]:
    try:
        report = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        return [f"{path}: not JSON: {exc}"]
    problems = builtin_validate(report, schema)
    if use_jsonschema:
        try:
            import jsonschema  # type: ignore
            validator = jsonschema.Draft202012Validator(schema)
            for err in validator.iter_errors(report):
                problems.append(f"$: {err.message}")
        except ImportError:
            pass
    problems += check_consistency(report)
    problems += check_privacy(report)
    return problems


def expand(paths: list[Path]) -> list[Path]:
    """Accept files, directories and JSON arrays of reports."""
    found: list[Path] = []
    for path in paths:
        if path.is_dir():
            found.extend(sorted(path.glob("*.json")))
        elif path.exists():
            found.append(path)
    unique: list[Path] = []
    seen = set()
    for p in found:
        if p.resolve() not in seen:
            seen.add(p.resolve())
            unique.append(p)
    return unique


def iter_reports(path: Path):
    """Yield (report, origin) for a single report or an array of them."""
    data = json.loads(path.read_text())
    if isinstance(data, list):
        for i, r in enumerate(data):
            yield r, f"{path.name}[{i}]"
    else:
        yield data, path.name


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", help="report files or directories")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--json", default=None, help="write the findings here")
    args = parser.parse_args()

    schema = load_schema()
    try:
        import jsonschema  # noqa: F401
        use_jsonschema = True
    except ImportError:
        use_jsonschema = False

    all_problems: list[dict] = []
    checked = 0
    for path in expand([Path(p) for p in args.paths]):
        for report, origin in iter_reports(path):
            checked += 1
            problems = []
            problems += builtin_validate(report, schema)
            if use_jsonschema:
                try:
                    import jsonschema
                    for err in jsonschema.Draft202012Validator(schema).iter_errors(report):
                        problems.append(f"$: {err.message}")
                except ImportError:
                    pass
            problems += check_consistency(report)
            problems += check_privacy(report)
            if problems:
                all_problems.append({"report": origin, "problems": problems})
                if not args.quiet:
                    print(f"{origin}")
                    for p in problems:
                        print(f"  - {p}")

    if args.json:
        Path(args.json).write_text(json.dumps(
            {"checked": checked, "failures": all_problems}, indent=1))

    if all_problems:
        print(f"\n{len(all_problems)} of {checked} reports failed validation")
        return 1
    print(f"{checked} reports valid"
          + ("" if use_jsonschema else " (built-in checks; jsonschema not installed)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
