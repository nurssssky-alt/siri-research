# Experiments

Each experiment is written so that it can be repeated by anyone on their own
machine. Commands are read-only unless stated otherwise.

Results recorded here come from two kinds of machine:

- **H-host** - Intel Hackintosh, macOS 26.7.1 (25G241), `MacPro7,1`,
  i5-12400F, no ANE, `NVIDIA RTX 3060` through NVMTL.
- **R-runner** - GitHub Actions ARM64 macOS runner, see the run links below.

## E1 - Does the E5 platform list exist, and what is in it?

**Status:** done.

```sh
strings -a dyld_shared_cache_x86_64h* | grep -E '^H1[0-9][A-Z]?$'
```

Result: the full platform set (`H10`..`H18` with `P/G/S/C/D/M` variants),
plus `universal`, `jit`, `intel`, `M9`, `M10`, `M11`. See
`ARCHITECTURE_MATRIX.md` for the tables. Symbol used to confirm the
association: `_ZNK21E5PlatformManagerImpl33GetPlatformBundleNamesForPlatformEN4E5RT8PlatformE`.

## E2 - Which bundle names does an A14 device look for?

**Status:** done (device log supplied as input, not produced here).

The loader searched for `H13, H13P, H13G, H13S, H13C, H13D, universal, jit`
and found only `H17.bundle`. Conclusion: the search set is the whole H13
family, so `H13G` (desktop chip) is name-compatible with an A14 device.

## E3 - Does macOS ship per-chip containers for real models?

**Status:** done.

```sh
find /System/Library -name "*.mlmodelc" -maxdepth 8 | head
```

`CoreSceneUnderstanding.framework` candidates carry `H13`..`H18`, `jit`;
`TextRecognition.framework` carries `model.H13/H14/H15.espresso.hwx`.
Conclusion: per-chip packaging is normal for shipping models.

## E4 - Is any Apple Intelligence payload present on a non-eligible Mac?

**Status:** done.

```sh
modelcatalogdump | head -50
bash scripts/discover_models.sh /tmp/inv.tsv /System/Library /Library
python3 scripts/apple_intelligence_probe.py -o /tmp/probe.json
```

Result: 535 catalogue assets, 0 available, no payload files. Conclusion: the
catalogue is device-independent, the payload is not.

## E5 - Which platform bundle does a given host produce?

**Status:** implemented, works on H-host; ARM64 runner results below.

This is the decisive experiment for the taxonomy. A tiny ML Program is
compiled and loaded; Core ML specialises it for the local hardware and writes
`model.specialization.bundle/<PLATFORM>.bundle` when an ANE is present.

```sh
python3 -m venv /tmp/cml && /tmp/cml/bin/pip install coremltools
/tmp/cml/bin/python scripts/coreml_platform_probe.py -o out.json --keep
```

Result on H-host (no ANE): four load policies, all `model.loaded true`, all
ops dispatched to `op.cpu.*`, **no** specialization bundle created. That is
the correct negative control: without an ANE there is no platform to
specialise for, so the probe reports `platforms_observed: []`.

Result on R-runner: see `docs/EXPERIMENTS-RUNNER.md` (generated from the
workflow artefacts) - the runner result is the interesting one, because the
runner is Apple silicon.

## E6 - Cross-machine diff of model containers

**Status:** implemented.

```sh
python3 scripts/compare_models.py baseline.json candidate.json -o cmp.json
python3 scripts/compare_available.py artifacts/
```

The normalised key ignores machine-specific prefixes and asset hashes, so the
same container maps to the same key on two machines and the diff reports only
real differences in chip variants. The `a14_readiness` block lists, for every
container, which of the eight names an A14 device requires are missing.

## E7 - Can a public tool target a platform explicitly?

**Status:** done, negative.

```sh
coremlcompiler compile model.mlpackage out/          # no platform targeting
coremlcompiler --help                                # compile|encrypt|generate|metadata|variant|version
```

`coremlcompiler` has no `--e5-platforms`-style option. The Espresso compiler
that does has no public binary: `--e5-platforms` occurs only inside
`Espresso`/`E5RT` and no `/usr/bin` or `/usr/libexec` tool carries it.
Conclusion: explicit cross-chip compilation is not reproducible with public
tooling. See `KNOWN_FAILURES.md`.

## E8 - Does the Apple Intelligence catalogue depend on the language?

**Status:** done.

`modelcatalogdump` reports a matrix of 535 assets against 25 languages, and
the planner assets are keyed by `{ae.language}` and `{nlrouter.language}`
specifiers (`com.apple.if.planner.plist`). Conclusion: availability is gated
twice - by device class and by enabled language. A device in an unsupported
region sees a catalogue full of assets it may not fetch, which is exactly what
the 0-available result on H-host shows.

## E9 - What did Apple tell the compiler to target?

**Status:** done, positive.

The `.e5` descriptor of every platform bundle keeps the compiler invocation
that produced it, so the platform list is read rather than inferred.

```sh
python3 scripts/inspect_specialization.py \
    "<simruntime>/…/text_md7_6bit_ctx_512_77.mlmodelc" \
    -o results/specialization/specialization.json \
    --markdown results/specialization/specialization.md \
    --diff --diff-markdown results/specialization/graph-diff.md
```

Result: `--e5-platforms H13,H14,H15,H16,H17,H18P,jit` with
`--e5-compute-units cpu,ane`, `on-device-compilation = false`,
`espressoc-version 3525.1.1`. The eight platform directories that ship are
exactly the requested list. The image-captioning containers request
`H13G,H14G,H15G,H16G,H16P,H17P,H17G,H18P,jit`, which also shows the naming
rule: a phone chip (`H16P`) is stored as `H16`, a non-phone chip keeps its
letter (`H13G`).

Four containers on this machine carry a specialisation bundle; all four are in
the iOS 26.5 simulator runtime (`CoreSceneUnderstanding.framework`). The macOS
host itself ships none.

## E10 - How much does the compiled graph differ between two chips?

**Status:** done, positive. This is the quantitative answer to the question.

Same payload, two platform bundles, byte comparison:

| pair | relation | differing bytes |
| --- | --- | ---: |
| `H16` vs `H16G` | same family, phone vs Mac | 0.0115 % |
| `H17` vs `H17G` | same family, phone vs Mac | 0.0115 % |
| `H13G` vs `H14G` | neighbouring families | 40.96 % |
| `H17` vs `H18` | neighbouring families | 51.00 % |

Same-family differences are confined to four 64 KiB blocks at the start of the
file, the first one inside the `"main_ane"` segment descriptor. Neighbouring
families are a genuine recompile. The graph header carries the family: the
dword at offset 8 of `model.hwx` reads 4 for `H13`/`H13G`, 5 for `H14`/`H14G`,
6 for `H15`, 7 for `H16`, 9 for `H17`, 10 for `H18` — identical for the phone
and the Mac variant of one family.

Limits: the H13/H13G pair never co-occurs in one container here, so their
0.0115 % relationship is inferred from H16/H16G and H17/H17G, not measured
directly. Details in `docs/SPECIALIZATION.md`.
