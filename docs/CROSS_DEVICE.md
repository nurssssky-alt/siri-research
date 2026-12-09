# Cross-device test: does the same graph run the same way on M1 and A14?

Two things have to be true before an M1 Apple Intelligence model could run on an
A14, and they are independent:

1. the graph compiles for both platforms, and
2. Core ML given the same graph on both devices chooses the Neural Engine and
   produces the same arithmetic.

The shipped binaries argue the first point ([`SPECIALIZATION.md`](SPECIALIZATION.md),
[`ANE_FIRMWARE.md`](ANE_FIRMWARE.md), [`PLATFORMS.md`](PLATFORMS.md)). The
second point cannot be read out of a file at all: it has to be measured on a
device. This page is the kit for doing that, and it is deliberately small enough
to run in ten minutes on a device you own.

Nothing here needs a jailbreak, root, a developer certificate or an Apple
Intelligence entitlement. The probe uses public Core ML API only.

## The model

`scripts/make_xplat_model.py` builds a fixed-shape fp16 ML Program: two
convolutions, ReLU, max/avg pooling, a bias add and a softmax. No tokenizer, no
quantisation, no Apple asset. On the machine that builds it, it also writes
`reference.json` with the first output values, so a second device can compare
arithmetic and not just placement.

```sh
python3 -m pip install coremltools          # only needed to build the model
python3 scripts/make_xplat_model.py -o xplat/xplat.mlpackage \
    --reference xplat/reference.json
xcrun coremlcompiler compile xplat/xplat.mlpackage xplat
```

Status of this step: **not executed in the environment this research was
written in** — coremltools is not installed there and PyPI was unreachable at
the time. The script is included so the step is reproducible; treat its output
as unverified until someone runs it.

## The probe

`scripts/probes/xplat_probe.swift` loads a model, asks `MLComputePlan` which
compute device each operation runs on, runs the model with deterministic input
and prints a JSON summary. It reports placement, shapes, the first output
values and latency — never weights, never device identifiers.

```sh
swiftc -O -o xplat/xplat_probe scripts/probes/xplat_probe.swift
xplat/xplat_probe xplat/xplat.mlmodelc --compute-units all --iterations 5
# or, all four policies at once and the JSON kept next to it:
scripts/run_xplat_probe.sh xplat/xplat.mlmodelc xplat/results
```

The probe is known to work: it was compiled with Xcode 26.6 and run against a
system ML Program on x86_64 macOS 26.7.1, where it reports 182 operations on
`cpu`, 0 on `neuralEngine` and 254 unassigned (`const`, `cast`), exactly as
expected on a machine without an ANE. That run is committed as
`results/xplat/host-no-neural-engine.json` and is the negative control: on
hardware without a Neural Engine the probe does **not** invent `neuralEngine`
placement, so a positive result elsewhere means something.

## What to run, and on which device

| device | why | what it proves |
| --- | --- | --- |
| iPad Pro M1 or iPad Air M1 on iPadOS 27 | the closest thing to a phone that has Apple Intelligence | the graph reaches the ANE on an M-series iPad, and the platform string of every bundle it loads |
| MacBook with M1 on macOS 26 | the reference implementation | baseline placement and arithmetic |
| iPhone 12 Pro on iOS 27 | the target | whether the same graph can reach the ANE on A14 at all |
| any other A14/A15 device | control | separates "A14" from "this particular phone" |

The interesting comparison is `xplat.mlmodelc` on M1 against the same file on
A14: identical `operatorDevices` plus matching output values means the graph is
portable in practice, and any `neuralEngine` → `cpu` difference names exactly
which operations the A14 declines.

## What an M1 owner can collect without any of the above

Read-only, no build step, and the part that closes the largest remaining gap —
the `H13`/`H13G` pair in the same container:

```sh
# 1. Which platform bundles does this machine actually have?
find /System/Library/AssetsV2 -name "model.specialization.bundle" 2>/dev/null | head -20

# 2. Per container: platforms, sizes, hashes, the compiler command line.
python3 scripts/inspect_specialization.py <container.mlmodelc> \
    --markdown xplat/specialization.md --diff --diff-markdown xplat/graph-diff.md

# 3. What the catalogue thinks is available (no content, names and versions only).
modelcatalogdump 2>/dev/null | head -80
modelmanagerdump 2>/dev/null | head -80
```

`inspect_specialization.py` prints container names, platform names, sizes, short
hashes, 16-byte headers and the recorded `espressoc_host … --e5-platforms …`
line. It does not read weights. If the output contains a container that ships
both `H13.bundle` and `H13G.bundle`, that single file settles the question the
extrapolation in `SPECIALIZATION.md` is standing in for.

Whether `H13.bundle` can even be produced on an M1 is the second useful
answer: on a machine with an ANE the compiler emits a bundle for the *target*
platform, and `--e5-platforms H13,H13G` asks for both.

## Reporting the result

Send the JSON files. They contain model names, operator names, device
assignments, shapes, timings and the output values — no weights, no serial
numbers, no account data. `scripts/sanitize_results.py` runs over them before
anything is shared.

A report is most useful in this shape:

```
device:        iPad Pro 12.9" (M1), iPadOS 27.x
model:         xplat.mlmodelc, sha256 <of the .mlpackage, not the weights>
probe:         xplat_probe --compute-units all --iterations 5
placement:     conv 3/3 neuralEngine, linear 4/4 cpu, softmax 1/1 cpu
output[0:8]:   -0.0312 0.0044 …
latency ms:    1.42 1.40 1.41 1.43 1.41
```

If you also have an `H13`-named bundle from an Apple Intelligence container,
list `platforms`, `soc` and the compiler command line verbatim — that is the
evidence, not the interpretation.

## Draft issue text

Not published by this repository; a starting point if you want to report your
own result upstream or open a discussion:

> **Title:** Core ML placement of one ML Program on M1 versus A14 (iOS 27)
>
> I am comparing whether a graph compiled for the M1 ANE family (`H13G`,
> `t8103`) can be compiled and executed for the A14 ANE platform (`H13`,
> `t8101`), which Apple's own compiler lists inside the same family `H13`.
>
> Measurements, taken with read-only tooling on hardware I own:
>
> * restore-image ANE firmware for `t8101` and `t8103` differs in 38 of
>   5,079,065 bytes, all of them link metadata (UUIDs, build timestamps);
> * `MLComputePlan` on <device + OS> assigns `<n>` of `<m>` operations to
>   `neuralEngine` for the attached graph, and the output values differ from the
>   M1 reference by `<max abs diff>`;
> * `<container>` on `<device>` ships `model.specialization.bundle/<platform>.bundle`,
>   and the recorded compiler invocation is `<verbatim --e5-platforms line>`.
>
> Question: is a same-family cross-SoC ANE program supported, and is the
> absence of an `H13` payload on M-series devices a packaging decision or a
> hardware limitation?
>
> No weights, model files or device identifiers are attached.
