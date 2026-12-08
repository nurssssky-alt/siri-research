# Experiments on GitHub-hosted ARM64 runners

What the two workflows actually produced on `macos-26` and `macos-15`, and what
the runners can and cannot settle.

Runs referenced here:

| run | workflow | outcome |
| --- | --- | --- |
| [48098753330](https://github.com/nurssssky-alt/siri-research/actions/runs/48098753330) | Architecture compatibility research | success; probe build failed on both images |
| [48098753154](https://github.com/nurssssky-alt/siri-research/actions/runs/48098753154) | Model inventory | `macos-26` ok, `macos-15` cancelled by the next run |
| [48103039684](https://github.com/nurssssky-alt/siri-research/actions/runs/48103039684) | Architecture compatibility research | probe built and ran; no platform bundle |
| [48103039512](https://github.com/nurssssky-alt/siri-research/actions/runs/48103039512) | Model inventory | both images finished |
| [48111851200](https://github.com/nurssssky-alt/siri-research/actions/runs/48111851200) | Architecture compatibility research | first run that looked for specialisation bundles on the image |
| [48114812108](https://github.com/nurssssky-alt/siri-research/actions/runs/48114812108) | Model inventory | **final numbers used below**; both images |
| [48114775779](https://github.com/nurssssky-alt/siri-research/actions/runs/48114775779) | Architecture compatibility research | **final probe numbers**; `macos-26` |

Runner capacity is the operational problem, not the code: a macOS job waits
10-25 minutes for a slot, and a matrix job that waits too long is dropped. Both
workflows therefore now carry a per-image concurrency group with
`cancel-in-progress: false`, and a dispatch that only needs one image is run on
its own.

## R1 - The runners are virtual machines without a Neural Engine

```
hw.model:            VirtualMac2,1
hw.ncpu:             3
hw.memsize:          7516192768      (7.5 GB)
kern.hv_vmm_present: 1
machdep.cpu.brand:   Apple M1 (Virtual)
uname:               Darwin … RELEASE_ARM64_VMAPPLE arm64
```

| image | OS | build |
| --- | --- | --- |
| `macos-26` | macOS 26.7.2 | 25G332 |
| `macos-15` | macOS 15.8.2 | 24H232 |

ANE probe, identical on both images:

```
public_api_available   true
compute_device_count   2
neural_engine.count    0
neural_engine.available false
gpu.description        <MLGPUComputeDevice: …> Apple Paravirtual device
```

Metal reports `family.common3 = true`, `family.metal3 = false`, so the virtual
GPU is a paravirtualised device that does not advertise the Apple GPU families
either. **Conclusion: a hosted ARM64 macOS runner has no ANE and no real Apple
GPU.** The decisive "does the ANE specialise this graph and under which
platform name" experiment cannot run there.

## R2 - The E5 platform probe

First run: `status: no-model`, `build: failed BlobWriter not loaded`. The
installed `coremltools` wheel had no working native library:

```
ImportError: cannot import name 'BlobWriter' from 'coremltools.libmilstoragepython'
```

Second run, after the workflow started selecting an interpreter with a working
wheel (`python3.13`): `build: ok`, compile exit code 0, and all four compute
policies loaded the model:

| policy | model.loaded | platform bundles | dispatch |
| --- | --- | --- | --- |
| `ane` | true | none | `op.cpu.ios16.cast`, `op.cpu.ios16.relu`, `op.cpu.ios16.softmax` |
| `all` | true | none | same |
| `gpu` | true | none | same |
| `cpu` | true | none | same |

So on Apple silicon *without* an ANE the model still compiles and loads, every
operation is planned for the CPU, and **no `model.specialization.bundle` is
written**. This is a useful negative result: the specialisation directory is
gated on a real ANE reporting a platform, not on the CPU being Apple silicon.

Caveat: the probe's own report of "which platform" is therefore only
demonstrated to be empty. The positive case (ANE present → `<PLATFORM>.bundle`
appears) is still unobserved, and it is what the H-host and the runners both
lack. What *is* observed from shipping artifacts is that those directories
exist with per-chip names, see `docs/SPECIALIZATION.md`.

## R3 - Model inventory: 407 vs 512 containers

| image | mlmodelc | hwx files | e5 | mlpackage | other | rows |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `macos-15` (15.8.2) | 228 | 63 | 7 | 3 | 106 | 407 |
| `macos-26` (26.7.2) | 318 | 77 | 7 | 3 | 107 | 512 |

Chip variants found in those containers (counted per container, so one
container that carries seven weight files counts once):

| image | `H13` | `H14` | `H15` | `H16` | `H17` | `H18` | `universal` | containers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `macos-15` | 15 | 15 | 15 | 8 | 1 | — | 12 | 66 |
| `macos-26` | 16 | 16 | 16 | 9 | 9 | 1 | 12 | 79 |

Reading: a macOS install ships precompiled weight files **for the phone
families too** — `AppleDepth`-style containers carry
`CVM-H13/model.H13.espresso.hwx` next to `CVM-H17/…`, and split-weight models
carry one file per family (`net.H13.espresso.hwx` … `net.H18.espresso.hwx`).
So "a Mac only ever gets `H13G`" is false as a general statement. `H13G` and the
`H=H13G` constant belong to the runtime-selected path (`Espresso` decides the
platform at load time, `ane_arch_override` overrides it), while a large part of
the shipped material is named by phone family and selected at runtime.

The newer image has 114 more containers and additionally carries `H18` (A19).

Neither image contains an Apple Intelligence weight: the 15
`apple_intelligence_payload_hits` are all `UsageAliases` plists
(`com.apple.fm.language.instruct_3b.{ui_previews,…}`), i.e. catalogue metadata,
not a model. And neither image ships a single `model.specialization.bundle`:

```
$ find /System/Library /Library -name model.specialization.bundle
no model.specialization.bundle on this image
```

That last line matters: the four containers with per-chip bundles described in
`docs/SPECIALIZATION.md` come from an iOS simulator runtime, which a runner
does not have. A plain macOS install does not carry them.

## R4 - Catalogue availability on the runners

`modelcatalogdump` on `macos-26`:

* 533 assets, 141 use cases;
* 55 use cases "ready", **0 assets ready**;
* `com.apple.fm.language.instruct_3b.base` is unavailable in all 25 languages;
* `com.apple.gm.server.nlrouter.base` is present but not ready;
* ready use cases are catalogue-side only
  (`Automated.Autograding.Genmoji`, `Automated.Reminders.AutoCategorization`,
  `Automated.Tagging.Generic`, `GenerativeAssistant.composition`,
  `GenerativeAssistant.knowledge`).

On `macos-15` the same tool prints a different table layout and the parser
reports 0 assets, which is a format difference, not an absence of assets.
`docs/KNOWN_FAILURES.md` records it.

`eligibility.json` exposes the domain names but no answer for this hardware:
`OS_ELIGIBILITY_DOMAIN_HELIUM` (with `OS_ELIGIBILITY_INPUT_DEVICE_CLASS: 2`)
plus LITHIUM, ANTIMONY, THULIUM, ERBIUM, FERMIUM and others. The virtual Mac is
not a device Apple Intelligence would serve, which is the expected result and
the reason no `com.apple.fm.*` weight can be fetched on a runner.

## R5 - What the runners therefore cannot answer

* Which platform bundle an ANE produces for a given model (no ANE).
* Whether Apple Intelligence assets ship a `model.specialization.bundle` and
  whether it contains `jit` (no assets, no eligibility, no download).

What they did answer: the packaging question is decidable from files that are
already installed, the per-chip layout and Apple's target lists are readable
(`docs/SPECIALIZATION.md`), and a hosted runner is not the machine to run the
last step on. That step needs an M1 Mac with Apple Intelligence assets present
and, ideally, an A14 device — see `docs/NEXT_STEPS.md`.
