# The ANE platform table, and what "family" means

Everything in this research rests on one distinction that Apple builds into its
compiler: an ANE program targets a **platform family**, not a chip. This page
records where that distinction comes from, the exact strings, and the two
experiments that can be run on a normal Mac to see the boundary.

## Where the table comes from

`AOTCompilerDriver` inside `Espresso.framework` accepts `--query-e5-platforms`
and `--query-e5-platform-families`. Both are plain lists in stdout. The driver
that calls them is `scripts/probes/e5_aot_driver.cpp`; the parser is
`scripts/e5_platforms.py`.

```sh
c++ -std=c++17 -O1 -o /tmp/e5_aot_driver scripts/probes/e5_aot_driver.cpp

python3 scripts/e5_platforms.py \
    --driver /tmp/e5_aot_driver \
    --espresso /System/Library/PrivateFrameworks/Espresso.framework/Versions/A/Espresso \
    --json results/platforms/platforms-host-macos26.json \
    --markdown results/platforms/platforms-host-macos26.md
```

Two dumps are committed: one from the host macOS 26.7.1 Espresso
(`results/platforms/platforms-host-macos26.*`) and one from the iOS 26.5
simulator runtime Espresso (`results/platforms/platforms-sim-ios265.*`). The
two lists are identical, cell for cell — no platform is present in one and
missing from the other, and no SoC id or codename differs. That is worth
stating because it means the iOS and macOS builds of the compiler agree about
the target set.

## The rows this research depends on

| platform | SoC id | ANE codename | family |
| --- | --- | --- | --- |
| `H13` | `t8101` | `sicily` | `H13` |
| `H13G` | `t8103` | `tonga` | `H13` |
| `H14` | `t8110` | `ellis` | `H14` |
| `H14G` | `t8112` | `staten` | `H14` |

`t8101` is the A14 (iPhone 12, iPad Air 4). `t8103` is the M1 (iPad Pro M1,
iPad Air M1, MacBook Pro M1). They are two platforms of one family, and their
ANE codenames differ — `sicily` against `tonga`. The compiler table therefore
says the same thing the `.e5` descriptors say: the pair is inside a family, and
the two members are distinguished by an SoC id, not by a different architecture
name.

The family list is the platform list with the variant suffix dropped:
`H13`, `H13P`, `H13C`, `H13D`, `H13G`, `H13S` all belong to `H13`, and there is
no family called `G`. So a program compiled "for the family" runs on either
member, and a program compiled for `H13G` alone does not list `H13`.

The rest of the table, for completeness: `H7` `t7000`, `H7P` `fiji`,
`H9` `t8010`, `H9P` `cayman`, `H9G` `t8011` `myst`, `H10` `t8015` `skye`,
`H11` `t8020` `cyprus`, `H11G` `t8027` `aruba`, `H12` `t8030` `cebu`,
`H13C` `t6001` `jadec`, `H13D` `t6002` `jaded`, `H13S` `t6000` `jades`,
`H14C` `t6021` `rhodesc`, `H14D` `t6022` `rhodesd`, `H14S` `t6020` `rhodess`,
`H15` `t8120` `crete`, `H15C` `t6031` `palma`, `H15D` `t6032` `palmad`,
`H15S` `t6030` `lobos`, `H15G` `t8122` `ibiza`, `H15M` `t6034` `palmam`,
`H16` `t8130` `coll`, `H16C` `t6041` `brava`, `H16S` `t6040` `bravas`,
`H16G` `t8132` `donan`, `H17` `t8140` `tahiti`, `H17G` `t8142` `hidra`,
`H17C`/`H17S` `t6050.VariantC`/`t6050.VariantS` `sotra`, `H18` `t8150`
`thera`, `M9` `t8006` `intel`, `M10` `t8301`, `M11` `t8310` `caicos`. The
exclave variants are separate rows (`H16G.Exclave`, `H17.Exclave`,
`H18.Exclave`), which is why the parser keeps the suffix.

Two honest caveats about this table:

1. It is per-release. The macOS 26.7.1 table stops at `H18` and has no `H18G`,
   while the 2026 study cited in [`SOURCES.md`](SOURCES.md) reports
   `H18G = t8152 = komodo` on a newer build. A newer dump will add rows; it
   cannot remove the `H13`/`H13G` relationship, because shipped `.e5`
   descriptors already name both.
2. `H13C`/`H13D`/`H13S` are `t600x` chips in family `H13`, so "one family" does
   not mean "one die". It means the compiler emits the same instruction set for
   them. The firmware check in [`ANE_FIRMWARE.md`](ANE_FIRMWARE.md) measures how
   close the two members that matter here really are.

## Experiment 1: compile one graph for H13 and for H13G

The direct comparison the shipped containers do not allow: ask the compiler to
build the same ML Program twice and compare the stages.

```sh
python3 scripts/e5_ir_compare.py --driver /tmp/e5_aot_driver \
    --espresso /System/Library/PrivateFrameworks/Espresso.framework/Versions/A/Espresso \
    --mil <some model.mil> --platforms H13,H13G,H14,H16G,H17G \
    --compute-units cpu --output-dir /tmp/e5diff \
    --json results/ir-compare/ir-cpu-host.json \
    --markdown results/ir-compare/ir-cpu-host.md
```

Committed result (`results/ir-compare/ir-cpu-host.md`, x86_64 macOS 26.7.1,
`model.mil` sha256 `4d75365b…`): **21 of 21 stages byte-identical** for every
platform against `H13`, after normalising the target name out of the paths. The
stages are `0_dumped_Optimized_InputOfMILCompilerForE5` through
`16_dumped_E5BackendToE5RTLowering` plus `main/main_bnns/{bnns_program.mil,
weights.bin}`. Stage 9 is literally called
`CanonicalizeForPlatform.mil` and still comes out identical.

That is a **null result, and the control that proves it is null**: the same
comparison also reports 21/21 identical for `H14`, `H16G` and `H17G`, which are
different families. With `--compute-units cpu` every graph goes to one BNNS
segment, so the ANE backend never runs and the experiment cannot see the
platform at all. The IR contains no platform name anywhere; the only place the
target appears is the output directory name.

The failure mode is not an error, which makes it easy to misread: on a machine
without a Neural Engine, `--e5-compute-units ane,cpu` is accepted and silently
produces a BNNS program (`results/ir-compare/ir-ane-host.json`, one segment,
`backend = string("bnns")`, no `main_ane`, no `.hwx`). Inside the iOS simulator
the driver refuses instead: `ANE backend validation on incompatible OS`.

## Experiment 2: run it on Apple silicon

This is the one experiment in the research that needs hardware, and it is
cheap: 10 minutes on any Mac with a Neural Engine. On an M1 host the ANE
backend is available, so the same command emits
`<platform>.bundle/main/main_ane/model.hwx` — the actual ANE program — and the
comparison becomes meaningful.

```sh
# on an M1/M2/M3/M4 Mac, macOS 26, Xcode 26 installed
c++ -std=c++17 -O1 -o /tmp/e5_aot_driver scripts/probes/e5_aot_driver.cpp
python3 scripts/e5_ir_compare.py --driver /tmp/e5_aot_driver \
    --espresso /System/Library/PrivateFrameworks/Espresso.framework/Versions/A/Espresso \
    --mil <model.mil> --platforms H13,H13G \
    --compute-units ane,cpu --output-dir /tmp/e5ane \
    --json xplat/ir-ane-m1.json --markdown xplat/ir-ane-m1.md
```

What the result would mean:

* `main_ane/model.hwx` present for both platforms and differing only in header
  metadata → the A14 and the M1 execute the same ANE program, and the earlier
  0.0115 % same-family figure extends to `H13`/`H13G` by measurement rather
  than by analogy.
* `main_ane` present for `H13G` only, or a hard error for `H13` → Apple's
  compiler itself treats the two as different code generators, which would be
  the first direct evidence against the M1→A14 assumption at the compilation
  level.
* `main_ane` for neither → the host's Espresso is not the component that does
  specialisation on that OS version; report it and stop.

Send the JSON and the Markdown; both contain only stage names, sizes and
hashes.

## What this does not settle

A matching `model.hwx` would prove that one graph can be compiled for both
chips. It would not prove that a real Apple Intelligence asset can be *loaded*
on an A14: the asset selection, the eligibility checks and the runtime
registration are separate gates, and they are listed in
[`INTEGRATION.md`](INTEGRATION.md).
