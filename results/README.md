# Collected artefacts

This directory is where the scripts write their output. Everything except this
file, `specialization/`, `platforms/`, `ir-compare/` and `xplat/` is
git-ignored: the artefacts describe a specific
machine, and some of them can contain hostnames or user paths. CI uploads them
as a build artefact instead, after `scripts/sanitize_results.py` has run.

Four directories are committed on purpose: `specialization/`, `platforms/`,
`ir-compare/` and `xplat/`. Together they hold container names, platform names,
sizes, short hashes, 16-byte graph headers, compiler stage names, per-operation
compute-device assignments and timings — no weights, no user path, no device or
account identifier.

`firmware/` is deliberately **not** committed: it would only contain hashes and
byte counts of Apple-signed firmware, which is redundant with the table in
[`docs/ANE_FIRMWARE.md`](../docs/ANE_FIRMWARE.md), and the manifest names local
files.

`specialization/` holds only container names, platform names, sizes, short
hashes, 16-byte graph headers and the compiler command line Apple recorded
inside the artifact. It is the evidence behind
[`docs/SPECIALIZATION.md`](../docs/SPECIALIZATION.md), so it belongs in the
repository rather than in a build artefact.

```sh
python3 scripts/inspect_specialization.py <container.mlmodelc> [...] \
    -o results/specialization/specialization.json \
    --markdown results/specialization/specialization.md \
    --diff --diff-markdown results/specialization/graph-diff.md
```

Typical layout of a run:

```
results/
├── system-info/
│   ├── system-info.tsv        # key/value facts from collect_system_info.sh
│   ├── system-info.json       # the same facts as JSON
│   ├── ane-probe.txt          # ANE availability (direct API + sysctl view)
│   ├── metal-probe.txt        # Metal device list
│   └── toolchain.txt          # swift / xcodebuild / SDK versions
├── inventory/
│   ├── models.tsv             # kind, path, size, file count, arch variants
│   ├── metadata.json          # per-container layout and plist summaries
│   ├── summary.json           # aggregate counts, family breakdown
│   └── SUMMARY.md             # human-readable summary
├── platform-probe/
│   └── platform-probe.json    # E5 platform experiment (see docs/EXPERIMENTS.md)
├── apple-intelligence/
│   ├── probe.json             # catalogue + asset directory inventory
│   ├── modelcatalogdump.txt   # raw modelcatalogdump output
│   └── modelmanagerdump.txt   # raw modelmanagerdump output
└── comparison.md              # produced by compare_available.py in CI
```

To reproduce locally:

```sh
bash scripts/collect_system_info.sh results/system-info
bash scripts/discover_models.sh results/inventory/models.tsv
python3 scripts/inspect_metadata.py results/inventory/models.tsv \
    -o results/inventory/metadata.json
python3 scripts/analyze_inventory.py results/inventory/models.tsv \
    --metadata results/inventory/metadata.json \
    -o results/inventory/summary.json --markdown results/inventory/SUMMARY.md
python3 scripts/apple_intelligence_probe.py -o results/apple-intelligence/probe.json
python3 scripts/sanitize_results.py results
```
