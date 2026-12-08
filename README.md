# Can Apple Intelligence models compiled for M1 run on an A14?

A read-only investigation of the on-device model packaging Apple ships, and of
the loader rules that decide whether a compiled model can run on a given
Apple Neural Engine generation.

**Short answer:** the compiled-model *loader* is family-based, and the family
list that an A14 device (iPhone 12 Pro, `iPhone13,3`) searches includes the M1
platform bundle name (`H13G.bundle`). Bundle naming is therefore not the
blocker. Whether the ANE instruction stream is identical between those two
chips is a separate question, and Apple does not document it. The investigated
evidence and the experiments that remain are in
[`docs/RESEARCH.md`](docs/RESEARCH.md).

Everything here is collected without modifying the machine, without
entitlement or eligibility bypasses, and without downloading or publishing a
single model weight.

## What this repository does

| area | script | output |
| --- | --- | --- |
| Host facts | `scripts/collect_system_info.sh` | TSV + JSON, no serials or IDs |
| A NE / Metal presence | `scripts/probes/{ane,metal}_probe.swift` | runtime probe results |
| Model inventory | `scripts/discover_models.sh` | TSV: kind, path, size, arch variants |
| Container metadata | `scripts/inspect_metadata.py` | JSON: layout, arch sub-bundles, plist summaries, 32-byte headers |
| Aggregate analysis | `scripts/analyze_inventory.py` | JSON + Markdown summary |
| Cross-machine diff | `scripts/compare_models.py` | JSON: what differs between two inventories |
| E5 platform experiment | `scripts/coreml_platform_probe.py` | JSON: which `*.bundle` platform the host produces |
| Apple Intelligence catalogue | `scripts/apple_intelligence_probe.py` | JSON: per-asset, per-language availability |
| Publication safety | `scripts/sanitize_results.py` | in-place redaction of hostnames, users, serials, tokens |

## Quick start

```sh
git clone https://github.com/nurssssky-alt/siri-research.git
cd siri-research

bash scripts/collect_system_info.sh results/system-info
bash scripts/discover_models.sh results/inventory/models.tsv
python3 scripts/inspect_metadata.py results/inventory/models.tsv -o results/inventory/metadata.json
python3 scripts/analyze_inventory.py results/inventory/models.tsv \
    --metadata results/inventory/metadata.json \
    -o results/inventory/summary.json --markdown results/inventory/SUMMARY.md
python3 scripts/apple_intelligence_probe.py -o results/apple-intelligence/probe.json
python3 scripts/sanitize_results.py results
```

Run the tests with `python3 -m unittest discover -s tests -v`.

CI runs the same steps on ARM64 macOS runners
(`.github/workflows/model-inventory.yml`) plus the platform experiment
(`.github/workflows/compatibility-research.yml`). Results are uploaded as
build artefacts and never committed.

## Documentation

- [`docs/RESEARCH.md`](docs/RESEARCH.md) - the question, the method, what is proven and what is not
- [`docs/ARCHITECTURE_MATRIX.md`](docs/ARCHITECTURE_MATRIX.md) - the E5 platform taxonomy extracted from the binaries
- [`docs/MODEL_INVENTORY.md`](docs/MODEL_INVENTORY.md) - what actually ships on macOS and in the iOS simulator runtime
- [`docs/EXPERIMENTS.md`](docs/EXPERIMENTS.md) - every experiment, with commands and results
- [`docs/KNOWN_FAILURES.md`](docs/KNOWN_FAILURES.md) - dead ends, with the evidence that closed them
- [`docs/SOURCES.md`](docs/SOURCES.md) - binaries, symbols, offsets and public references
- [`docs/NEXT_STEPS.md`](docs/NEXT_STEPS.md) - what would settle the open question

## Scope and ethics

- Read-only: no system file is modified, no security control is disabled, no
  eligibility, signing or region check is bypassed.
- No weights, `.e5`, `.mlmodelc`, `.bundle` or other model payloads are stored
  in this repository, and `.gitignore` blocks them by pattern.
- No personal data: artefacts are sanitized before upload, and nothing that
  identifies a device or account is committed.
- All Apple binaries remain Apple's property; the repository only records
  strings, symbol names and file layouts needed to describe the packaging.

Licensed under the MIT license, see [`LICENSE`](LICENSE).
