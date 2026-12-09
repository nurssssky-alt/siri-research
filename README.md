# Can Apple Intelligence models compiled for M1 run on an A14?

A read-only investigation of the on-device model packaging Apple ships, and of
the loader rules that decide whether a compiled model can run on a given
Apple Neural Engine generation.

**Short answer: the graph is not the blocker, selection is.** Apple compiles one
ANE graph per *family*, not per chip. Every shipping container was measured to
carry `model.specialization.bundle/<PLATFORM>.bundle` for each requested
platform, and the compiler records the request itself
(`--e5-platforms H13,H14,H15,H16,H17,H18P,jit`). The phone and the Mac variant
of one family share the same ANE generation number in the graph header (`H13`
and `H13G` both read `4`), and where both are present in one container their
graph bodies differ by 0.01 %–0.06 % — metadata only — while neighbouring
families differ by 2 %–51 %. Each `.e5` descriptor also names its SoC outright:
`H13` → `t8101` (A14), `H13G` → `t8103` (M1). The A14 loader asks for the whole
family list (`H13, H13P, H13G, H13S, H13C, H13D, universal, jit`), so an
M1-compiled artifact is findable on an A14. What stops the reported Siri setup
is asset and catalogue selection (`Found bundles : { H17.bundle }`, missing
`com.apple.fm.*` assets), not an instruction-set mismatch.

The limit of the claim: the H13/H13G pair itself was never seen inside one
container, and no Apple Intelligence asset carrying a specialisation bundle was
ever observed, because neither test host could download one. See
[`docs/SPECIALIZATION.md`](docs/SPECIALIZATION.md) for the measurements and
[`docs/RESEARCH.md`](docs/RESEARCH.md) for the uncertainty that remains.

Two later lines of evidence narrow that gap without needing a container:

- Apple's own compiler answers `--query-e5-platforms`: `H13 = t8101 = sicily`
  and `H13G = t8103 = tonga` are two platforms of the family `H13`, which is how
  the shipped `.e5` descriptors are built too ([`docs/PLATFORMS.md`](docs/PLATFORMS.md)).
- The ANE coprocessor firmware that ships in every restore image differs between
  the A14 and the M1 by **38 bytes out of 5,079,065**, and all 38 are link
  metadata, not code ([`docs/ANE_FIRMWARE.md`](docs/ANE_FIRMWARE.md)).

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
| Per-chip bundles | `scripts/inspect_specialization.py` | JSON + Markdown: platform list, compiler record, graph header, payload diff |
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
- [`docs/SPECIALIZATION.md`](docs/SPECIALIZATION.md) - per-chip bundles, the compiler's own target list, and how much two chips really differ
- [`docs/PLATFORMS.md`](docs/PLATFORMS.md) - the ANE platform table from Apple's compiler, and the compile-for-both-chips experiment
- [`docs/ANE_FIRMWARE.md`](docs/ANE_FIRMWARE.md) - the ANE coprocessor firmware of A14 and M1 compared byte for byte
- [`docs/CROSS_DEVICE.md`](docs/CROSS_DEVICE.md) - the ten-minute cross-device test, and the read-only collection kit
- [`docs/INTEGRATION.md`](docs/INTEGRATION.md) - the seven gates an asset must pass after the graph question is settled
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
