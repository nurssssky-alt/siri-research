# The E5 platform taxonomy

> **Authoritative table:** [`PLATFORMS.md`](PLATFORMS.md) records the platform
> list straight out of Apple's compiler (`--query-e5-platforms`,
> `--query-e5-platform-families`), including SoC ids and ANE codenames. The
> reconstruction below explains how that list is used by the loader; where the
> two disagree, the dump in `results/platforms/` wins.

Everything in this document is extracted from Apple binaries that ship on a
normal machine: the `Espresso` framework (foundation of the E5 compiler and
loader), `ANECompiler`, and the diagnostic strings they expose. Nothing is
guessed from public blog posts; where a conclusion is an inference it is
labelled as one.

## 1. What a "platform" is

Compiled models are delivered inside a container that may hold one
sub-bundle per chip. The chip name is the *platform*, written as `H<gen>` plus
optional letter:

```
<container>.mlmodelc/
├── H13.bundle/
├── H13G.bundle/
├── H14.bundle/
├── universal.bundle/
└── jit.bundle/
```

The Espresso compiler's own help text describes the scheme explicitly
(quoted verbatim from the binary, `Espresso` in the iOS 26.5 simulator
runtime):

> Comma-separated list of target platforms (Hxx). Note: Hxx specification
> above denotes a specific chip (the 'P' phone chip) and does not refer to an
> entire generation of chips. E.g., H11 refers to H11P/cyprus and does not
> include H11G/aruba as well.

> Comma-separated list of platform families (Hxx). Each family listed implies
> that a compiled artifact should be generated for every chip in that family.
> Families include all platforms the share the base name. For example, family
> H11 -> cyprus (H11) and aruba (H11G). Family M9 -> platform M9.

Two things are stated by Apple's own tooling here:

1. `H<n>` is **a chip**, not a generation; the letter suffix identifies
   another chip of the same generation.
2. A **family** is the set of chips that share the base name, and a family
   compile produces one artifact per chip.

## 2. Platform names present in the binaries

The full set of platform names referenced by `Espresso`/`E5RT`:

| group | values |
| --- | --- |
| `H1x` families | `H10`, `H10P`, `H11`, `H11P`, `H11G`, `H12`, `H12P`, `H13`, `H13P`, `H13G`, `H13S`, `H13C`, `H13D`, `H14`, `H14P`, `H14G`, `H14S`, `H14C`, `H14D`, `H15`, `H15P`, `H15G`, `H15S`, `H15C`, `H15D`, `H15M`, `H16`, `H16P`, `H16S`, `H16C`, `H16G`, `H17`, `H17P`, `H17S`, `H17C`, `H17G`, `H18`, `H18P` |
| older | `H7`, `H7P`, `H9`, `H9P`, `H9G`, `M9`, `M10`, `M11` |
| cross-chip | `universal`, `jit`, `intel`, `Unknown platform` |

`ANECompiler` additionally accepts these `-arch`-style names
(`BNNSConvertTargetSoC` and the ANE compiler tables):

```
h7g h7p h8g h8p h9g h9p h10p h11g h11p h12p h13c h13d h13g h13p h13s
h14c h14d h14g h14p h14s h15g h15p h15s h15c h15d h15m h16p h16g h16s
h16c h16d h17a h17p m8p m9 m10 m11 h17c h17g h17s h18a h18p
```

and the ANE architecture enum in the same framework names the generations
that have a validator:

```
ANEArchitectureH11E .. ANEArchitectureH18E, H13GE, H14GE, H14GN301E,
H15GE, H16GE, H17GE, H17GN301aE, H18E, M9E, M10E, M11E, EPU19
```

Note that `H13G` has its **own** architecture case, separate from `H13`, and
that the `N301` variants (`H14G.N301`, `H17G.N301a`) exist as separate
composite names - the same packaging scheme applied to a headset product.

## 3. SoC identifiers next to platform names

`Espresso` contains a table that pairs phone SoC identifiers (`t<4 digits>`)
with platform names. Observed sequence (macOS 26.7.1 shared cache):

```
t8020  t8028  t8006  t8030  t8101  h13p h13c h13d h13s
t1  t8101?  t8110  h14p  t8112  h14d h14s  t6021
t8120  h15p  t8122  h15d h15m h15s  t6031
t8130  h16p  t8132  t6041  t8140  h17p  t8142
t6051  t6052  t6050  t8150  h18p  u3
```

The table is a flat string block, so the grouping above is reconstructed, not
read from a struct. What it does show unambiguously is that the `t8101` range
(the A14 generation) is adjacent to the `h13*` names, `t8110` to `h14p`,
`t8120` to `h15p`, `t8130` to `h16p`, `t8140` to `h17p`, `t8150` to `h18p`.

An additional, independent pairing exists in the shared cache:

```
H11 M9 M10 H12 — — — — H13G H14 H14G H15 H15G M11 H16 H16G H17 H17G
H18 H18P N301 H14G.N301 N301a H17G.N301a
```

This is the validator table: the architectures for which a model validator
exists. `H13G` appears, `H13` appears in the lowercase validator list next to
it (`h13 h13g`), and no `H13P/H13S/H13C/H13D` validator entries exist.

### 3a. The generation number inside the compiled graph

A fourth, independent source of the same ordering is the compiled artifact
itself. The `model.hwx` that Apple ships per chip starts with
`cefaefbe 0000 0080 <dword>`, and that dword is constant per family:

| family | `H13` | `H14` | `H15` | `H16` | `H17` | `H18` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| dword at offset 8 | 4 | 5 | 6 | 7 | 9 | 10 |

`H13` and `H13G` both read `4`; `H14` and `H14G` both read `5`; `H16`,
`H16G`, `H17`, `H17G` read `7`, `7`, `9`, `9`. This is measured on four
shipping containers, see [`SPECIALIZATION.md`](SPECIALIZATION.md). Value `8`
was not observed, so the ordering is empirical, not a specification.

## 4. Which family an A14 device searches

The authoritative answer comes from the device itself. On `iPhone13,3` the E5
loader emitted:

```
Unable to find a valid E5 in provided path . Found bundles : { H17.bundle }.
Expected : { H13.bundle, H13P.bundle, H13G.bundle, H13S.bundle,
             H13C.bundle, H13D.bundle, universal.bundle, jit.bundle }.
```

So an A14 device searches the whole H13 family **including `H13G`** plus
`universal` and `jit`. That list is the return value of
`GetPlatformBundleNamesForPlatform(H13)` observed at runtime, and it is the
single most important fact in this repository: a bundle compiled for the M1
platform is *found* by an A14 device.

| device family | searches | source |
| --- | --- | --- |
| A14 / `H13` | `H13`, `H13P`, `H13G`, `H13S`, `H13C`, `H13D`, `universal`, `jit` | runtime log, `iPhone13,3` |
| unknown others | same scheme per family | `GetPlatformBundleNamesForPlatform` |

## 5. Where the letters come from (inference, clearly labelled)

The `.p`, `.c`, `.d`, `.s`, `.g`, `.m`, `.a` suffixes appear in compiler tables
but Apple never publishes their meaning. The evidence supports the following
reading, which is an **inference**:

| suffix | meaning (inferred) | supporting evidence |
| --- | --- | --- |
| `P` | phone chip of that generation | compiler help: "the 'P' phone chip" |
| `G` | desktop/laptop chip of that generation (M-series) | `H14G.N301` = headset product; validator names only `G` variants as separate architectures |
| `S`, `C`, `D`, `M`, `A` | other package variants of the same generation | sub-bundle names in shipping containers, e.g. `H15M.bundle`, `H17C.bundle` |

Under that reading `H13` = the A14 phone ANE and `H13G` = the M1 ANE, and
`H13GE` being a distinct architecture case in `ANECompiler` means the two are
not treated as identical by the compiler. This is consistent with everything
observed, but it is **not** confirmed by an Apple document, and it is the
first thing to verify experimentally (see `EXPERIMENTS.md`, experiment E5).

## 6. Practical consequences for the research question

1. **Name matching is not the blocker.** `H13G.bundle` is in the A14 family
   list.
2. **Asset selection is a real blocker.** The observed asset contained only
   `H17.bundle`, so the loader had nothing to load.
3. **`universal.bundle` and `jit.bundle` bypass chip selection entirely.**
   Their absence from an asset is a packaging decision, not a hardware limit.
4. **Instruction-level compatibility is unknown.** A distinct `H13GE`
   architecture case, and per-chip weight files (`model.H13.espresso.hwx`),
   show Apple treats the ANEs as different targets. Whether the difference is
   only in tuning or in the instruction set is not observable without running
   a graph on both chips.
