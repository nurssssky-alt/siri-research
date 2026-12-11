# M1 contribution

The central comparison in this research is A14 against M1. This repository
contains measurements for an A14 target and for an Intel host, and **no M1
measurements at all**. That is a gap, and the honest way to close it is to
describe exactly what someone with an M1 needs to run.

Nothing here asks you to send data anywhere. Run the protocol, keep the reports,
open a pull request.

## Why M1 and not something else

`H13G` maps to `t8103`, which is M1, and the platform bundles for it are present
in the firmware images this repository already analyses. The published
specialisation figures (`docs/SPECIALIZATION.md`) show a same-family graph
difference of 0.0115 % and a cross-family difference above 40 %, so the family
boundary — A-series against M-series — is where the interesting discontinuity
sits. An A14 next to an M1 is the shortest path across that boundary that a
single person can actually run.

## What you need

- An Apple-silicon Mac with an M1 (any variant: `MacBookAir10,1`,
  `MacBookPro17,1`, `Macmini9,1`, `iMac21,x`). An M1 *iPad* works too and is
  arguably a better control, because it runs iPadOS — the same OS family as the
  iPhone, on M-series silicon.
- Xcode 26.0+.
- About an hour, most of it waiting.

Confirm the SoC before you start, so the record says what was measured:

```sh
sysctl -n hw.model          # e.g. MacBookAir10,1  → M1
sysctl -n machdep.cpu.brand_string
system_profiler SPHardwareDataType | grep -E "Chip|Model Identifier"
```

`DeviceProbe.identity()` reads `hw.model` and maps it through a static table;
`MacBookAir10,1`, `MacBookPro17,1`, `Macmini9,1` and the `iMac21,x` family all
resolve to `M1`. If your machine is not in that table the report will say
`unknown`, which is a bug worth fixing in a pull request rather than working
around.

## What to run

### 1. The package suite

```sh
git clone https://github.com/nurssssky-alt/siri-research.git
cd siri-research/packages/ResearchCore
swift build -c release
swift test                             # 34 tests, should be 0 failures
./.build/release/researchctl device --json ../../results/m1/device-m1.json
./.build/release/researchctl models ../../models/generated \
    --iterations 20 --json ../../results/m1/coreml-m1.json
```

Regenerate the models first if `models/generated` is empty — it is git-ignored.
Follow `docs/BENCHMARK_PROTOCOL.md` for the conditions; the short version is:
on mains power or battery but not both in one session, Low Power Mode off,
`nominal`/`fair` thermal state, nothing else running.

### 2. The MPSGraph suite

```sh
./.build/release/researchctl mps --json ../../results/m1/mps-m1.json
```

This is the run where the M1 should differ most from this repository's Intel
host. Every case aborts there with an unsupported-operation assertion. On an M1
they should all build and execute. If some still fail, that is exactly the kind
of finding this comparison is for.

### 3. The app, on an M1 iPad if you have one

The app builds for iPadOS from the same project:

```sh
cd apps/SiriResearchLab
xcodebuild -project SiriResearchLab.xcodeproj -scheme SiriResearchLab \
    -destination 'id=<IPAD-UDID>' -configuration Release \
    -derivedDataPath build DEVELOPMENT_TEAM=<TEAMID> \
    -allowProvisioningUpdates build
```

Run *Run all policies*, export, and pull the file:

```sh
xcrun devicectl device copy from --device <IPAD-UDID> \
    --domain-type appDataContainer \
    --domain-identifier com.nurssssky.SiriResearchLab \
    --source Documents/reports.json \
    --destination results/m1/coreml-m1-ipad.json
```

An M1 iPad gives you a third axis — the same silicon as an M1 Mac, a different
OS — which is the cleanest way to separate "M1 is faster" from "macOS schedules
differently".

### 4. Check before you send

```sh
python3 scripts/validate_reports.py results/m1
python3 scripts/compare_device_reports.py results/m1 results/intel
python3 scripts/compare_device_reports.py results/m1 results/a14
```

Validation must pass. The comparison against `results/a14` will only work once
A14 reports exist; the script prints `missing` and exits non-zero until then,
which is the correct behaviour and not a bug you need to work around.

Then open a pull request adding `results/m1/` with a commit message stating the
machine (`hw.model`), the OS build, and the iteration count. Do not edit any
report by hand, and do not delete a failing run.

## What the current run would tell us

Stated in advance, so the result can contradict it rather than confirm it.

**Expected, from the published firmware analysis.** The A14 and M1 ANE firmware
images differ by 38 bytes of 5 079 065 — build and link metadata, not code. If
that is the whole difference, an M1 and an A14 should produce very similar
per-operation plans for the same model and the same policy, and their latencies
should differ by throughput rather than by capability. A large difference in
*which operations are placed where* would contradict this.

**Expected, from the plan semantics.** On both parts, `cpuAndNeuralEngine`
should move more operations to the Neural Engine than `cpuOnly`, and small
models (`M01`, `M03`, `M04`) may be refused placement entirely because the
transfer cost is not amortised. If an M1 places a small model on the Neural
Engine and an A14 does not, that is a policy difference between OS versions, not
between chips.

**The result that would matter most.** A model whose plan assigns every
operation to the Neural Engine on both parts, whose latency is dominated by
something other than CPU throughput on only one of them, and whose output is
still correct. That is the case where "it ran on the ANE" stops being an
inference. It is also the case this repository currently cannot demonstrate,
because no such report exists for either part.

## What an M1 contribution cannot settle

Even a complete M1 dataset leaves `runtime.backend_verified` false for both
machines, because the protocol has no profiler. A latency comparison across two
parts is evidence about performance, not proof about placement. See
`docs/LIMITATIONS.md`, which states this once, plainly, instead of hedging in
every table.
