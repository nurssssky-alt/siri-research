# Research question and method

## The question

Apple Intelligence and the new Siri pipeline (project Linwood) run language
models directly on the Apple Neural Engine. Those models are distributed as
compiled, chip-specific artefacts. The question investigated here is:

> Are the model artefacts that ship for M1-class Apple silicon
> architecturally usable on an A14 device such as the iPhone 12 Pro
> (`iPhone13,3`)?

The interesting part is not "does iOS allow it". It is whether the compiled
graph, the loader rules and the packaging make it *possible at all*, and which
single mechanism would be the blocker if it is not.

Four states have to be kept apart, because they fail for different reasons:

1. catalogue availability - the asset exists for this device and language;
2. download - the asset is fetched and decrypted on the device;
3. load - the model bundle is found by the E5 loader and mapped into memory;
4. execution - the ANE actually runs the graph.

A "no" at any state produces the same user-visible symptom (Siri falls back to
a server or a legacy path), so each state needs its own evidence.

## The method

All evidence is collected from artefacts that already exist on a machine:
framework binaries, compiled model containers, asset directories and the
diagnostic tools Apple ships. No model is downloaded, no weight is read, no
signature, entitlement or region check is bypassed.

Three sources of truth are used, in decreasing order of strength:

1. **Runtime behaviour** - what a tool reports on a machine
   (`modelcatalogdump`, Core ML compute plans, `MLModel` load results).
2. **Binary facts** - strings, symbols and tables inside the frameworks that
   implement loading (`Espresso`, `CoreML`, `ANECompiler`), read from the dyld
   shared cache or from a simulator runtime.
3. **Packaging facts** - the directory layout of shipping model containers,
   which shows which chip variants Apple actually compiles.

## What the evidence shows

### 1. The loader is family-based, not chip-based

`E5PlatformManagerImpl::GetPlatformBundleNamesForPlatform(Platform)` in
`Espresso` returns the set of bundle names that are acceptable for one
platform. For the H13 family the order observed is:

```
H13S, H13C, H13G, H13D, H13, H13P, ... universal, jit
```

The important consequence: a device whose own platform is `H13` will also
accept a bundle named `H13G.bundle`. `H13G` is the desktop-class chip of the
same generation. So **bundle naming alone does not prevent an M1-compiled
graph from being found on an A14 device**.

The Espresso compiler's own command-line documentation confirms the taxonomy
(`docs/ARCHITECTURE_MATRIX.md` quotes it):

> Hxx ... denotes a specific chip (the 'P' phone chip) and does not refer to an
> entire generation of chips. E.g., H11 refers to H11P/cyprus and does not
> include H11G/aruba as well.

and

> Each family listed implies that a compiled artifact should be generated for
> every chip in that family.

### 2. Apple ships multi-chip containers, and the variation is inside the bundle

Shipping containers on macOS and in the iOS simulator runtime carry one
sub-bundle per chip, for example:

```
SystemSearch.mlmodelc/
├── H13.bundle/  H13G.bundle/  H14.bundle/  H14G.bundle/  ...
├── H17.bundle/  H17G.bundle/  H18.bundle/
└── jit.bundle/
```

and `TextRecognition.framework` ships Espresso weight files named
`model.H13.espresso.hwx`, `model.H14.espresso.hwx`, `model.H15.espresso.hwx`.

So the per-chip split is not a special case for language models: it is how
Core ML packages a graph for more than one ANE generation, and it is produced
by the same compiler that builds Apple Intelligence bundles.

### 3. A downloaded Apple Intelligence asset can carry a single chip

The iPhone 12 Pro diagnostics that motivated this investigation show the
loader looking for the H13 family and finding only `H17.bundle`:

```
Unable to find a valid E5 in provided path . Found bundles : { H17.bundle }.
Expected : { H13.bundle, H13P.bundle, H13G.bundle, H13S.bundle, H13C.bundle,
             H13D.bundle, universal.bundle, jit.bundle }.
```

Two facts follow. The device is in the H13 family, and the asset it received
was compiled for H17 - the A18 generation. That is an *asset selection*
mismatch, not an architectural impossibility: the payload simply does not
contain a graph for this chip.

### 4. There are two escape hatches in the packaging format

The Espresso compiler documents both:

- `jit.bundle` - compilation deferred to the device. The compiler flag
  "Disable implicit JIT bundle compilation" implies JIT bundles are normally
  included; they are independent of the target chip.
- `universal.bundle` - a fallback variant with no chip-specific graph.

Any bundle that contains one of those is not blocked by chip naming at all.
Whether the H13 ANE can execute an H17-optimised graph is a different matter -
it is the execution state, not the load state.

### 5. Availability is gated before any of this matters

`modelcatalogdump` on macOS 26.7.1 (Intel) enumerates **535 model assets**,
each with a per-language readiness matrix, and reports **zero** ready assets:
no asset is fetchable on this device, in any language. The catalogue itself is
present and complete, so the gate is device-class eligibility, not the absence
of metadata.

## What is proven, what is inferred, what is unknown

| claim | status | evidence |
| --- | --- | --- |
| The E5 loader accepts a family of platform bundle names, including the `G` variant | **proven** | `GetPlatformBundleNamesForPlatform` output; the phone log's "Expected:" list |
| Apple compiles models per chip, with `H13` and `H13G` as distinct targets | **proven** | shipping containers, `model.H1x.espresso.hwx` files, compiler help text |
| The target chip list of a payload is recorded by Apple inside the artifact | **proven** | `.e5` keeps `espressoc ... --e5-platforms H13,…,jit`; see `SPECIALIZATION.md` |
| A phone chip is stored as `H16`, its non-phone sibling as `H13G`, `H16G` | **proven** | the requested list and the produced directory names of four containers |
| The compiled graph is per *family*: phone and Mac variants of one family differ by 0.0115 %, neighbouring families by 40 %+ | **measured** | `H16`/`H16G`, `H17`/`H17G` byte comparison, `results/specialization/graph-diff.md` |
| `H13` = A14 (t8101), `H13G` = M1 (t8103) | **proven** | each `.e5` descriptor carries its SoC: `H13` → 0x8101 = t8101 = A14, `H13G` → 0x8103 = t8103 = M1, `H16` → t8130 = A17 Pro, `H16G` → t8132 = M4 |
| An M1-compiled `H13G` graph executes correctly on an A14 ANE | **not contradicted, still unmeasured on hardware** | same family, same generation number, graph bodies equal within 0.0115 % for the families that could be compared; the H13/H13G pair itself was never in one container |
| `H13` and `H13G` are two platforms of one family, distinguished only by SoC id and ANE codename | **proven** | `--query-e5-platforms` and `--query-e5-platform-families`: `H13 = t8101 = sicily`, `H13G = t8103 = tonga`, family `H13`; `results/platforms/` |
| The ANE coprocessor firmware of the A14 and the M1 is the same program | **measured** | 38 differing bytes of 5,079,065, all link metadata; `docs/ANE_FIRMWARE.md` |
| Firmware differs more between OS families than between the two chips | **measured, one pair** | M1 iPadOS versus M1 macOS: 69,432 bytes (1.37 %); A14 iOS versus M1 iPadOS: 38 bytes |
| The compiler front end treats every platform identically | **measured, and it is a null result** | 21/21 stages byte-identical for `H13`, `H13G`, `H14`, `H16G`, `H17G` with `--compute-units cpu`; the ANE backend requires ANE hardware |
| Cross-family firmware is a different program | **measured** | 85.76 % / 86.91 % / 88.03 % / 88.04 % differing bytes against `H13` |
| Apple Intelligence models are downloadable on an A14 device | **refuted for the observed case** | the device received an H17-only payload; catalogue readiness is per device class |
| Linwood/Siri AI features are enabled on A14 | **refuted** | `_siriLinwoodSupported: 0` on the device |

## Why the answer is not simply "no"

Three independent mechanisms each would have to fail for a flat "no":

1. the loader would have to reject the bundle name - it does not, `H13G` is in
   the accepted list;
2. the container would have to lack a compatible graph - for the observed
   asset it does, but that is a packaging choice that `universal.bundle` and
   `jit.bundle` exist to avoid;
3. the ANE would have to lack the instructions the graph uses - unmeasured.

Only (2) is demonstrated, and it is demonstrated for *one* asset. That is why
the accurate conclusion is "blocked by asset selection and by an unmeasured
instruction-set question", not "architecturally impossible".

## The six questions this stage was asked

1. **Do the needed models exist in `H13`/`H13G` variants?** Not in any container
   that could be inspected. Every M-series container seen ships a `G` payload
   only, and no container ships both members of a family. The desktop image
   does carry phone-family weights for some models (`model.H13.espresso.hwx`),
   so the payload can exist; it is not shipped for Apple Intelligence models.
2. **Can `H13`/`H13G` graph equivalence be confirmed directly?** Not from
   shipped artifacts, and not on this hardware. What *can* be confirmed is that
   the compiler lists them as one family, that the A14 and M1 ANE firmware are
   the same program to within 38 bytes, and that the front end emits identical
   IR for both. The ANE code generator is the missing step, and it needs an ANE.
3. **How much do iPadOS M1 models differ from iOS?** The graph question cannot
   be answered from the restore images, because the iPadOS system volume is
   AEA-encrypted. What is readable — the ANE firmware — differs from iOS by less
   than the chip-to-chip difference inside a family, and by far less than
   macOS differs from iPadOS.
4. **Is there evidence of MPSGraph-level compatibility between M1 and A14?**
   No. The only MPSGraph observation in the field notes is an abort in
   `TGOnDeviceInferenceProviderService`, which is a failure of a different
   provider on the target device, not a cross-chip comparison.
5. **What still blocks an asset even with compatible models?** Seven gates, in
   order: asset selection, the specialisation step, OS/framework version, asset
   integrity, the auxiliary resources, the eligibility check, and the runtime
   compute path. [`INTEGRATION.md`](INTEGRATION.md) lists the evidence for each.
6. **Which next experiment gives the most information?** Compile one ML Program
   for `H13,H13G` on a Mac with a Neural Engine
   (`scripts/e5_ir_compare.py --compute-units ane,cpu`). Ten minutes, no Apple
   asset, and it converts the one remaining extrapolation into a measurement or
   a refutation. [`PLATFORMS.md`](PLATFORMS.md) has the exact command and how to
   read the result.

## How to settle the remaining question

See [`NEXT_STEPS.md`](NEXT_STEPS.md). The decisive experiment needs one
A14-class device and one M1-class Mac, both owned by the researcher, and a
Core ML program small enough to be written from scratch - no Apple weights are
required to test whether the *compiler* emits an `H13G` bundle that an A14
device accepts and executes.
