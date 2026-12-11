# MPSGraph compatibility

Core ML is a compiler: you hand it a model and it decides where the operations
go. MPSGraph is not — you build a graph from operations, name the device, and
compile. That makes it a useful second probe of the same question, and a
different one: a Core ML result tells you what a compiler chose, an MPSGraph
result tells you what the runtime did with an explicit request.

## The eight cases

| case | graph | what it probes |
| --- | --- | --- |
| `matmul` | `A[64,64] × B[64,64]` | the baseline dense operation |
| `batched_matmul` | `A[4,32,32] × B[4,32,32]` | whether batching changes placement or throughput |
| `softmax` | `softMax(x[1,8,64], axis: -1)` | a reduction-heavy op with no weights |
| `layer_norm` | mean/variance reduction, normalise, scale | the multi-op sequence Core ML sometimes fuses and sometimes does not |
| `rms_norm` | `x / sqrt(mean(x²) + eps) * w` | the same shape of work with a cheaper reduction |
| `attention` | `softmax(QKᵀ/√d) V` | the composition that decides modern inference cost |
| `reshape_broadcast` | reshape + broadcast add | pure data movement; a host that fails here cannot be trusted elsewhere |
| `fp16_arithmetic` | fp16 add/multiply | whether the half path is reachable at all |

Each case records four separate facts: `built`, `compiled`, `executed`, and
`passed` (numeric agreement with a CPU reference written in plain Swift, not in
MPSGraph, so the reference cannot inherit the runtime's bugs).

`built`, `compiled` and `executed` being true, with `passed` false, is a real and
interesting state: the graph ran, and produced the wrong answer. The struct
keeps `passed` optional precisely so that "did not compare" is distinguishable
from "compared and failed".

## The host that cannot answer

On the Intel host in this repository, every case aborts the process:

```
MPSRuntime.mm:274: failed assertion 'Unsupported MPS operation mps.placeholder'
```

That is the Metal driver refusing an operation MPSGraph itself synthesises for a
placeholder tensor. The process dies with `SIGABRT`, which cannot be caught in
Swift, so a single-process suite would lose all eight results at the first case.

`ResearchCommand mps` therefore runs each case as a child process
(`researchctl mps --one <case>`) and records the terminating signal as the
result:

```
matmul            failed  process terminated by signal 6
batched_matmul    failed  process terminated by signal 6
...
```

Eight identical failures are still a useful record: they establish that this host
cannot answer the question, in a way that can be re-checked, and they stop anyone
quoting a host-side MPSGraph timing as if it were a device measurement.

The iOS simulator is not a substitute. It has no Neural Engine, its Metal
implementation is a different stack, and its timings describe the Mac.

## What a device run should show

On an A14 or an M1, `built` and `compiled` should be true for all eight. What
varies is `executed`, `passed` and `latency_ms`:

- `reshape_broadcast` failing would indicate a genuine capability gap, not a
  performance difference.
- `fp16_arithmetic` failing on a part that supports fp16 would be surprising and
  worth reporting.
- `attention` is the case most likely to differ between generations, because its
  reductions and matmuls can be split across units differently.

A numeric failure with `executed` true is the most valuable outcome in this suite
and should never be smoothed over: it means the runtime produced a different
answer than the reference, and the tolerance used for each case is recorded so
the size of that disagreement can be judged.

## Tolerances

Each case carries its own tolerance, because a single global tolerance is either
too loose to catch a real bug or too tight for a reduction in fp16. The value is
written into every result, so a reader can see what "passed" meant for that case
rather than having to guess.

## The comparison that is not made

`docs/LIMITATIONS.md` records what this suite cannot establish: MPSGraph tells
you which device the graph was compiled for, not which unit executed a given
operation. `MPSGraphDevice` is chosen by the caller; whether the runtime honours
that choice for every operation, and whether a Neural Engine is involved at all,
is not exposed. A fast `attention` case on an A14 is evidence, not proof.
