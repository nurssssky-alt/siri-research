# What would still block an M1 model from running on an A14

The rest of the documentation argues about the graph: whether the same ANE
program can be built for both chips, and whether the same firmware runs it. Even
if both answers are "yes", an Apple Intelligence asset still has to get *loaded*
on the A14, and that path is a sequence of separate gates. This page lists them
with the evidence for each, so a future reader can see which gate the next
failure belongs to instead of re-deriving the whole chain.

Four states are distinguished throughout, because they are routinely confused:

| state | meaning | how it is observed |
| --- | --- | --- |
| catalogue | the asset is listed for this device | `modelcatalogdump`, MobileAsset query |
| downloaded | the bytes are on disk | asset directory exists, content hash matches |
| loaded | the process opened the graph | `MLModel(contentsOf:)` succeeded |
| executed | an inference produced output | the probe returned values |

Every observation in the field notes so far sits at the first two states.

## Gate 1: asset selection

The asset is chosen per device by `MobileAsset`/`ModelCatalog`, using a
compatibility dictionary. A device that is not in the list never receives the
bytes, no matter what the graph could do.

Evidence: the phone's `NLRouter` asks for
`H13, H13P, H13G, H13S, H13C, H13D, universal, jit` and has only
`H17.bundle` on disk, while the catalogue reports
`com.apple.fm.language.instruct_3b.base` as `not_fetchable` on 25 of 25 asset
entries (see [`EXPERIMENTS-RUNNER.md`](EXPERIMENTS-RUNNER.md)). The mismatch
between what the loader wants and what the device is offered is the single
strongest piece of evidence in the research: the loader names the whole family,
including `H13`, which it would not do if the family were not its target.

Open question: whether `H13` is excluded by chip, by OS build, by region or by
the eligibility flag `_siriLinwoodSupported: 0`. The diagnostics cannot separate
these; only a device that *is* eligible and still lacks the asset would.

## Gate 2: platform gate inside the compiler

`coremlcompiler` can target an OS version, not a chip; the chip is chosen when
the model loads, by the specialization step that writes
`model.specialization.bundle/<PLATFORM>.bundle`. If the loader asks for `H13` on
hardware that reports `H13G`, the specialization step must produce an `H13`
bundle.

Evidence that this step exists at all: on an M4 Mac the shipped `VAD.mlmodelc`
contains `model.specialization.bundle/H16G.bundle/{H16G.e5, main/main_ane/model.hwx}`
and the `.mlmodelc` itself does not contain the ANE program. On the hosted
runners, which are VMs without an ANE, no `model.specialization.bundle` is ever
produced — the step is hardware-conditional.

Open question: whether the specialization step accepts a platform that is not
the host's own. `scripts/e5_ir_compare.py --compute-units ane,cpu` answers that
on real hardware.

## Gate 3: OS and framework version

The compiler that produced a bundle is recorded in the bundle
(`espressoc_host … --e5-platforms …`, `ane_host_compiler_version 9.509.0`), and
the runtime side has its own version. A bundle compiled by a newer compiler may
be rejected by an older runtime, and vice versa. The Android-style "it is just
bytes" assumption does not hold here.

Evidence: the recorded command line names the target platforms explicitly, and
the descriptor carries the SoC id in one byte at offset `0x1718`; a runtime that
compares that byte against the host SoC will reject a cross-SoC bundle no matter
how similar the code is.

Open question: whether the runtime compares the SoC id, the platform family, or
nothing at all. `ANECompiler`'s validator table lists families, which suggests
family granularity, but the table is a static string artefact, not a code path.

## Gate 4: integrity and signature

Assets are content-addressed (40-hex SHA-1-style names in
`/System/Library/AssetsV2/…`) and MobileAsset verifies them. A hand-placed
file will not be picked up unless the catalogue record and the on-disk hash
agree, and the record comes from Apple's server for a specific device/OS pair.

Evidence: `MADownloadConflict(86)`, HTTP 409 and "AssetVersion downgrade
detected" in the field notes — the client refuses out-of-band versions even when
the bytes are supplied.

Open question: whether an asset copied from one device to another with the same
OS build is accepted. This is testable read-only on two devices you own.

## Gate 5: extra resources the graph needs alongside it

An Apple Intelligence model is not one file. The planner assets come with
tokenizers, prompt templates, adapters (`base_adapter`, `lora.part.bin`) and
configuration plists that name each other. A graph that loads without its
adapter and tokenizer does not produce the same output, and the loader may
refuse a partial set outright.

Evidence: the catalogue lists `base_adapter` separately (17 asset entries, none
fetchable), and the mobile asset directories on an M1 carry
`lora.part.bin` alongside `metadata.json`.

## Gate 6: the eligibility check upstream of all of it

Before any model is considered, the OS decides whether Apple Intelligence is
available at all. On the phone the diagnostics show `_siriLinwoodSupported: 0`,
`INTELLIGENCEFLOW=1`, `NLROUTER=1`, `TOOLBOX=0`, and the orchestration falls
back to SAE. That is a decision taken above the asset layer, and it is not
bypassed by having the right graph.

This is also the gate the research deliberately does not touch: eligibility
depends on device model, region, account and language, and none of the
experiments here attempt to change it.

## Gate 7: the compute path downstream of the graph

Even a loaded graph can fail in the runtime. The field notes contain a
`TGOnDeviceInferenceProviderService` abort inside MPSGraph/Metal, and
`MADService.EmbeddingError Code=2` /
`EmbeddingsDatabaseIndexingError Code=1` from the embedding side. Those are
runtime failures, not compilation failures, and they would survive a perfect
cross-chip graph.

## Ordering

The gates are not independent, but they are sequential, and the cheapest one to
test is first:

1. does the graph compile for both platforms? — `PLATFORMS.md`, needs an M-series Mac, 10 minutes, no Apple assets;
2. does the same graph reach the ANE on both? — `CROSS_DEVICE.md`, needs both devices, 10 minutes each, public API only;
3. does a real asset get past selection on the target? — needs an eligible device, not reproducible in this repository;
4. does it load and execute? — only after 3.

A negative answer at step 1 or 2 makes steps 3 and 4 irrelevant; that is why
they are the ones worth running first.
