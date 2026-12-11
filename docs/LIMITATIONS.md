# Limitations

What this work cannot establish, stated once and without hedging. Every claim in
`docs/` should be read against this list.

## 1. No execution was verified on a Neural Engine

This is the big one. `runtime.backend_verified` is `false` in every report this
repository can produce, and no report names a compute unit for an executed
operation. `MLComputePlan` says where Core ML *intends* to place operations; it
is read before the first inference and describes a compile-time decision. The
runtime is free to fall back.

Closing this needs one of:

- a hardware performance counter for the Neural Engine (not public),
- an instrumented Core ML runtime (needs a private entitlement),
- a per-operation execution trace (needs `com.apple.private.*`, or a jailbreak).

All three are out of scope: the goal is to measure an unmodified device. So the
strongest available statement is *"the plan assigns N of M operations to the
Neural Engine, the model loaded, the model executed, and the output is correct"*
— which is why reports are shaped that way instead of saying "ran on ANE".

## 2. No M1 measurements exist

There is no M1 in this repository's history. `docs/M1_CONTRIBUTION.md` describes
how to produce them; `results/` has no `m1/` directory and
`scripts/compare_device_reports.py` prints `missing` for every pair. Any A14-versus-M1
conclusion is currently unwritten, and that is deliberate.

## 3. The A14 run answers a narrower question than the one asked

`results/a14/coreml-a14.json` holds 64 reports from an iPhone 12 Pro (A14,
iOS 27.0.1): all executed, all numerically correct, **zero operations placed on
the Neural Engine by any of the four compute policies**. See
[`A14_RESULTS.md`](A14_RESULTS.md).

That is a real measurement and it is a negative one, but it is a negative result
about *these sixteen models*, not about the silicon. Every artefact is small
(median latency 27–97 µs, sample-to-sample spread around 24 %), and Core ML's
planner reports the Neural Engine as a *supported* device for only two
operations out of the twenty-three observed — `ios16.relu` and `ios17.linear`, in
`M08-fp16` alone — and prefers the CPU for both.

So the original question ("does a graph execute on the A14's Neural Engine")
remains unanswered, because no graph in this suite was ever planned there. What
the run establishes is that asking politely is not enough: `cpuAndNeuralEngine`
does not move a small model onto the Neural Engine. Whether a large one, or an
ahead-of-time compiled one, would be moved is untested.

## 4. The Intel host cannot answer the MPSGraph question

Every MPSGraph case aborts with `Unsupported MPS operation mps.placeholder`,
recorded per case as `process terminated by signal 6`. This host's Metal driver
is a software implementation and does not support the graphs. Eight documented
failures are the honest result; no host timing from this machine should be
quoted as a GPU measurement.

## 5. Simulator results are not device results

The iOS simulator runs on the Mac's CPU, has no Neural Engine, and its Metal
stack is different from a device's. A simulator report describes the Mac. The
app is not built for the simulator on purpose, so it cannot be mistaken for a
device run.

## 6. Synthesised models are not a workload

`M01`–`M10` are generated to probe placement decisions, not to represent real
inference. Their sizes (`[1,8,24]`, `[1,1,16,16]`) are small; several are small
enough that Core ML may refuse Neural Engine placement on cost grounds. A
negative placement result on a small model says little about larger models, which
is why `M02`, `M05` and `M07` are larger. Any claim of the form "model X runs on
the ANE" requires model X, not a probe.

## 7. Latency here is one machine's latency

The numbers are medians over 20 iterations on one device in one thermal state.
They are not throughput, not power efficiency, not sustained performance. A
sustained run heats the part and changes the numbers; the runner stops at
`serious` rather than reporting a throttled figure as if it were steady state.

## 8. Firmware comparisons are static analysis

`docs/ANE_FIRMWARE.md` compares bytes. A 38-byte difference between A14 and M1
firmware establishes that the images are near-identical, not that the hardware
behaves identically. The reverse is also true: an identical image does not prove
identical behaviour, because behaviour also depends on the model compilers and
the OS version.

## 9. The architecture matrix is a reconstruction

`docs/ARCHITECTURE_MATRIX.md` is reconstructed from `t<SoC>` → `h<arch>` strings
that are flat, not nested. `GetPlatformBundleNamesForPlatform` is the
authoritative source and is not public. Where the two might disagree, the binary
wins and the document is wrong.

## 10. CI is not evidence

The GitHub Actions runners used for the inventory work are virtual machines:
`hw.model` is `VirtualMac2,1`, `kern.hv_vmm_present` is `1`, and
`neural_engine.count` is `0`. Nothing that runs there can say anything about a
Neural Engine. CI checks that code compiles and that schemas validate; it does
not measure hardware, and a green check is not a result.

## 11. Report validation is not report truth

`scripts/validate_reports.py` checks internal consistency, schema conformance and
the absence of identifiers. It cannot tell whether a latency was measured or
invented. A report that passes validation is well-formed, not true.

## 12. What is out of scope on purpose

No jailbreak. No private entitlements. No `MobileGestalt` or `MobileAsset`
modification. No system file edits. No substitution of Apple Intelligence
assets. No telemetry, no analytics, no upload. These are not constraints imposed
from outside; they are what makes the measurements describe a stock device, and
a measurement of a modified device would not answer the question.
