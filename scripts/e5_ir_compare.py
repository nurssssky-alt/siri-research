"""Compile one ML Program for several ANE platforms and diff the stages.

This is the direct H13-vs-H13G comparison that the shipped model containers do
not allow: instead of hunting for a container that ships both platforms, ask
Apple's own ahead-of-time compiler to build the same graph twice and compare
what comes out.

The driver is `scripts/probes/e5_aot_driver.cpp`. The stages it writes are
`0_dumped_...` up to `16_dumped_...` plus one `<platform>.bundle/main/main_ane`
or `main_bnns` directory. Stage names and byte lengths are compared per
platform; the platform name itself is normalised out of the paths, because the
output directory is named after the target.

What the result can and cannot show:

* With `--compute-units cpu` every platform lowers to the same BNNS program, so
  the comparison is a control that proves nothing about the ANE. That is what
  happens on a machine without a Neural Engine, including this x86_64 host and
  the hosted ARM64 runners.
* With `--compute-units ane,cpu` on Apple silicon the ANE backend is exercised
  and the `main_ane/model.hwx` bytes are the artefact to compare. The NE
  backend refuses to run on an OS without it (`ANE backend validation on
  incompatible OS`), so this is the experiment an M-series owner has to run.

Usage:
    e5_ir_compare.py --driver /tmp/e5_aot_driver --espresso <dylib> \
        --mil model.mil --platforms H13,H13G --compute-units ane,cpu \
        --output-dir /tmp/e5diff [--json out.json] [--markdown out.md]
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys

STAGE_SUFFIX = ".mil"


def normalise(name, platform):
    """Drop the target name from a path so two runs can be compared."""
    return name.replace(platform + ".bundle", "<platform>.bundle")


def collect(directory, platform):
    """Map normalised relative path to size and hash for one platform run."""
    root = os.path.join(directory, platform + ".bundle")
    files = {}
    for base, _dirs, names in os.walk(root):
        for name in names:
            path = os.path.join(base, name)
            relative = normalise(os.path.relpath(path, directory), platform)
            with open(path, "rb") as handle:
                payload = handle.read()
            files[relative] = {"size": len(payload),
                               "sha256": hashlib.sha256(payload).hexdigest()}
    return files


def run_platform(driver, espresso, mil, platform, compute_units, output_dir, extra):
    target = platform + ".bundle"
    shutil.rmtree(os.path.join(output_dir, target), ignore_errors=True)
    argv = [driver, espresso, "-i", mil, "--e5-platforms", platform,
            "--e5-compute-units", compute_units, "--e5-dump-ir-only",
            "-o", os.path.join(output_dir, platform)] + list(extra)
    result = subprocess.run(argv, capture_output=True, text=True, timeout=1800)
    return {"platform": platform, "argv": argv, "returncode": result.returncode,
            "stderr": "\n".join(line for line in result.stderr.splitlines()
                                if "nvrm" not in line).strip()[-800:]}


def compare(directory, reference, others):
    """Diff every other platform against the reference, stage by stage."""
    base = collect(directory, reference)
    report = {"reference": reference, "runs": [], "files": {}}
    for platform in others:
        other = collect(directory, platform)
        rows = []
        for path in sorted(set(base) | set(other)):
            left = base.get(path)
            right = other.get(path)
            if left is None or right is None:
                state = "only-in-" + (reference if right is None else platform)
            elif left["sha256"] == right["sha256"]:
                state = "identical"
            else:
                state = "different"
            rows.append({"file": path, "state": state,
                         "reference_size": left["size"] if left else None,
                         "size": right["size"] if right else None})
        identical = sum(1 for row in rows if row["state"] == "identical")
        report["files"][platform] = {
            "rows": rows,
            "identical": identical,
            "total": len(rows),
            "all_identical": identical == len(rows),
        }
    return report


def render_markdown(report, meta):
    lines = ["# AOT compilation of one ML Program per ANE platform", ""]
    for key in ("mil", "mil_sha256", "compute_units", "espresso", "driver"):
        if key in meta:
            lines.append("- %s: `%s`" % (key.replace("_", " "), meta[key]))
    lines.append("- reference platform: `%s`" % report["reference"])
    for run in report["runs"]:
        lines.append("- `%s` exit %d" % (run["platform"], run["returncode"]))
    lines += ["", "| platform | identical files | differing files |", "| --- | --- | --- |"]
    for platform, data in report["files"].items():
        lines.append("| `%s` | %d / %d | %d |"
                      % (platform, data["identical"], data["total"],
                         data["total"] - data["identical"]))
    differing = [(platform, row) for platform, data in report["files"].items()
                 for row in data["rows"] if row["state"] != "identical"]
    if differing:
        lines += ["", "| platform | stage | state | bytes |", "| --- | --- | --- | --- |"]
        for platform, row in differing:
            lines.append("| `%s` | `%s` | %s | %s vs %s |"
                         % (platform, row["file"], row["state"],
                            row["reference_size"], row["size"]))
    else:
        lines += ["", "Every stage is byte-identical after the target name is"
                      " normalised out of the paths."]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--driver", required=True)
    parser.add_argument("--espresso", required=True)
    parser.add_argument("--mil", required=True, help="model.mil to compile")
    parser.add_argument("--platforms", default="H13,H13G")
    parser.add_argument("--compute-units", default="cpu")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--extra", action="append", default=[],
                        help="extra argument forwarded to the driver")
    parser.add_argument("--json", metavar="PATH")
    parser.add_argument("--markdown", metavar="PATH")
    args = parser.parse_args(argv)

    platforms = [item.strip() for item in args.platforms.split(",") if item.strip()]
    if len(platforms) < 2:
        parser.error("give at least two platforms")
    os.makedirs(args.output_dir, exist_ok=True)

    with open(args.mil, "rb") as handle:
        mil_sha256 = hashlib.sha256(handle.read()).hexdigest()

    runs = [run_platform(args.driver, args.espresso, args.mil, platform,
                         args.compute_units, args.output_dir, args.extra)
            for platform in platforms]
    report = compare(args.output_dir, platforms[0], platforms[1:])
    report["runs"] = runs
    meta = {"mil": os.path.basename(args.mil), "mil_sha256": mil_sha256,
            "compute_units": args.compute_units, "espresso": args.espresso,
            "driver": args.driver}

    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump({"meta": meta, "report": report}, handle, indent=2)
            handle.write("\n")
    if args.markdown:
        with open(args.markdown, "w", encoding="utf-8") as handle:
            handle.write(render_markdown(report, meta))
    if not args.json and not args.markdown:
        print(render_markdown(report, meta))
    failed = [run for run in runs if run["returncode"] != 0]
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
