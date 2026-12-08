#!/usr/bin/env python3
"""Determine the E5 / ANE platform of the host machine, empirically.

Method
------
1. Build a tiny ML Program (a 64-element vector that goes through relu and
   softmax; no third-party weights) with coremltools.
2. Compile it with ``coremlcompiler`` into a ``.mlmodelc``.
3. Load the compiled model under three Core ML compute-unit policies. Loading
   makes Core ML specialise the program for the local hardware, which creates
   ``model.specialization.bundle/<PLATFORM>.bundle`` next to the model when an
   E5 platform is available.
4. Report the directory names that appeared, the compute plan device usage and
   a measured inference latency.

The directory name (``H13.bundle``, ``H13G.bundle``, ``universal.bundle``,
``jit.bundle``, ``intel.bundle``) is the platform name the Espresso E5 loader
uses for this SoC. That value is exactly what an Apple Intelligence model must
match to load on a given device.

Requires: coremltools (a Python with a supported ABI), Xcode command line tools.
Missing pieces degrade to a partial report instead of a failure.

Usage:
    coreml_platform_probe.py [-o platform-probe.json] [--workdir DIR]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional

BUNDLE_SUFFIXES = (".bundle",)
PLATFORM_HINTS = ("H10", "H11", "H12", "H13", "H14", "H15", "H16", "H17", "H18",
                  "M9", "M10", "M11", "universal", "jit", "intel")


def run(cmd: List[str], timeout: int = 900) -> Dict[str, Any]:
    started = time.time()
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
        return {
            "command": cmd,
            "exit_code": proc.returncode,
            "stdout": proc.stdout.decode("utf-8", "replace")[-4000:],
            "stderr": proc.stderr.decode("utf-8", "replace")[-4000:],
            "seconds": round(time.time() - started, 2),
        }
    except (OSError, subprocess.SubprocessError) as exc:
        return {"command": cmd, "error": str(exc), "seconds": round(time.time() - started, 2)}


def find_coremlcompiler() -> Optional[str]:
    """Locate coremlcompiler: PATH, xcrun, or an Xcode toolchain copy."""
    for candidate in ("coremlcompiler", "coremlc"):
        path = shutil.which(candidate)
        if path:
            return path
    probe = run(["xcrun", "--find", "coremlcompiler"], timeout=60)
    if probe.get("exit_code") == 0 and probe.get("stdout", "").strip():
        return probe["stdout"].strip()
    bases = ["/Applications"]
    for base in bases:
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            if not name.startswith("Xcode"):
                continue
            candidate = os.path.join(
                base, name, "Contents/Developer/Toolchains/XcodeDefault.xctoolchain",
                "usr/bin/coremlcompiler")
            if os.path.exists(candidate):
                return candidate
    return None


def build_probe_model(workdir: str) -> Dict[str, Any]:
    try:
        import coremltools as ct  # noqa: PLC0415 - optional dependency
        from coremltools.converters.mil import Builder as mb  # noqa: PLC0415
        from coremltools.converters.mil.mil import types  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        return {"status": "unavailable", "error": str(exc),
                "hint": "install coremltools with a Python version that has wheels"}

    @mb.program(input_specs=[mb.TensorSpec(shape=(1, 64), dtype=types.fp16)])
    def program(x):
        return mb.softmax(x=mb.relu(x=x))

    package = os.path.join(workdir, "platform_probe.mlpackage")
    try:
        model = ct.convert(program,
                           minimum_deployment_target=ct.target.macOS13,
                           compute_units=ct.ComputeUnit.CPU_AND_NE)
        model.save(package)
    except Exception as exc:  # noqa: BLE001
        return {"status": "failed", "error": str(exc)}
    return {"status": "ok", "mlpackage": package, "coremltools": ct.__version__}


# Models that ship with macOS and can be loaded by Core ML. They are copied
# (never modified in place) so Core ML can write its specialisation next to the
# copy. An ML Program container (one with ``model.mil``) is preferred, because
# only ML Programs are specialised per ANE platform.
SYSTEM_MODEL_CANDIDATES = (
    "/System/Library/DuetExpertCenter/Assets/Assets.bundle/AssetData",
    "/System/Library/Frameworks/SoundAnalysis.framework/Versions/A/Resources",
    "/System/Library/PrivateFrameworks/TextRecognition.framework/Versions/A/Resources",
    "/System/Library/PrivateFrameworks/VoiceActions.framework/Versions/A/Resources",
)


def _is_mlprogram(path: str) -> bool:
    return os.path.isdir(path) and os.path.exists(os.path.join(path, "model.mil"))


def find_system_model() -> Optional[str]:
    """A loadable ``.mlmodelc`` from the system, preferring an ML Program."""
    best: Optional[str] = None
    for root in SYSTEM_MODEL_CANDIDATES:
        if not os.path.isdir(root):
            continue
        for base, dirs, _files in os.walk(root):
            for name in sorted(dirs):
                if not name.endswith(".mlmodelc"):
                    continue
                candidate = os.path.join(base, name)
                if _is_mlprogram(candidate):
                    return candidate
                best = best or candidate
            if base.count(os.sep) - root.count(os.sep) > 3:
                dirs[:] = []
    return best


def copy_system_model(workdir: str, report: Dict[str, Any]) -> Optional[str]:
    """Copy a shipped model into the work directory and return the copy."""
    source = find_system_model()
    report["system_model_source"] = source
    if not source:
        return None
    target = os.path.join(workdir, os.path.basename(source))
    try:
        if os.path.isdir(source):
            shutil.copytree(source, target, symlinks=False)
        else:
            shutil.copy2(source, target)
    except OSError as exc:
        report["system_model_copy_error"] = str(exc)
        return None
    return target


def existing_platform_bundles(model_path: str) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    for root, dirs, _files in os.walk(model_path):
        for name in list(dirs):
            for suffix in BUNDLE_SUFFIXES:
                if name.endswith(suffix):
                    platform = name[:-len(suffix)]
                    entry = {
                        "dir": os.path.relpath(os.path.join(root, name), model_path),
                        "platform": platform,
                    }
                    contained = []
                    for sub_root, _sub_dirs, sub_files in os.walk(os.path.join(root, name)):
                        for filename in sub_files:
                            contained.append(os.path.relpath(
                                os.path.join(sub_root, filename), os.path.join(root, name)))
                            if len(contained) > 20:
                                break
                        if len(contained) > 20:
                            break
                    entry["files"] = contained
                    results.append(entry)
                    dirs.remove(name)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", default="results/system-info/platform-probe.json")
    parser.add_argument("--workdir", default=None)
    parser.add_argument("--keep", action="store_true", help="keep the work directory")
    args = parser.parse_args()

    workdir = args.workdir or tempfile.mkdtemp(prefix="e5-platform-probe-")
    os.makedirs(workdir, exist_ok=True)

    report: Dict[str, Any] = {"workdir": workdir, "steps": {}}

    report["steps"]["build"] = build_probe_model(workdir)

    compiler = find_coremlcompiler()
    report["coremlcompiler"] = compiler
    package = report["steps"]["build"].get("mlpackage")
    if package and not compiler:
        report["status"] = "no-coremlcompiler"
        _write(args.output, report)
        return 0

    compiled_dir = os.path.join(workdir, "compiled")
    os.makedirs(compiled_dir, exist_ok=True)

    modelc: Optional[str] = None
    if package:
        compile_result = run([compiler, "compile", package, compiled_dir])
        report["steps"]["compile"] = compile_result
        candidate = os.path.join(
            compiled_dir, os.path.basename(package).replace(".mlpackage", ".mlmodelc"))
        if os.path.exists(candidate):
            modelc = candidate
    else:
        # coremltools could not build the probe. Fall back to a model that the
        # system already ships, copied into a writable directory so that Core ML
        # can specialise it in place. This keeps the experiment available even
        # on a Python version without coremltools wheels.
        modelc = copy_system_model(workdir, report)

    report["mlmodelc"] = modelc
    if not modelc:
        report["status"] = "no-model"
        _write(args.output, report)
        return 0

    swift_src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "probes", "coreml_load.swift")
    swift_bin = os.path.join(workdir, "coreml_load")
    report["steps"]["swiftc"] = run(["swiftc", "-O", swift_src, "-o", swift_bin])

    loads: Dict[str, Any] = {}
    for policy in ("ane", "all", "gpu", "cpu"):
        before = {entry["platform"] for entry in existing_platform_bundles(modelc)}
        if not os.path.exists(swift_bin):
            loads[policy] = {"status": "no-loader"}
            continue
        result = run([swift_bin, modelc, policy], timeout=300)
        after = existing_platform_bundles(modelc)
        new_platforms = sorted({entry["platform"] for entry in after} - before)
        loads[policy] = {
            "exit_code": result.get("exit_code"),
            "output": _parse_tsv(result.get("stdout", "")),
            "new_platform_bundles": new_platforms,
            "platform_bundles": after,
            "stderr_tail": result.get("stderr", "")[-800:],
        }
    report["steps"]["loads"] = loads

    all_platforms = sorted({entry["platform"]
                            for entry in existing_platform_bundles(modelc)})
    report["platforms_observed"] = all_platforms
    report["platform_guess"] = _guess(all_platforms)
    report["status"] = "ok"

    if not args.keep:
        shutil.rmtree(workdir, ignore_errors=True)
        report["workdir"] = "<removed>"

    _write(args.output, report)
    return 0


def _parse_tsv(text: str) -> Dict[str, Any]:
    parsed: Dict[str, Any] = {}
    for line in text.splitlines():
        if "\t" not in line:
            continue
        key, _, value = line.partition("\t")
        parsed[key] = value
    return parsed


def _guess(platforms: List[str]) -> str:
    concrete = [p for p in platforms if p.startswith(("H", "M"))]
    if concrete:
        return sorted(concrete)[0]
    if "universal" in platforms:
        return "universal"
    if "jit" in platforms:
        return "jit"
    if "intel" in platforms:
        return "intel"
    return "none-observed"


def _write(path: str, report: Dict[str, Any]) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
        fh.write("\n")
    print("wrote %s (status=%s, platforms=%s)"
          % (path, report.get("status"), report.get("platforms_observed", [])))


if __name__ == "__main__":
    sys.exit(main())
