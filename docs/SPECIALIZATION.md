# Per-chip specialisation bundles

This is the part of the research that answers the question directly: Apple does
not ship one binary per model. It ships **one binary per ANE chip**, and the
compiler records which chips it targeted inside the artifact itself. Everything
below comes from files that are already on a macOS install (the iOS simulator
runtime) and is reproducible with `scripts/inspect_specialization.py`.

## Where per-chip binaries live

```
Foo.mlmodelc/
  model.specialization.bundle/
    H13.bundle/        # Apple A14 / M1 ANE generation
    H14.bundle/        # A15 / M2 generation
    ...
    jit.bundle/        # MIL source + weights, compiled on device at first load
```

`model.specialization.bundle` is the container Core ML / Espresso looks into
before touching the un-specialised `model.mil`. Each `<PLATFORM>.bundle` holds
the graph compiled for that chip plus an `<PLATFORM>.e5` descriptor.

Two shapes were observed:

| shape | payload inside `<PLATFORM>.bundle` |
| --- | --- |
| precompiled | `main_*/model.hwx` (Espresso ANE graph) + `*_bnns/bnns_program.bnnsir` (CPU fallback) + `<PLATFORM>.e5` |
| deferred (`jit.bundle`) | `main_*/jit_call.mil` (MIL source) + `main_*/weights.bin` + `jit.e5` |

`jit.bundle` carries no ANE graph at all. It is the "compile me on the device"
target, which is why `jit` appears next to the chip names in every list below.

## Apple's own record of the target list

The `<PLATFORM>.e5` descriptor is a flatbuffer that keeps the command line that
produced it. Example, verbatim from
`CoreSceneUnderstanding.framework/SystemSearch/v7.0.0/text_md7_6bit_ctx_512_77.mlmodelc`:

```
espressoc_host -i model.mil -o .../model.specialization.bundle
  --e5-platforms H13,H14,H15,H16,H17,H18P,jit
  --e5-compute-units cpu,ane
  --mil-entry-points main_ctx_512,main_ctx_77
  --ane-options InputAndConstantCaching=YES,EnableMILConstantCoalescing=YES
```

That is the same `--e5-platforms` option whose help text was recovered from the
shipped `Espresso` binary ("*Hxx specification above denotes a specific chip
(the 'P' phone chip)... E.g., H11 refers to H11P/cyprus and does not include
H11G/aruba*"). The descriptor also states `on-device-compilation = false`,
`espressoc-version = 3525.1.1`, `espressoc-component-ANEHostCompiler = 9.509.0`.

Consequence: the platform list of a shipping artifact is not an inference from
directory names, it is a recorded build input.

## The four containers that ship a specialisation bundle

All four are in the iOS 26.5 simulator runtime (`CoreSceneUnderstanding`); the
macOS host itself ships none.

| container | targets requested | bundles present |
| --- | --- | --- |
| `SystemSearch/v7.0.0/text_md7_6bit_ctx_512_77.mlmodelc` | `H13,H14,H15,H16,H17,H18P,jit` | `H13 H14 H15 H16 H17 H18 jit` |
| `SystemSearch/v7.0.0/token_md7_6bit.mlmodelc` | `H13,H14,H15,H16,H17,H18P,jit` | `H13 H14 H15 H16 H17 H18 jit` |
| `image_captioning/.../…_decoder_kmeans-6bit-cgs8.mlmodelc` | `H13G,H14G,H15G,H16G,H16P,H17P,H17G,H18P,jit` | `H13G H14G H15G H16 H16G H17 H17G H18 jit` |
| `image_captioning/.../…_bridge_kmeans-8bit-cgs8.mlmodelc` | same as above | same as above |

Two naming rules follow from the pairs:

* a **phone** chip (`H16P`, `H17P`, `H18P`) is stored as `H16`, `H17`, `H18` —
  the trailing `P` is dropped for the default variant of a family;
* a **non-phone** chip keeps its letter (`H13G`, `H16G`, `H17G`).

So `H13` and `H13G` are the same family, two variants: `H13` = the phone part
(A14), `H13G` = the Mac part (M1). The SoC numbers embedded in the descriptors
below make that identification exact rather than inferred.

## Which chip each platform name really is

The last words of every `<PLATFORM>.e5` descriptor hold the SoC this payload was
built for, as a `t<xxxx>` number. This removes the last guesswork:

| platform | SoC in the descriptor | SoC | product |
| --- | --- | --- | --- |
| `H13` | `t8101` | 0x8101 | A14 Bionic |
| `H13G` | `t8103` | 0x8103 | **Apple M1** |
| `H14` | `t8110` | 0x8110 | A15 Bionic |
| `H14G` | `t8112` | 0x8112 | M2 |
| `H15` | `t8120` | 0x8120 | A16 Bionic |
| `H15G` | `t8122` | 0x8122 | M3 |
| `H16` | `t8130` | 0x8130 | A17 Pro |
| `H16G` | `t8132` | 0x8132 | M4 |
| `H17` | `t8140` | 0x8140 | A18 |
| `H18` | `t8150` | 0x8150 | A19 |
| `jit` | `0x0100` | — | not a chip: the portable target |

So the naming rule is exact: **`H<gen>` is the phone SoC of that generation,
`H<gen>G` is the Mac SoC of the same ANE generation**, and the pair shares one
generation number in the graph header. For this repository the two relevant
rows are `H13 = t8101 = A14` and `H13G = t8103 = M1`: the iPhone 12 Pro and the
M1 Mac are the same ANE family, one product line apart.

The mapping of `t` numbers to products is public Apple SoC numbering; the
pairing of each number with a platform name here is read from the artifacts.
Only the first two rows are load-bearing for this repository (`t8101` = the
A14 in the phone under investigation, `t8103` = the M1 that compiles the models
in question); the rest are listed for completeness.

## The ANE generation number is inside the graph header

The first 12 bytes of every `model.hwx` are `cefaefbe 0000 0080 <dword>`. The
`<dword>` is constant per family and moves only between families:

| bundle | layout dword | family |
| --- | ---: | --- |
| `H13`, `H13G` | 4 | H13 (A14 / M1) |
| `H14`, `H14G` | 5 | H14 (A15 / M2) |
| `H15`, `H15G` | 6 | H15 (A16 / M3) |
| `H16`, `H16G` | 7 | H16 (A17 Pro / M4) |
| `H17`, `H17G` | 9 | H17 (A18) |
| `H18` | 10 | H18 (A19) |

The phone and the Mac variant of one family read the *same* number; the number
changes only when the family changes. Value `8` was not observed in these four
containers, so the numbering is not proven to be contiguous — treat it as an
observed ordering, not a specification.

## How much really differs between two chips

Byte comparison of the same payload across platforms
(`results/specialization/graph-diff.md`), 22 MiB graphs. Values below are from
the image-captioning decoder container; the same pairs in the bridge container
differ by less (1.65 %–18.7 %), because a smaller share of that graph runs on
the ANE at all.

| pair | relation | differing bytes |
| --- | --- | ---: |
| `H16` vs `H16G` | same family, phone vs Mac | 0.0115 % |
| `H17` vs `H17G` | same family, phone vs Mac | 0.0115 % |
| `H13G` vs `H14G` | neighbouring families | 40.96 % |
| `H16G` vs `H17G` | neighbouring families | 39.38 % |
| `H17` vs `H18` | neighbouring families | 51.00 % |

Across the whole corpus: same-family pairs differ by 0.0115 %–0.0559 %
(4 pairs), cross-family pairs by 1.65 %–51.01 % (29 pairs).

The same-family difference is confined to four 64 KiB blocks near the start of
the file — the segment name table and a length field. The first differing byte
sits inside the `"main_ane"` segment descriptor. In other words: **for a given
model, Apple compiles essentially one graph per ANE family, and the phone and
the Mac variant of that family receive byte-identical graph bodies.**

That claim is exactly as strong as the pairs it rests on. `H16`/`H16G` and
`H17`/`H17G` were compared; `H13`/`H13G` were not, because no container here
ships both. The generalisation to H13 is the one extrapolation in this
document, and it is why the remaining experiment in
[`NEXT_STEPS.md`](NEXT_STEPS.md) matters.

Two later measurements narrow that gap without a container, and neither
contradicts the extrapolation:

* the compiler itself reports `H13` and `H13G` as two platforms of one family,
  with the SoC ids this document reads out of the descriptors
  ([`PLATFORMS.md`](PLATFORMS.md));
* the ANE coprocessor firmware of the A14 and the M1 differs by 38 bytes out of
  5,079,065, all link metadata ([`ANE_FIRMWARE.md`](ANE_FIRMWARE.md)).

What is still missing is the one thing neither can give: an `H13G`-compiled
graph body and an `H13`-compiled graph body of the same model, side by side.

## The descriptor itself is one byte apart

The `<PLATFORM>.e5` files of one container are the same size and, compared
pairwise, differ in **exactly one byte**, at offset `0x1718` — the SoC field.
That holds for `H16` vs `H16G`, `H17` vs `H17G`, and even for `H16` vs `H17`.
So the descriptor is a per-graph document that names its chip, not a per-chip
compilation of anything.

`jit.e5` is shorter (4016 vs 5920 bytes) and reads `0x0100` in that field: it is
not a chip.

## What this does and does not establish

Proven by artifact inspection:

1. Per-chip compilation is real: every shipping container has one directory per
   requested platform, and different families get genuinely different bytes.
2. Within one family, the phone and the non-phone variant receive the same
   graph, modulo a few hundred bytes of metadata.
3. The compiler is told the platform list explicitly, and a portable
   `jit` target is always built alongside.
4. The loader on an A14 phone asks for the whole H13 family
   (`H13, H13P, H13G, H13S, H13C, H13D, universal, jit`), so an `H13G.bundle`
   that is present on disk is *findable*.

Still unmeasured:

* whether the runtime compares the layout dword against the ANE it finds, and
  what it does on a mismatch (no device with an ANE was available here);
* whether Apple Intelligence assets (the `com.apple.fm.*` bundles) contain a
  `model.specialization.bundle` at all, and if so whether they include `jit`.
  The iPhone in the original report had no such assets downloaded; the M1 host
  that could answer this was not available.

The second gap is the one decisive experiment left: on an M1 Mac with Apple
Intelligence assets present, list
`…/AssetData/*/model.specialization.bundle/`. Directory names only, no weights.
