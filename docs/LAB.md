# The lab

Three things live in this repository, and it matters which is which.

**Tools for inspecting what Apple ships.** The scripts in `scripts/` read
`.mlmodelc` containers, E5 platform bundles and firmware images, and report
what is inside them: sizes, hashes, compiler command lines, per-operation
compute-device assignments. They run on a Mac and need nothing on a device.

**A measuring instrument that runs on a device.** `packages/ResearchCore` is a
Swift package, and `apps/SiriResearchLab` is the app that drives it. Together
they generate inputs, run models under four Core ML compute policies, read the
compute plan, time executions and compare results against a reference.

**A record.** `results/` holds what those runs produced, in the format defined
by `schemas/experiment-report.schema.json`.

The research question is narrow: *when a Core ML or MPSGraph graph is asked to
use the Neural Engine on an A14, does it run there, and how does that compare to
an M1?* Everything below exists to answer it without overstating the answer.

## What this lab refuses to do

These refusals are the design, not a disclaimer added afterwards.

**It does not call a plan an execution.** `MLComputePlan` reports where Core ML
*intends* to place each operation. That is a statement about a compiler, made
before the first inference. A model can be planned onto the Neural Engine and
then fall back at runtime; a model can be planned entirely onto the CPU and
still be fast. So `compute_plan` and `stages.executed` are separate fields, and
`runtime.backend_verified` stays `false` unless something proves the executed
work ran on a specific unit.

**It does not have a profiler, so it does not claim one.** Without an
instrumented build, a hardware counter or a trace, "executed on the Neural
Engine" cannot be established. It can be *inferred*: a plan that assigns
operations to the Neural Engine, a model that loads successfully with that
assignment, and a latency incompatible with the CPU all point the same way. That
is an argument, not a measurement, and the reports are written so a reader can
see which one they are getting.

**It does not report a missing number as zero.** If a stage never ran, the key
is absent. If latency was not measured, `median_latency_ms` is absent — not `0`,
which would read as "instant" and poison every comparison downstream. The schema
and `scripts/validate_reports.py` both enforce this.

**It does not fabricate a run for hardware it does not have.** There is no M1 in
this repository's history. `docs/M1_CONTRIBUTION.md` describes how someone with
one produces the numbers; `results/` contains no M1 directory, and the
comparison script prints `missing` rather than a difference.

**It does not send anything anywhere.** The app target has no networking code.
Reports carry no device identifier, no account, no hostname. The schema has no
field for them, the validator rejects them by pattern if they appear anyway, and
the export is a plain JSON file the user shares by hand.

## The five stages

Every Core ML run records five stages independently, because they fail
independently and the difference between them is the whole point.

| stage | what it proves | what it does not |
| --- | --- | --- |
| `generated` | a model package exists at a known path with a known hash | that it is valid |
| `compiled` | `MLModel.compileModel` accepted it, and how long that took | that it can load |
| `loaded` | the compiled artifact loaded with a given `MLModelConfiguration` | that any operation is where the plan says |
| `plan_built` | `MLComputePlan.load` produced a plan for the loaded model | that the plan is honoured at run time |
| `executed` | N inferences completed and their output was captured | that the output is correct, or which unit ran it |

`correctness` is a sixth fact, separate again, and only present when a reference
exists. `runtime.status` is `ok` only when every stage that was attempted
succeeded.

## Compute policies

Four policies are run for each model, because the interesting comparison is not
"fast or slow" but "what changes when the request changes".

- `cpuOnly` — the baseline. Always available, always the reference.
- `cpuAndGPU` — Metal path where the plan allows it.
- `cpuAndNeuralEngine` — the request that the research question is about.
- `all` — Core ML decides.

On a part with no Neural Engine, `cpuAndNeuralEngine` still loads and runs; it
simply plans nothing onto the Neural Engine. That is a finding, and it is
recorded as one rather than as an error.

## Test models

Ten synthetic models (`M01`–`M10`, from `scripts/generate_test_models.py`) cover
the operations that decide whether a graph reaches the Neural Engine: dense
layers, convolution, pooling, normalisation in several forms, softmax,
attention-like matmuls, gather/scatter, quantised weights and a multi-step
pipeline. They are generated, not downloaded, and their references are computed
in numpy and checked by `scripts/check_references.py` before any device run.

They are synthetic because a real model would bring its own licensing, its own
size, and its own undocumented assumptions. A generated model with a known
answer is a better instrument.

## The MPSGraph side

`MPSGraphLab.swift` builds eight small graphs against the public MPSGraph API and
checks each against a CPU reference written in plain Swift. This is a second,
independent probe of the same question: Core ML is a compiler with its own
placement decisions, MPSGraph is closer to the metal and takes a device
explicitly.

On the Intel host every one of these graphs aborts the process, so the CLI runs
each case in its own child process and records the signal. That is why a suite
of eight failures is still a useful result: it says the host cannot answer the
question, in a way that can be checked.

## What it found

Two runs exist, and neither answers the original question.

On the Intel host: 64 runs, all correct, no Neural Engine in any plan, which is
the right answer for a machine that has none. On the iPhone 12 Pro (A14, iOS 27):
also 64 runs, also all correct, also **no operation placed on the Neural Engine
under any of the four policies**. Ten models, sixteen artefacts, four policies,
and Core ML's planner never chose the Neural Engine once — it did not even list
it as a supported device for twenty-one of the twenty-three operations observed.
[`A14_RESULTS.md`](A14_RESULTS.md) sets out what that means and what it does not.

The short version: a negative result about the models, not yet about the
hardware. A model small enough to run in 30 microseconds does not give the
planner a reason to move a tensor off the CPU, and this suite is full of them.

## Reading a report

```sh
# is this report internally consistent and free of identifiers?
python3 scripts/validate_reports.py results/intel results/a14

# what changed between two machines?
python3 scripts/compare_device_reports.py results/a14 results/m1

# does a model still match its reference?
python3 scripts/check_references.py models/generated
```

The comparison script will not print a ratio for a pair that ran under different
policies or different iteration counts, and will not print one at all when a
side is missing. That stubbornness is the feature.
