# Benchmark protocol

A latency number is meaningless without the conditions that produced it. This
protocol fixes those conditions so that a run on an iPhone 12 Pro and a run on
an M1 can be compared, and so that a reader can tell whether a difference is the
hardware or the person.

## What counts as a measurement

A measurement is a report from `researchctl` or from the app, in the shape
defined by `schemas/experiment-report.schema.json`, with:

- `stages.executed.ok` true,
- `metrics.median_latency_ms` present,
- `metrics.iterations` equal to the number in this protocol,
- the same `experiment.model_sha256` and `experiment.reference_sha256` on both
  sides,
- the same `experiment.compute_policy` on both sides.

A report missing any of those is a record of an attempt, not a measurement. It
stays in `results/`, and `scripts/compare_device_reports.py` excludes it from
comparison while still listing it.

## Fixed inputs

All inputs are generated from a fixed linear congruential sequence seeded per
model, so the same model produces the same input bytes on every machine and both
machines see bit-identical input. Weights are deterministic at generation time;
`manifest.json` records a SHA-256 for every generated file and
`scripts/check_references.py` re-verifies each against numpy.

Neither side may substitute its own input generator. If the input bytes differ,
the comparison is invalid regardless of what the timings say.

## Iteration counts

| purpose | warm-up | measured | report |
| --- | --- | --- | --- |
| correctness | 1 | 1 | `iterations: 1` |
| timing | 5 | 20 | `iterations: 20` |
| benchmark | 10 | 100 | `iterations: 100` |

The reported value is the warm-up-excluded median across measured iterations, and
`p95_latency_ms` is nearest-rank over the same samples — not interpolated, so a
reader can find the sample it came from. `first_inference_ms` is recorded
separately because the first inference includes the cost of whatever the runtime
lazily builds, and on a Neural Engine that cost is large.

Different iteration counts are not comparable, and the comparison script refuses
to compare them rather than normalising.

## Order of operations

A single run on a device:

1. Read device identity and thermal state.
2. Compile the model (timed separately).
3. Load it with the policy under test.
4. Read the compute plan for the loaded model.
5. Warm up.
6. Measure.
7. Compare the output of the last measured inference against the reference.
8. Record the thermal state again.

The plan is read after loading, not before, because `MLComputePlan` describes a
loaded model. It is read before running, because a plan read afterwards would be
describing a model that has already adapted.

## Thermal and power conditions

The device is:

- unplugged, or charging — recorded, because charging changes the thermal
  headroom — but never running with the charger removed mid-suite,
- at Low Power Mode **off** (`runtime.low_power_mode` records the actual value),
- at a thermal state of `nominal` or `fair` at the start of a run,
- not in direct sun, not under a blanket, not in a case that insulates it.

The runner stops the suite when the thermal state reaches `serious` and refuses
to start at `critical`. Both facts are recorded in `runtime.thermal_state_at_end`
and in `runtime.status`. A suite that stopped early is not a complete suite; the
missing models are missing, not zero.

Runs are separated by at least 30 seconds when more than four models are run in
sequence, so that one model's heat does not become the next model's noise. If
that lengthens the suite past what the device tolerates, run fewer models per
session instead of shortening the gap.

## Background conditions

Before a run: no other app in the foreground, no background download, no
screen recording, Wi-Fi on but idle, Bluetooth as the user normally has it.

Do not run the suite with Xcode attached in a debug session. A debugger changes
both the timing and the process's memory behaviour. `devicectl device process
launch` without `--console` is the supported way to start a release build.

## What to run on each side

The same generated models, the same four policies, the same iteration count:

```sh
# on the Mac
./.build/release/researchctl models models/generated --iterations 20 \
    --json results/intel/coreml-host.json

# on the device, from the app: Run all policies, iterations 20
# then export, pull the file, and store it as results/a14/coreml-a14.json
```

To pull a report off the device:

```sh
xcrun devicectl device copy from \
    --device <UDID> \
    --domain-type appDataContainer \
    --domain-identifier com.nurssssky.SiriResearchLab \
    --source Documents/reports.json \
    --destination results/a14/coreml-a14.json
```

Adjust the container path to wherever the app wrote it; the app stores reports in
its Application Support directory and exports to a temporary file, and the export
is the file to pull.

## Recording

Every report goes in `results/<machine>/` unchanged. Do not edit a number, do not
delete a failed run, do not merge two sessions into one file by hand — the
comparison script groups by `(model, policy, iterations)` and handles duplicates.

Then:

```sh
python3 scripts/validate_reports.py results/a14 results/intel
python3 scripts/compare_device_reports.py results/a14 results/m1 \
    --label-a "iPhone 12 Pro (A14)" --label-b "M1"
```

The validation must pass before a number is quoted anywhere, including in a
commit message.

## What this protocol cannot settle

It measures latency and correctness. It does not measure which unit executed an
operation: `runtime.backend_verified` is `false` in every report this protocol
produces, because no profiler is involved. A plan that assigns operations to the
Neural Engine plus a latency that only makes sense for a Neural Engine is
consistent evidence, not proof.

Settling that question needs either a hardware performance counter, an
instrumented runtime, or a documented per-operation trace. None of those is
available without a private entitlement or a jailbreak, both of which are out of
scope — see `docs/LIMITATIONS.md`.
