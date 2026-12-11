# A14 run

What the iPhone 12 Pro actually produced. Every number here comes from
`results/a14/coreml-a14.json`, 64 reports from one run, all validated by
`scripts/validate_reports.py`.

## The machine and the conditions

| | |
| --- | --- |
| model | `iPhone13,3` (from `hw.machine`) |
| SoC | A14 (`t8101`) — derived from the model identifier by a static table, not probed |
| memory | 5 993 496 576 bytes |
| processor count | 6 |
| OS | iOS 27.0.1, build `24A446`, arm64 |
| thermal | `nominal` at start and at end of all 64 runs |
| Low Power Mode | off in all 64 runs |
| iterations | 20 per report, plus warm-up |
| app | Release build, launched headless (`-autoRun YES -iterations 20`) |

`hw.machine`, not `hw.model`: on iOS 27 `hw.model` returns the board identifier
(`D53pAP`), and keying the SoC table on it silently produced `soc: null` in an
earlier run. The device identity bug is described in `LIMITATIONS.md`.

## What happened

All 64 runs completed all five stages.

| fact | value |
| --- | --- |
| reports | 64 (16 artefacts × 4 policies) |
| `runtime.status == ok` | 64 |
| `stages.executed.ok` | 64 |
| correctness compared | 64 |
| correctness passed | 64 |
| **operations placed on the Neural Engine** | **0** |
| `backend_verified` | `false` in all 64 |

The accuracy of every model matched its reference within tolerance, on every
policy, including the quantised ones. Core ML, on this device and this OS,
produces correct results for all ten models under all four compute policies.

## The finding

**Core ML does not place a single operation on the A14's Neural Engine for any
of the sixteen generated artefacts, under any of the four compute policies.**

That is not a claim that the hardware is absent — it is present, and the report
says so (`generator.hardware_kind: neural_engine_present`, derived from `A14`).
It is a statement about what the compiler chose.

The compute plan's `supported` sets explain it. Of the 23 distinct operations
observed across the suite, only two ever list `neural_engine` as a supported
device at all:

| operation | where |
| --- | --- |
| `ios16.relu` | `M08-fp16` only, under `cpuAndNeuralEngine` and `all` |
| `ios17.linear` | `M08-fp16` only, under `cpuAndNeuralEngine` and `all` |

Everything else — `conv`, `matmul`, `layer_norm`, `softmax`, `gather`,
`reduce_mean`, `reduce_sum`, `silu`, `gelu`, `max_pool`, `add`, `mul`,
`real_div`, `sqrt`, `reshape`, `concat`, `cast`, `select`,
`greater_equal` — reports `['cpu']` or `['cpu', 'gpu']`. And even for the two
operations that do admit the Neural Engine, `preferred` is `cpu`.

So the question "did it run on the ANE" is not merely unverified here. On this
evidence the answer for these models is that Core ML never even considered it,
except for two operations in one variant, which it then declined.

## Why this is not a hardware result

The honest reading is about the *models*, not the silicon. Candidates, in the
order they should be tested:

1. **The shapes are too small.** `[1,8,24]` is a few thousand multiply-adds. The
   cost of moving a tensor to the Neural Engine and back dwarfs the work, so a
   cost model would refuse. `M02` (`[1,1,16,16]` conv) and `M07` (larger kernel)
   are still small by real-model standards. This is the most likely explanation
   and it is directly testable: generate a model with the same operations at ten
   times the width.
2. **The conversion target.** The models are MIL programs at `opset_version`
   iOS 17. A newer or older target could produce a different program that the
   planner treats differently.
3. **Runtime compilation.** These packages are compiled on device by
   `MLModel.compileModel`, not ahead of time by `coremlcompiler`. If the AOT
   path produces ANE-eligible programs and the runtime path does not, this run
   cannot see it. This is worth testing because `docs/CROSS_DEVICE.md` already
   shows the compiler taking different paths.
4. **OS version.** iOS 27 is new. A placement policy change between iOS 26 and
   27 would look exactly like this.

Any of those is a more likely explanation than "the A14 has no working Neural
Engine", which contradicts every published measurement of that part.

## Latency, and why it is not a result

| | |
| --- | --- |
| median latency range | 0.0266 ms – 0.0971 ms |
| sample-to-sample spread (coefficient of variation) | median 0.24, max 6.01 |
| ANE-policy median inside the CPU-only interquartile band | 7 of 16 models |
| outside it | 9 of 16 |

At 27–97 microseconds per inference, with a median 24 % spread between
consecutive iterations of the *same* model, the differences between policies are
not distinguishable from noise. For example `M02` looks 1.68× faster under
`cpuAndNeuralEngine` than the Intel host, while `M04` looks 1.74× slower under
the same policy — with no mechanism that would produce either.

`scripts/compare_device_reports.py` will print those ratios, because they are
arithmetically correct. They must not be quoted as a policy comparison. A model
needs to run for milliseconds, not microseconds, before a placement difference
can be seen above the measurement floor.

## Reproducing this run

```sh
# clean container first: reports append across installs, and a re-install keeps
# the old history, so a "clean" run on a used container silently holds 128
xcrun devicectl device uninstall app --device <UDID> com.nurssssky.SiriResearchLab
xcrun devicectl device install app --device <UDID> <path>/SiriResearchLab.app
xcrun devicectl device process launch --device <UDID> \
    com.nurssssky.SiriResearchLab -- -autoRun YES -iterations 20

# wait for the suite, then pull
xcrun devicectl device copy from --device <UDID> \
    --domain-type appDataContainer \
    --domain-identifier com.nurssssky.SiriResearchLab \
    --source Documents/siri-research.json --destination results/a14/coreml-a14.json

python3 scripts/validate_reports.py results/a14
```

A bare `-autoRun` does not work: `NSArgumentDomain` parses `-key value` pairs, so
without a value the flag reads as false and the app launches idle. Pass
`-autoRun YES`.

## What this run does not answer

The research question was whether a graph executes on the A14's Neural Engine.
This run establishes that, for these models, Core ML never plans an operation
there — so the question cannot be answered with them. The next experiment is a
model large enough that the planner would have to choose, and the AOT-compiled
variant of the same graph, to separate the model's size from the compilation
path. `LIMITATIONS.md` §3 records the status of each claim.
