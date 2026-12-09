"""Read the ANE platform table that Apple's own Espresso compiler reports.

`AOTCompilerDriver --query-e5-platforms` prints one flat list of cells::

    H13 | t8101 | sicily | H13P | H13C | t6001 | jadec | H13G | t8103 | tonga ...

A platform cell names the ANE generation (``H13``), a ``t``-cell is the SoC id
that Apple's device tree uses (``t8101`` = A14, ``t8103`` = M1), and a
lower-case cell is the ANE codename (``sicily``, ``tonga``). A platform without
a SoC cell (``H13P``) shares the SoC of its family.

`--query-e5-platform-families` prints the families only, and a family is
literally the platform name without its variant suffix: ``H13G`` belongs to
family ``H13``, there is no family ``G``. That is the machine-readable form of
the claim this research rests on: A14 and M1 are two platforms of one family.

The tool needs the driver from `scripts/probes/e5_aot_driver.cpp` and an
Espresso dylib. On macOS 26 the dylib is
``/System/Library/PrivateFrameworks/Espresso.framework/Versions/A/Espresso``;
inside an iOS simulator runtime it is ``.../Espresso.framework/Espresso`` and
the driver must be spawned with ``xcrun simctl spawn``.

Usage:
    e5_platforms.py --driver /tmp/e5_aot_driver --espresso <dylib> \
        [--json out.json] [--markdown out.md]
    e5_platforms.py --from-file platforms.txt
"""

import argparse
import json
import re
import subprocess
import sys

PLATFORM_RE = re.compile(r"^(?:H|M)\d+[A-Z]*(?:\.[A-Za-z0-9]+)?$")
SOC_RE = re.compile(r"^t[0-9]+(?:\.[A-Za-z0-9]+)?$")
CODENAME_RE = re.compile(r"^[a-z][a-z0-9-]*$")

# Rows this research depends on, in the order they should be read.
FOCUS = ("H13", "H13G", "H14", "H14G")


def cells(text):
    """Split a query dump into cells, dropping log noise and empty fields."""
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or "nvrm" in line:
            continue
        for cell in line.split("|"):
            cell = cell.strip()
            if cell:
                out.append(cell)
    return out


def parse_platforms(text):
    """Turn the cell stream into records of platform, SoC and codename."""
    records = []
    for cell in cells(text):
        if PLATFORM_RE.match(cell):
            records.append({"platform": cell, "soc": None, "codename": None})
            continue
        if not records:
            continue
        current = records[-1]
        if SOC_RE.match(cell) and current["soc"] is None and current["codename"] is None:
            current["soc"] = cell
        elif CODENAME_RE.match(cell) and current["codename"] is None:
            current["codename"] = cell
    return records


def family_of(platform):
    """Map a platform to its family: the name without the variant suffix."""
    head, _, tail = platform.partition(".")
    match = re.match(r"^([HM]\d+)", head)
    return match.group(1) if match else platform


def parse_families(text):
    """Read the family list; it is the platform dump with no SoC cells."""
    return sorted({family_of(r["platform"]) for r in parse_platforms(text)},
                  key=lambda name: (name[0], int(re.sub(r"\D", "", name))))


def inherit_soc(records):
    """Give a variant without its own SoC cell the SoC of its family."""
    by_family = {}
    for record in records:
        if record["soc"]:
            by_family.setdefault(family_of(record["platform"]), record["soc"])
    for record in records:
        if record["soc"] is None:
            record["soc_inherited"] = True
            record["soc"] = by_family.get(family_of(record["platform"]))
        else:
            record["soc_inherited"] = False
    return records


def run(driver, espresso, flag):
    argv = [driver, espresso, flag]
    result = subprocess.run(argv, capture_output=True, text=True, timeout=300)
    if result.returncode != 0:
        raise SystemExit("%s exited with %d: %s"
                         % (" ".join(argv), result.returncode, result.stderr.strip()))
    return result.stdout


def collect(driver, espresso):
    platforms = inherit_soc(parse_platforms(run(driver, espresso, "--query-e5-platforms")))
    families = parse_families(run(driver, espresso, "--query-e5-platform-families"))
    return {
        "source": {"driver": driver, "espresso": espresso},
        "platforms": platforms,
        "families": families,
        "family_of": {r["platform"]: family_of(r["platform"]) for r in platforms},
    }


def render_markdown(data):
    lines = [
        "# ANE platforms reported by Apple's Espresso compiler",
        "",
        "Read with `--query-e5-platforms` and `--query-e5-platform-families`.",
        "`t` ids are SoC ids from Apple's device tree; the last column is the",
        "platform family, which is what a compiled ANE program targets.",
        "",
        "| platform | SoC | codename | family |",
        "| --- | --- | --- | --- |",
    ]
    for record in data["platforms"]:
        soc = record["soc"] or "—"
        if record.get("soc_inherited"):
            soc += " (inherited)"
        mark = " **←**" if record["platform"] in FOCUS else ""
        lines.append("| `%s`%s | %s | %s | %s |"
                     % (record["platform"], mark, soc, record["codename"] or "—",
                        family_of(record["platform"])))
    lines += ["", "Families: " + ", ".join("`%s`" % f for f in data["families"]), ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--driver", help="built e5_aot_driver binary")
    parser.add_argument("--espresso", help="Espresso dylib to load")
    parser.add_argument("--from-file", help="re-parse a saved platform dump")
    parser.add_argument("--json", metavar="PATH")
    parser.add_argument("--markdown", metavar="PATH")
    args = parser.parse_args(argv)

    if args.from_file:
        text = open(args.from_file, encoding="utf-8").read()
        data = {
            "source": {"file": args.from_file},
            "platforms": inherit_soc(parse_platforms(text)),
            "families": parse_families(text),
        }
        data["family_of"] = {r["platform"]: family_of(r["platform"])
                             for r in data["platforms"]}
    elif args.driver and args.espresso:
        data = collect(args.driver, args.espresso)
    else:
        parser.error("give either --from-file or --driver with --espresso")

    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
    if args.markdown:
        with open(args.markdown, "w", encoding="utf-8") as handle:
            handle.write(render_markdown(data))
    if not args.json and not args.markdown:
        print(render_markdown(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
