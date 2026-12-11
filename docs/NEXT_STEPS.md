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

## Stage 3: the lab that produces the measurements

The two experiments above need an instrument that did not exist in this
repository. `packages/ResearchCore` and `apps/SiriResearchLab` are that
instrument: a Swift package with a `researchctl` CLI and a SwiftUI app that runs
ten generated models under four Core ML compute policies, reads
`MLComputePlan` for each, times executions and checks outputs against numpy
references. See [`LAB.md`](LAB.md) for what it does and
[`BENCHMARK_PROTOCOL.md`](BENCHMARK_PROTOCOL.md) for the conditions a run must
satisfy to count.

State of the instrument, honestly:

- The package builds and its 34 tests pass. It has been run on the Intel host
  in this repository: **64 reports, all executed, all 64 passing their
  correctness comparison against the reference, and zero operations placed on
  any Neural Engine** — which is the correct result for a part that has none. Those reports
  are in `results/intel/coreml-host.json`.
- The MPSGraph suite runs each of its eight cases in a child process because this
  host's Metal driver aborts on `mps.placeholder`. All eight are recorded as
  `process terminated by signal 6` in `results/intel/mps-host.json`. That is not
  a working GPU path; it is a documented dead end, and no timing from it should
  be quoted.
- The app builds for both iOS and macOS, has been signed, installed and run on
  the iPhone 12 Pro, and `results/a14/coreml-a14.json` holds what it produced:
  64 reports, all executed, all numerically correct, **zero operations placed on
  the Neural Engine under any policy**. Read
  [`A14_RESULTS.md`](A14_RESULTS.md) before quoting any of it, because the
  interesting part is why the plan refused.
- **No M1 measurements exist.** [`M1_CONTRIBUTION.md`](M1_CONTRIBUTION.md) is the
  protocol for producing them.

### What the instrument still cannot do

`MLComputePlan` reports placement, not execution. Every report sets
`runtime.backend_verified` to `false`, because no profiler is involved and no
public API states which unit executed a given operation. A plan that assigns
operations to the Neural Engine plus a latency that only makes sense there is
consistent evidence, not proof — see [`LIMITATIONS.md`](LIMITATIONS.md) §1.

### The immediate next steps, in order

1. **Build a model big enough that the planner has to choose.** The A14 run
   placed nothing on the Neural Engine, and the most likely reason is that the
   shapes are microseconds of work. Regenerate `M05`/`M07` at ten times the
   width and re-run: if the plan still refuses, the explanation is not cost, and
   the next candidates are the conversion target, the runtime compile path and
   the OS version. This is the single highest-value experiment available.
2. **Compare runtime-compiled against AOT-compiled.** `MLModel.compileModel` on
   device is not the same path as `coremlcompiler` ahead of time, and
   [`CROSS_DEVICE.md`](CROSS_DEVICE.md) already shows the compiler making
   different choices. If an AOT package is planned onto the Neural Engine and a
   runtime-compiled one is not, that is a finding about Core ML, not about the
   A14.
3. **Recruit the M1 run** described in
   [`M1_CONTRIBUTION.md`](M1_CONTRIBUTION.md). Until that exists, the
   A14-versus-M1 question has no data on one side, and the comparison script
   says `missing` instead of inventing a number.
4. Treat the 27–97 µs latencies as below the measurement floor. They are
   recorded, they are correct arithmetic, and they are not a policy comparison:
   the median sample-to-sample spread is 24 %. Any latency claim needs a model
   that runs for milliseconds.

### A path to verifying execution, if it is ever wanted

The only way to turn placement into proof on a stock device is a hardware
counter or a trace, and neither is public. The nearest legitimate substitute is
a latency argument strong enough to exclude the CPU: run the same graph under
`cpuOnly` and `cpuAndNeuralEngine`, and show that the second is faster than the
CPU can plausibly be for that shape. That is an inference and would be recorded
as one — it does not set `backend_verified`, and it should not be described as
having done so.
