# Dead ends, and the evidence that closed them

Recording these matters: each one cost time, and each one would cost the same
time again without a note.

## 1. `coremltools` on Python 3.15

```
RuntimeError: BlobWriter not loaded
```

The wheel installs but the native `libmilstoragepython` fails to load under
Python 3.15. Workaround used here: a Python 3.13 virtualenv. The probe script
therefore reports `build.status = unavailable` and continues instead of
crashing when `coremltools` cannot import, so a broken toolchain never hides
the other results.

## 2. `coremlcompiler` cannot target a chip

`coremlcompiler` supports `compile|encrypt|generate|metadata|variant|version`,
with `--platform` meaning *operating system* (`macOS|iOS|...`), not ANE
platform. There is no flag for `H13G`. The Espresso compiler that has
`--e5-platforms` exists only inside the frameworks; no CLI ships it. Any plan
that assumed "compile for the M1 chip, load on A14" via public tooling is
therefore not reproducible.

## 3. Simulator runtime has no assets

The iOS 26.5 runtime root has frameworks and model strings, but **no
`AssetsV2` directory at all**. A fresh runtime installs no on-device assets, so
"inspect the iOS assets in the simulator" cannot work without downloading
them, which is out of scope.

## 4. The macOS host cannot demonstrate ANE behaviour

On an Intel host every Core ML op goes to `op.cpu.*`, no
`model.specialization.bundle` is created, and `ane.neural_engine.available` is
`false`. That is a usable negative control but proves nothing about Apple
silicon. All ANE claims must come from ARM64 hardware.

## 5. `find` with one trailing `-print` silently drops results

`discover_models.sh` initially returned 0 entries. Cause: a single `-print`
at the end of an expression tree applies only to the **last** `-o` branch. The
fix emits `-print` per branch. Reproduced with a minimal case: 3 patterns, 1
match, 0 lines printed.

## 6. `-xdev` plus a prune group suppresses everything

Same script, second bug: combining `-xdev` with the prune expression removed
all output. The script now prunes explicit paths instead of relying on `-xdev`.

## 7. `modelcatalogdump --verbose` is not a flag

The binary contains the string `--verbose`, but the argument parser rejects
it (`Error: Unknown option '--verbose'`). The default output already contains
everything relevant, including the per-language matrix.

## 8. No passwordless `sudo`, no `/private/var/MobileAsset` on macOS

Asset inspection stays inside `/System/Library/AssetsV2` and `~/Library`,
which is readable without elevation. This limits the study to assets that are
already installed, which is acceptable: the question is about packaging, not
about fetching.

## 9. Strings archaeology has limits

The `t<SoC>` to `h<arch>` pairing in `Espresso` is a flat string block without
structure information; the grouping in `ARCHITECTURE_MATRIX.md` is a
reconstruction. Treat the table as evidence of adjacency, not of a parsed
struct. The authoritative per-device answer is the runtime family list from
`GetPlatformBundleNamesForPlatform`, which is why experiment E5 exists.

## 10. The ANE backend needs an ANE, and says so only sometimes

`AOTCompilerDriver --query-e5-platforms` works everywhere, and compiling with
`--e5-compute-units cpu` works on any Mac. Asking for the ANE backend is a
different matter:

* on an x86_64 Mac it is **accepted silently** and produces a BNNS program:
  one segment, `backend = string("bnns")`, no `main_ane`, no `model.hwx`
  (`results/ir-compare/ir-ane-host.json`);
* inside the iOS simulator it fails outright with
  `ANE backend validation on incompatible OS`.

So the same command that answers the question on an M-series Mac returns a
plausible-looking wrong answer on a machine without a Neural Engine. Any
"compiled for both platforms" result must be checked for `main_ane` in the
output tree, not for an exit code of 0.

## 11. Restore images are encrypted where it matters

`Firmware/` in an iOS or iPadOS restore image is plain, and that is where the
ANE coprocessor firmware lives. Everything else — the dyld cache,
`ModelCatalog`, MobileAsset metadata, the shipped `.e5` bundles — sits inside
`*.dmg.aea`, which is AEA-encrypted. iPadOS-versus-iOS model differences
therefore cannot be read offline; they have to come from a device.

The macOS `UniversalMac_*.ipsw` is the exception: it carries the ANE firmware of
every generation in one file, which is what made the firmware matrix possible.

## 12. A ZIP listing needs ZIP64 and a working TLS stack

`scripts/ipsw_listing.py` reads an 11–25 GB image over HTTP range requests. Two
things were learned the hard way: the largest images put the central directory
behind the ZIP64 extra field, where only the fields masked with `0xFFFFFFFF` are
widened, in a fixed order; and the system Python on the machines used here has
no usable CA bundle for `updates.cdn-apple.com`, so `curl` is the transport.
`zlib.decompress(payload, -zlib.MAX_WBITS)` is correct for a stored-then-deflated
member read through a range request; `decompressobj` returns silently truncated
data instead of raising.
