# What would settle the open question

The open question is narrow: is an `H13G` (M1) Neural Engine graph executable
on an `H13` (A14) Neural Engine? Everything else is already answered by the
artefacts in this repository.

## The decisive experiment

No Apple weights are needed. A Core ML program written from scratch exercises
the same packaging and the same loader.

**Requirements:** one M1-class Mac and one A14-class device (`iPhone12,x` or
`iPhone13,x`), both owned by the researcher, plus a free Apple developer
signing identity for the device build. Nothing is jailbroken; nothing is
bypassed.

1. On the Mac, build a small ML Program (matrix multiply plus a few elementwise
   ops, half precision) and compile it with `coremlcompiler`.
2. Load it once on the Mac with `MLModelConfiguration.computeUnits = .cpuAndNeuralEngine`.
   Core ML writes `model.specialization.bundle/H13G.bundle` (expected; E5
   confirms the name).
3. Copy *only* that `H13G.bundle` into the container of the same model on the
   device, or build a container by hand that contains `H13G.bundle` alone.
4. Load it on the device with the same configuration and run one inference.
5. Record: whether the loader finds the bundle (it should, `H13G` is in the
   family list), whether `MLComputePlan` reports the op on `.neuralEngine`, and
   whether the outputs match the Mac bit-for-bit or approximately.

**Outcomes and what they mean:**

| outcome | interpretation |
| --- | --- |
| loads and runs with matching output | the ANE instruction sets are compatible for this graph; the only real blocker for Apple Intelligence models is asset selection |
| loads, runs, wrong output | instruction set compatible enough to execute but semantics differ (quantisation, rounding); still not "impossible" |
| loads, fails at inference | name-compatible, instruction-incompatible: the `H13GE` architecture case exists for a reason |
| loader rejects `H13G` on device | contradicts the device log; would mean the family list is advisory only |

## Instrumentation that makes it cheap to repeat

`scripts/coreml_platform_probe.py` already performs steps 1-2 on any host and
reports which platform bundle appears, so the Mac half is one command. Extend
it with a `--copy-to <container>` mode to do step 3 automatically, and with an
output-comparison mode to classify the result as in the table above.

## Secondary questions worth one run each

1. **Does `jit.bundle` load on both chips?** If a JIT bundle runs on A14 and
   M1 from the same container, on-device compilation is the portable path and
   chip-specific bundles are an optimisation, not a requirement.
2. **What does `universal.bundle` contain?** Disassembling a `universal`
   payload from a shipping container (metadata only, no weights published)
   would show whether it is a classic Espresso network or a plain CPU graph.
3. **Does the A14 ANE accept the full H17 graph?** The observed failure was a
   missing bundle, not an execution error, so this was never tested. A model
   compiled for H17 and forced onto an H13 device would answer whether the
   `H17` payload was rejected only because of its name.

## The cheapest decisive experiment: list the asset, do not run it

Before the wire-level experiment above, one read-only observation on an M1 Mac
that already has Apple Intelligence active answers the question that matters
for *this* research:

```sh
# names only, no content, no weights
find /System/Library/AssetsV2 ~/Library/AssetsV2 \
     -path "*com.apple.fm.language.instruct*" -name "*.bundle" -maxdepth 12
find /System/Library/AssetsV2 -name "model.specialization.bundle" \
     -exec ls {} \; | sort -u
```

If a container is found, one command names its chip without decoding a weight:

```sh
python3 scripts/inspect_specialization.py "<that .mlmodelc or .bundle>" -o out.json
# or, without the script, read the last 8 bytes of each descriptor:
for f in <PLATFORM>.bundle/*.e5; do
  printf '%s ' "$f"; xxd -p -s $(( $(stat -f %z "$f") - 8 )) -l 4 "$f"
done
```

`03810000` = t8103 = **M1**, `01810000` = t8101 = **A14**, `01820000` = t8102 =
M1 (binned). Anything in the `0x81xx` range is the family this repository cares
about.

Three outcomes, each decisive on its own:

| what is found | what it means for an A14 target |
| --- | --- |
| `model.specialization.bundle/jit.bundle` | portable: the device compiles the MIL itself, chip generation is irrelevant |
| only `H13G.bundle` | same family as A14, graph differs by ~0.01 %, plausibly executable |
| only `H14.bundle`/`H15.bundle` (i.e. not H13) | the M1 build would not apply to an A14 at all |

Nothing here needs a developer account, a jailbreak, or a modified system file,
and the output contains no weight, no user path and no identifier.

## The two experiments that remain, in order

1. **Compile one ML Program for `H13,H13G` on a Mac with a Neural Engine.**
   `scripts/e5_ir_compare.py --compute-units ane,cpu`, ten minutes, no Apple
   asset. Success means `main_ane/model.hwx` exists for both targets and differs
   only in metadata; failure means Apple's own compiler refuses the cross-SoC
   build, which would be the first direct evidence against the assumption. See
   [`PLATFORMS.md`](PLATFORMS.md).
2. **Run the same graph on both devices and compare placement and arithmetic.**
   `scripts/run_xplat_probe.sh` on an M1 iPad or Mac and on the A14 phone; the
   probe reports which operations go to `neuralEngine` and whether the numbers
   match. See [`CROSS_DEVICE.md`](CROSS_DEVICE.md).

Both are read-only, both use public API only, and both produce JSON that contains
no weights and no device identifiers. Everything else on this page is cheaper
but strictly weaker: the firmware comparison
([`ANE_FIRMWARE.md`](ANE_FIRMWARE.md)) and the platform table
([`PLATFORMS.md`](PLATFORMS.md)) narrow the question without answering it.

## Infrastructure gaps

- GitHub-hosted ARM64 macOS runners are virtual machines without an ANE:
  `hw.model VirtualMac2,1`, `kern.hv_vmm_present 1`, `neural_engine.count 0`,
  GPU `Apple Paravirtual device`. The platform probe therefore reports
  `platforms_observed: []` there and CI cannot answer the chip question. This is
  now measured, not suspected: see [`EXPERIMENTS-RUNNER.md`](EXPERIMENTS-RUNNER.md).
- The same runners are also not eligible for Apple Intelligence: 533 catalogue
  assets, 0 ready, `com.apple.fm.language.instruct_3b.base` unavailable in all
  25 languages. No asset can be fetched there, so the listing experiment above
  cannot run in CI either.
- `ParavirtualizedANE.framework` exists on macOS 26 and implements
  `_ANEVirtualPlatformClient requestWithVirtualANEModel:`. If a VM can be given
  a paravirtualised ANE, a runner *could* exercise the ANE path - but that
  requires a host that exposes it, which hosted runners do not document.
