# ANE coprocessor firmware: the one component measured on both chips

The shipped model containers never hold an `H13` and an `H13G` payload side by
side, which is why the same-family figure in
[`SPECIALIZATION.md`](SPECIALIZATION.md) had to be extrapolated. There is one
Apple-signed artefact that *is* available for both chips and can be compared
without hardware: the ANE coprocessor firmware that every restore image
carries in `Firmware/ane/*.im4p`.

This page records what that comparison shows, how to repeat it, and where it
stops being relevant.

## Why this artefact matters

The firmware is the fixed-function part of the ANE: the block that accepts the
compiled program and runs it. If the A14 image and the M1 image carry the same
code, then the two ANEs execute the same instruction set, and any difference
between an `H13` and an `H13G` program has to be in the *program*, not in the
silicon's understanding of it. Conversely, if the two firmwares were unrelated,
the "same family" claim would be suspect regardless of what the compiler table
says.

## How it was read without downloading 11 GB

`scripts/ipsw_listing.py` reads the ZIP central directory of a restore image
over HTTP range requests, then extracts single members. Nothing but the member
is transferred.

```sh
python3 scripts/ipsw_listing.py <ipsw-url> --match "Firmware/ane/" --show 40
python3 scripts/ipsw_listing.py <ipsw-url> \
    --match "Firmware/ane/h13_ane_fw_styx_d5x.im4p" \
    --extract -o /tmp/ane/a14_ios.im4p
```

`curl` is the transport, deliberately: the system Python on the machines used
here has no usable CA bundle and its TLS handshake to `updates.cdn-apple.com`
times out, while `curl` does not. The ZIP64 extra field is handled because the
larger images use it.

## What a restore image actually exposes

An iOS or iPadOS restore image stores its system volume as `.dmg.aea`. Those
files are AEA-encrypted, so nothing inside the OS itself — no
`ModelCatalog.framework`, no `dyld` cache, no MobileAsset catalogue — can be
read out of the image. `Firmware/` is plain and is the only part available
offline.

The macOS `UniversalMac_*.ipsw` is the exception worth knowing about: it is a
superset that ships the ANE firmware of **every** generation in one file —
`h13`, `h14`, `h15`, `h16`, `h17`, `h18`, plus the `t600x`, `t602x`, `t603x`
and `t604x` families. One download covers the whole ladder, which is why the
matrix below could be built at all.

## Samples

Sizes are exact; hashes are truncated to 16 hex digits here and are written in
full by the tool.

| label | device / image | platform | file | bytes | sha256 |
| --- | --- | --- | --- | --- | --- |
| a14_ios | iPhone 12 Pro (`iPhone13,3`) | `t8101` | `h13_ane_fw_styx_d5x.im4p` | 5,079,065 | `a35481ac0e1c3243…` |
| a14_ipados | iPad Air 4 (`iPad13,1`) | `t8101` | `h13_ane_fw_styx_j30x.im4p` | 5,079,065 | `aaf29cf0f6590a71…` |
| m1_ipados | iPad Pro 12.9" 5th gen (`iPad13,8`) | `t8103` | `h13_ane_fw_styx_j5x.im4p` | 5,079,065 | `cab5b9ba8e85ce28…` |
| m1_macos | `UniversalMac_27.2.1_26B131` | `t8103` | `h13_ane_fw_styx_j5x.im4p` | 5,079,065 | `0c6398b5db859065…` |
| a15_ios | iPhone 13 Pro (`iPhone14,2`) | `t8110` | `h14_ane_fw_bia_d6x.im4p` | 1,654,809 | `095b74d8b2973601…` |
| m2_ipados | iPad Pro 11" 4th gen (`iPad14,3`) | `t8112` | `h14_ane_fw_bia_j6x.im4p` | 1,654,809 | `5a87afa2946fc170…` |
| m2_macos | `UniversalMac_27.2.1_26B131` | `t8112` | `h14_ane_fw_bia_j4xx.im4p` | 1,654,809 | `e3a8862e3fee21f2…` |
| h15_macos | same image | not established | `h15_ane_fw_themis_j51y.im4p` | 1,589,273 | `9aa341e40d0facc0…` |
| h16_macos | same image | not established | `h16_ane_fw_leto_j7x.im4p` | 1,540,121 | `596310901bba10e1…` |
| h17_macos | same image | not established | `h17_ane_fw_theia_d9x.im4p` | — | `ec4132ad05e1080b…` |
| h18_macos | same image | not established | `h18_ane0_fw_kirkland_j8xx.im4p` | 1,556,505 | — |
| h13_jade | same image | `t6000` | `t600x_ane0_fw_eos_jc3x.im4p` | 5,177,369 | — |

The file names carry a codename per generation — `styx`, `bia`, `themis`,
`leto`, `theia`, `kirkland` — and a suffix that changes with the SoC variant:
`d5x` on the phone, `j5x` on the M1, `j30x` on the iPad Air 4, `j4xx`/`j6x` on
M2. For the first two generations the mapping is checked; for the later rows
the generation is read from the file name and the pairing with a marketing chip
is **not** established here, so they are labelled `h15`…`h18` rather than by
product name.

## Results

Byte difference counts over the whole file, same-size pairs only:

| pair | differing bytes | share |
| --- | --- | --- |
| a14_ios vs m1_ipados (`t8101` vs `t8103`) | **38** | 0.0007 % |
| a15_ios vs m2_ipados (`t8110` vs `t8112`) | **39** | 0.0024 % |
| a14_ipados vs m1_ipados (same OS family) | 85 | 0.0017 % |
| a14_ios vs a14_ipados (same chip, other OS) | 86 | 0.0017 % |
| m1_ipados vs m1_macos (same chip, same tag `j5x`) | 69,432 | 1.3670 % |
| a14_ios vs m1_macos | 69,431 | 1.3670 % |
| a14_ios vs t600x_jade (same family `H13`) | size differs | — |
| a14_ios vs h14 / h15 / h16 / h17 firmware | 85.76 / 86.91 / 88.03 / 88.04 % of the longer file | — |

Read it as three separate statements, in decreasing strength:

1. **The A14 and the M1 run the same ANE firmware.** 38 differing bytes out of
   5,079,065, and every one of them is metadata: two 16-byte UUIDs, the build
   timestamp inside the banner, the `__d5x__`/`__j5x__` tag, and the rtbuddy
   build time. The A15/M2 pair behaves the same way (39 bytes). This is a
   measurement across chips, in one family, in the same OS family, on
   Apple-signed binaries.
2. **The two OS families differ more than the two chips do.** The M1 iPadOS and
   M1 macOS firmwares carry the same `__j5x__` tag and the same length, yet
   differ in 1.37 % of their bytes — 69,432 bytes, clustered in the text
   segment rather than scattered over the link metadata. Phone-versus-tablet is not that difference: iOS and
   iPadOS stay inside 38–86 bytes. So "the phone build and the tablet build"
   are not the axis to worry about; "macOS versus embedded" is.
3. **Different families are different programs.** 85–88 % of the bytes differ
   between `H13` and each later generation, and the `t600x` chip in family
   `H13` is a different size entirely (5,177,369 against 5,079,065). Family
   membership is a statement about the instruction set, not about identical
   binaries.

The third row of the table is the one that would have been most useful to have
before: `t600x` belongs to family `H13` in the compiler table and still carries
a different firmware. "Same family" therefore does not mean "same firmware
build", and the specialization story cannot be reduced to it.

## The 38 bytes in full

`python3 scripts/ane_firmware_diff.py /tmp/ane/a14_ios.im4p /tmp/ane/m1_ipados.im4p`
prints each range with the hex before and after, attributes it to a Mach-O load
command when it lands inside one, and names the printable string it falls in:

| offset | bytes | what it is |
| --- | --- | --- |
| `0x0009f1` | 16 | `LC_UUID` payload of the outer Mach-O |
| `0x00822d` | 16 | the `uuid` blob embedded in the ANE text section |
| `0x0ce84b`, `0x0ce84d`, `0x0ce852` | 1 each | the banner: `22:46:50` → `22:48:03`, `__d5x__` → `__j5x__` |
| `0x0cec50` | 1 | the rtbuddy build time in the banner |

The banner of both files reads `…adc\0release\0Oct  7 2026\022:46:50\0__d5x__\010.101`,
with `iPhone OS 27.2` and `clang/clang` nearby: same build date, same firmware
version `10.101`, different link timestamp. There is no code difference to find.

## Reproducing the matrix

```sh
mkdir -p /tmp/ane
python3 scripts/ipsw_listing.py <ipados-m1-url> --match "Firmware/ane/h13_ane_fw_styx_j5x.im4p" \
    --extract -o /tmp/ane/m1_ipados.im4p
# ... one extraction per row, then:

cat > /tmp/ane/manifest.json <<'JSON'
{"samples": [
  {"label": "a14_ios",    "file": "/tmp/ane/a14_ios.im4p",    "soc": "t8101", "platform": "H13",  "os": "iOS 27",     "device": "iPhone 12 Pro"},
  {"label": "m1_ipados",  "file": "/tmp/ane/m1_ipados.im4p",  "soc": "t8103", "platform": "H13G", "os": "iPadOS 27",  "device": "iPad Pro M1"}
]}
JSON

python3 scripts/ane_firmware_matrix.py /tmp/ane/manifest.json \
    --json results/firmware/matrix.json --markdown results/firmware/matrix.md
```

`scripts/ane_firmware_matrix.py` compares every pair whose payload sizes match,
so the cross-family rows report "size differs" instead of a meaningless
percentage.

## Limits

* **Firmware is the coprocessor, not the compiler.** Equal firmware says the
  instruction set is shared; it says nothing about whether Apple's compiler
  emits the same program for both platforms. That is
  [`PLATFORMS.md`](PLATFORMS.md), experiment 2, and it needs an ANE.
* **The OS volume is not readable offline.** iPadOS-versus-iOS differences in
  `ModelCatalog`, MobileAsset metadata and the shipped `.e5` bundles cannot be
  measured from the image because they are AEA-encrypted. They have to come
  from a device, which is what [`CROSS_DEVICE.md`](CROSS_DEVICE.md) is for.
* **The comparison is byte equality, not disassembly.** No ANE instruction set
  is documented publicly, so "same code" means "same bytes except the link
  metadata", which is the strongest statement the artefact supports.
