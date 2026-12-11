#!/usr/bin/env python3
"""Check the generated references against the models' own CPU execution.

The reference JSON is the ground truth for every device run, so it has to be
right before any device is measured. This script loads each generated
.mlpackage with Core ML on CPU only, runs it on the reference input, and
compares the output with the numpy reference using the same tolerance the
report uses.

    python3 scripts/check_references.py models/generated
    python3 scripts/check_references.py models/generated --only M04 --verbose

Exits non-zero if any model disagrees with its reference. A disagreement here
means the generator and its reference have drifted apart, and every device
result for that model would be meaningless.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

try:
    import coremltools as ct
except ImportError:  # pragma: no cover
    sys.exit("coremltools is required: python3 -m pip install coremltools numpy")


def load_reference(path: Path) -> dict:
    return json.loads(path.read_text())


def to_array(tensor: dict) -> np.ndarray:
    return np.asarray(tensor["values"], dtype=np.float32).reshape(tensor["shape"])


def compare(actual: np.ndarray, expected: np.ndarray) -> dict:
    a = actual.astype(np.float64).reshape(-1)
    e = expected.astype(np.float64).reshape(-1)
    if a.size != e.size:
        return {"error": f"size {a.size} != reference {e.size}"}
    diff = np.abs(a - e)
    denom = np.maximum(np.abs(e), 1e-6)
    na = float(np.linalg.norm(a))
    ne = float(np.linalg.norm(e))
    cosine = float(np.dot(a, e) / (na * ne)) if na > 0 and ne > 0 else 1.0
    return {
        "max_abs_error": float(diff.max()) if diff.size else 0.0,
        "max_rel_error": float((diff / denom).max()) if diff.size else 0.0,
        "cosine_similarity": cosine,
    }


def check(package: Path, reference_path: Path, verbose: bool) -> dict:
    reference = load_reference(reference_path)
    tolerance = float(reference.get("tolerance", 1e-3))
    model = ct.models.MLModel(str(package), compute_units=ct.ComputeUnit.CPU_ONLY)

    inputs = {name: to_array(t) for name, t in reference["inputs"].items()}
    expected = to_array(reference["outputs"]["output"])

    spec_inputs = {i.name: i for i in model.get_spec().description.input}
    # M06/M09 take integer tokens; Core ML will not accept a float array there.
    for name, desc in spec_inputs.items():
        if name in inputs and desc.type.WhichOneof("Type") == "multiArrayType":
            if desc.type.multiArrayType.dataType == 131:  # INT32
                inputs[name] = inputs[name].astype(np.int32)

    out = model.predict(inputs)
    key = next(iter(out))
    actual = np.asarray(out[key]).reshape(expected.shape)
    stats = compare(actual, expected)
    stats["model"] = package.stem
    stats["tolerance"] = tolerance
    stats["passed"] = "error" not in stats and stats["max_abs_error"] <= tolerance
    if verbose:
        stats["first_values"] = [float(v) for v in actual.reshape(-1)[:4]]
        stats["reference_values"] = [float(v) for v in expected.reshape(-1)[:4]]
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", default="models/generated")
    parser.add_argument("--only", action="append", default=None)
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--json", default=None, help="write the comparison here")
    args = parser.parse_args()

    directory = Path(args.directory)
    if not directory.is_dir():
        sys.exit(f"{directory}: not a directory")

    packages = sorted(p for p in directory.glob("*.mlpackage"))
    if args.only:
        packages = [p for p in packages
                    if any(p.stem == o or p.stem.startswith(o + "-") for o in args.only)]
    if not packages:
        sys.exit(f"{directory}: no .mlpackage found")

    results = []
    failures = 0
    for package in packages:
        stem = package.stem
        ref_candidates = [directory / f"{stem}.reference.json"]
        if stem.endswith("-fp16") or stem.endswith("-int8"):
            ref_candidates.insert(0, directory / f"{stem.rsplit('-', 1)[0]}.reference.json")
        reference_path = next((p for p in ref_candidates if p.exists()), None)
        if reference_path is None:
            print(f"{stem:<16} SKIP  no reference file")
            results.append({"model": stem, "skipped": "no reference"})
            continue
        try:
            stats = check(package, reference_path, args.verbose)
        except Exception as exc:  # noqa: BLE001 - report, do not hide
            print(f"{stem:<16} ERROR {type(exc).__name__}: {exc}")
            results.append({"model": stem, "error": f"{type(exc).__name__}: {exc}"})
            failures += 1
            continue
        verdict = "PASS" if stats.get("passed") else "FAIL"
        if not stats.get("passed"):
            failures += 1
        detail = (stats.get("error") or
                  f"max_abs={stats['max_abs_error']:.3e} "
                  f"cos={stats['cosine_similarity']:.6f} tol={stats['tolerance']:.1e}")
        print(f"{stem:<16} {verdict}  {detail}")
        results.append(stats)

    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1))
    print(f"\n{len(results) - failures}/{len(results)} models agree with their reference")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
