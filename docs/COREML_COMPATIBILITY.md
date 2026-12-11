# Core ML compatibility

What the ten generated models are for, and what a run on each of them tells you
about a given Apple part. The models are probes, not benchmarks: each one is
built around an operation whose placement differs between compute units.

## The models

| id | shape | the operation that matters | why it is here |
| --- | --- | --- | --- |
| M01 | `[1,8,24] → 8 → 4` | `linear` | the floor. A dense layer with a small weight matrix runs anywhere; if this fails, nothing else is meaningful. |
| M02 | `[1,1,16,16] → conv → pool` | `conv`, `max_pool` | convolution is the canonical Neural Engine candidate. A plan that leaves `conv` on the CPU says something about the placement policy. |
| M03 | `[1,8,24]` | `layer_norm` | normalisation is where Core ML and the Neural Engine disagree most often; some versions fuse it, some do not. |
| M04 | `[1,8,24]` | `softmax` | cheap on any unit, but its presence changes what can be fused around it. |
| M05 | `[1,32,32]` | stacked dense | a chain long enough for fusion to matter. Compare its per-operation plan with M01's. |
| M06 | `[1,4,16]` | `gather` | an index-driven operation. On iOS 18 the serialiser drops `validate_indices` and the model fails at load; this model is the reason the generator targets iOS 17. |
| M07 | `[1,4,8,8]` | `conv` with a larger kernel | same family as M02, different cost profile. If M02 and M07 disagree about placement, the decision is cost-based. |
| M08 | `[1,8,24]` | quantised weights | three variants: float, `-fp16`, `-int8` weight-only. Precision affects placement and latency, so the comparison has to hold it fixed. |
| M09 | `[1,8,24]` | `gather` + dense | the model that exposed the stride bug in `MLMultiArray` reads. Its output shape is padded, so a reader that ignores strides gets plausible-looking garbage. |
| M10 | `[1,8,24]`, 5 steps | a pipeline | five chained submodels, `M10-s1` … `M10-s5`. A pipeline can be split across units, which no single model can show. |

Sixteen packages in total, because M08 has three precision variants and M10 has
five steps.

## What a run produces

For each `(model, policy)` pair:

```
stages.generated   ok  (path, sha256)
stages.compiled    ok  412 ms
stages.loaded      ok
stages.plan_built  ok
stages.executed    ok  20 iterations
compute_plan       { total: 7, cpu: 0, gpu: 0, neural_engine: 7, unassigned: 0 }
correctness        { passed: true, max_abs_error: 2.98e-08, cosine: 1.0 }
metrics            { median: 1.83, p95: 2.01, first: 9.44, iterations: 20 }
```

`const` operations are excluded from the plan counts: they carry weights, not
computation, and counting them makes every model look like it has more work than
it does.

## Reading a plan

- `neural_engine > 0` — Core ML chose to place at least one operation there.
  This is a compiler decision. It is necessary for the operation to run on the
  Neural Engine, not sufficient.
- `unassigned > 0` — the planner declined to place an operation. On a part that
  supports all three units this usually means an operation the runtime will
  handle itself; on a healthy run it is zero.
- `cpu == total` — the plan is entirely CPU. On an A14 or M1 under
  `cpuAndNeuralEngine` that is a negative result about the model, not about the
  hardware: either the non-const operations are unsupported, or placement was
  refused because the shapes are too small to amortise the transfer.

A model with a `[1,8,24]` input is small enough that Core ML may reasonably
refuse to move it to the Neural Engine at all. That is why M02, M05 and M07 are
larger: a negative result on M01 is unsurprising, a negative result on M07 is a
finding.

## Precision

`M08-int8` uses weight-only quantisation, dequantised before the matmul. Its
reference is computed against the *quantised* weights, so a match means the
runtime dequantised the same way. Observed agreement between Core ML and numpy
on this model is around `4e-3` absolute, against `3e-08` for the float model.
That gap is the quantisation, not an error, and a tolerance tuned for float
would fail it for the wrong reason.

Each precision variant carries its own `.reference.json`, and the runner picks
the reference by filename stem with `-fp16` / `-int8` falling back to the base
id. Comparing an int8 model's output to a float reference would produce a large
error and a correct-looking failure.

## Observed on an A14

Measured on an iPhone 12 Pro, iOS 27.0.1, 20 iterations, all four policies
(`docs/A14_RESULTS.md`). Every model executed and matched its reference. The
plans did not assign a single operation to the Neural Engine:

| id | operations | where the plan put them |
| --- | --- | --- |
| M01 | 10 | all `cpu` |
| M02 | 3 | all `cpu` |
| M03 | 12 | all `cpu` |
| M04 | 9 | all `cpu` |
| M05 | 15 | all `cpu` |
| M06 | 10 | all `cpu` |
| M07 | 2 | all `cpu` |
| M08 | 2 | all `cpu` |
| M08-fp16 | 4 | all `cpu`; `relu` and `linear` list `neural_engine` as *supported*, preferred `cpu` |
| M08-int8 | 3 | 2 `cpu`, 1 `unassigned` (`constexpr_affine_dequantize`) |
| M09 | 21 | all `cpu` |
| M10-s1 … s5 | 1 each | `cpu` |

Two consequences. The prediction in the section above was that "a negative
result on M07 is a finding" — it is now an observation: `M07`, with the largest
convolution in the suite, is still planned entirely onto the CPU. And
`M08-fp16` is the only artefact where the planner admits the possibility at all,
which makes precision a variable worth isolating: the same graph at fp32
(`M08`) does not list the Neural Engine for either of those operations.

What this does not show is that the A14 cannot use its Neural Engine. It shows
that Core ML declined, for models this small. See `docs/A14_RESULTS.md` for the
list of explanations worth testing, and `LIMITATIONS.md` §3.

## Verification status

`scripts/check_references.py` loads every package CPU-only and compares against
numpy. Current state: 16 of 16 agree. That establishes that the models and their
references are consistent, and nothing more — it says nothing about any
non-CPU unit, because it never asks for one.

## Known incompatibilities

**iOS 18 conversion target.** The generator uses `ct.target.iOS17` deliberately.
With the iOS 18 target, `gather` serialises without `validate_indices` and M06
and M09 fail to load. The failure is in the serialiser, not in the models.

**`Float16` on x86_64.** `Half.swift` implements binary16 conversion by hand
because `Float16` does not exist on the Intel host, and the same sources must
compile for both the host and the device.

**Strided multi-arrays.** `MLMultiArray.strides` are element strides and a buffer
can be row-padded. Reading with `array[i]` throws once `i` passes the logical
count, which is why `Numerics.flatten` walks the raw pointer with the declared
strides. This is not a compatibility issue between devices; it is a trap in the
API that produces wrong numbers when ignored, and M06, M09 and M10 all hit it.
