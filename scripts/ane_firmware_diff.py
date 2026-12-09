#!/usr/bin/env python3
"""Compare the ANE coprocessor firmware that Apple ships inside official IPSWs.

Every IPSW (iOS, iPadOS, macOS) carries ``Firmware/ane/*_ane_fw_*.im4p``. The
file is an IM4P wrapper (``IM4P`` + type ``anef`` + version) around a 64-bit
Mach-O image. Comparing two of them answers a narrow but useful question:

    for the fixed-function part of the Neural Engine, is the code that ships
    for SoC A the same code that ships for SoC B?

The tool is read-only, works on files extracted from a restore image, and
prints both a summary and an attribution of every differing byte range to the
Mach-O load command (or the surrounding plain-text banner) that contains it.

Only sizes, hashes, offsets and the differing bytes are reported; the images
themselves are never copied into this repository.
"""

import argparse
import hashlib
import json
import re
import struct
import sys

MH_MAGIC_64 = b"\xcf\xfa\xed\xfe"
MH_CIGAM_64 = b"\xfe\xed\xfa\xcf"

# Load commands we care to name; everything else is reported as "other".
LOAD_COMMANDS = {
    0x1B: "LC_UUID",
    0x2: "LC_SYMTAB",
    0x19: "LC_SEGMENT_64",
    0x26: "LC_FUNCTION_STARTS",
    0x29: "LC_DATA_IN_CODE",
    0x2B: "LC_DYLIB_CODE_SIGN_DRS",
    0x1D: "LC_CODE_SIGNATURE",
    0x32: "LC_BUILD_VERSION",
    0x24: "LC_VERSION_MIN_MACOSX",
    0x25: "LC_VERSION_MIN_IPHONEOS",
    0x80000028: "LC_MAIN",
}


def uleb128(data, offset):
    """Read an unsigned LEB128 value, as used by the IM4P DER prefix."""
    result = 0
    shift = 0
    while offset < len(data):
        byte = data[offset]
        offset += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, offset
        shift += 7
    raise ValueError("truncated LEB128")


def parse_im4p(path):
    """Split an ``.im4p`` file into its IM4P fields and the Mach-O payload."""
    with open(path, "rb") as handle:
        raw = handle.read()
    marker = raw.find(b"IM4P")
    if marker < 0:
        raise ValueError(f"{path}: no IM4P marker")
    payload_offset = raw.find(MH_MAGIC_64, marker)
    if payload_offset < 0:
        raise ValueError(f"{path}: no 64-bit Mach-O payload")
    # The IM4P type string ("anef") and version ("1") sit right after the
    # marker; they are short ASCII runs that follow the DER tag 0x16 0x04.
    type_start = marker + 4 + 2
    type_end = type_start + raw[type_start - 1]
    version_start = type_end + 2
    version_end = version_start + raw[version_start - 1]
    return {
        "path": path,
        "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "im4p_type": raw[type_start:type_end].decode("ascii", "replace"),
        "im4p_version": raw[version_start:version_end].decode("ascii", "replace"),
        "payload_offset": payload_offset,
        "payload_size": len(raw) - payload_offset,
        "raw": raw,
        "payload": raw[payload_offset:],
    }


def parse_macho(payload, base_offset):
    """Walk the Mach-O load commands and return (command, file_offset, size)."""
    if len(payload) < 32:
        raise ValueError("payload shorter than a Mach-O header")
    magic = payload[:4]
    if magic == MH_CIGAM_64:
        endian = ">"
    elif magic == MH_MAGIC_64:
        endian = "<"
    else:
        raise ValueError("payload is not a 64-bit Mach-O image")
    ncmds, sizeofcmds = struct.unpack_from(endian + "II", payload, 16)
    commands = []
    cursor = 32
    for index in range(ncmds):
        if cursor + 8 > len(payload):
            break
        cmd, cmdsize = struct.unpack_from(endian + "II", payload, cursor)
        if cmdsize < 8:
            break
        commands.append({
            "index": index,
            "cmd": cmd,
            "name": LOAD_COMMANDS.get(cmd, f"load_command_0x{cmd:x}"),
            "offset": base_offset + cursor,
            "size": cmdsize,
            "end": base_offset + cursor + cmdsize,
        })
        cursor += cmdsize
    return {"endian": endian, "ncmds": ncmds, "sizeofcmds": sizeofcmds,
            "commands": commands, "end_of_commands": base_offset + 32 + sizeofcmds}


def printable_runs(data, base_offset=0, minimum=6):
    """Extract runs of printable ASCII, with file offsets."""
    runs = []
    for match in re.finditer(rb"[\x20-\x7e]{%d,}" % minimum, data):
        runs.append({"offset": base_offset + match.start(),
                     "text": match.group().decode("ascii")})
    return runs


def diff_ranges(left, right):
    """Return contiguous ranges where two byte strings differ."""
    ranges = []
    start = None
    for index in range(min(len(left), len(right))):
        if left[index] != right[index]:
            if start is None:
                start = index
            continue
        if start is not None:
            ranges.append([start, index - start])
            start = None
    if start is not None:
        ranges.append([start, min(len(left), len(right)) - start])
    if len(left) != len(right):
        ranges.append([min(len(left), len(right)), abs(len(left) - len(right))])
    return ranges


def attribute(ranges, macho, strings):
    """Name the load command or banner string that contains a byte range."""
    notes = []
    for offset, length in ranges:
        owners = [c["name"] for c in macho["commands"]
                  if c["offset"] <= offset < c["end"]]
        texts = [s for s in strings if s["offset"] <= offset < s["offset"] + len(s["text"])]
        notes.append({
            "offset": offset,
            "length": length,
            "load_commands": owners,
            "strings": [t["text"] for t in texts],
        })
    return notes


def compare(left_path, right_path, context=8, limit=64):
    left = parse_im4p(left_path)
    right = parse_im4p(right_path)
    left_macho = parse_macho(left["payload"], left["payload_offset"])
    right_macho = parse_macho(right["payload"], right["payload_offset"])
    left_strings = printable_runs(left["payload"], left["payload_offset"])
    right_strings = printable_runs(right["payload"], right["payload_offset"])

    ranges = diff_ranges(left["raw"], right["raw"])
    differing = sum(length for _, length in ranges)
    notes = attribute(ranges, left_macho, left_strings)
    for note, (offset, length) in zip(notes, ranges):
        # A 16-byte value preceded by the literal tag "uuid" is the ANE
        # bytecode stream's own identifier block, not a Mach-O load command.
        window = left["raw"][max(0, offset - 24):offset]
        if length == 16 and "LC_UUID" in note["load_commands"]:
            note["kind"] = "uuid"
        elif length == 16 and b"uuid" in window:
            note["kind"] = "uuid"
            if not note["load_commands"]:
                note["load_commands"] = ["uuid tag in __TEXT"]
        elif note["strings"]:
            note["kind"] = "banner"
        elif note["load_commands"]:
            note["kind"] = "load_command"
        else:
            note["kind"] = "unknown"
    for note, (offset, _length) in zip(notes, ranges):
        raw = left["raw"]
        note["before"] = raw[offset:offset + min(context, note["length"])].hex()
        raw_right = right["raw"]
        note["after"] = raw_right[offset:offset + min(context, note["length"])].hex()

    return {
        "left": {k: left[k] for k in ("path", "size", "sha256", "im4p_type",
                                      "im4p_version", "payload_offset", "payload_size")},
        "right": {k: right[k] for k in ("path", "size", "sha256", "im4p_type",
                                        "im4p_version", "payload_offset", "payload_size")},
        "same_length": left["size"] == right["size"],
        "differing_bytes": differing,
        "percent_differing": round(100.0 * differing / max(left["size"], 1), 6),
        "range_count": len(ranges),
        "range_kinds": sorted({note["kind"] for note in notes}),
        "ranges": notes[:limit],
        "ranges_truncated": len(ranges) > limit,
        "left_load_commands": left_macho["ncmds"],
        "right_load_commands": right_macho["ncmds"],
        "left_banner": banner(left_strings),
        "right_banner": banner(right_strings),
    }


def banner(strings, anchor="release", window=192):
    """Collect the build banner strings that sit around the anchor."""
    anchor_strings = [s for s in strings if anchor in s["text"]]
    if not anchor_strings:
        return []
    centre = anchor_strings[0]["offset"]
    picked = [s["text"] for s in strings
              if abs(s["offset"] - centre) <= window]
    return picked[:10]


def render_markdown(result):
    left = result["left"]
    right = result["right"]
    lines = [
        "| field | left | right |",
        "| --- | --- | --- |",
        f"| file | `{left['path'].split('/')[-1]}` | `{right['path'].split('/')[-1]}` |",
        f"| size | {left['size']} | {right['size']} |",
        f"| sha256 | `{left['sha256'][:16]}…` | `{right['sha256'][:16]}…` |",
        f"| im4p type | {left['im4p_type']} {left['im4p_version']} | "
        f"{right['im4p_type']} {right['im4p_version']} |",
        f"| differing bytes | {result['differing_bytes']} "
        f"({result['percent_differing']} %) | |",
        f"| differing ranges | {result['range_count']} | |",
    ]
    if result["ranges"]:
        lines += ["", "| offset | length | kind | load command | banner text | before → after |",
                  "| --- | --- | --- | --- | --- | --- |"]
        for note in result["ranges"]:
            commands = ", ".join(note["load_commands"]) or "—"
            texts = ", ".join(note["strings"]) or "—"
            lines.append(
                f"| `0x{note['offset']:06x}` | {note['length']} | {note['kind']} | "
                f"{commands} | {texts} | `{note['before']}` → `{note['after']}` |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("left", help="first .im4p file")
    parser.add_argument("right", help="second .im4p file")
    parser.add_argument("--json", metavar="PATH", help="write the full result as JSON")
    parser.add_argument("--markdown", metavar="PATH", help="write a Markdown table")
    parser.add_argument("--limit", type=int, default=64,
                        help="maximum differing ranges to report (default: 64)")
    args = parser.parse_args(argv)

    result = compare(args.left, args.right, limit=args.limit)
    print(f"{result['left']['size']} B vs {result['right']['size']} B, "
          f"{result['differing_bytes']} differing bytes "
          f"({result['percent_differing']} %), {result['range_count']} ranges")
    for note in result["ranges"]:
        print(f"  0x{note['offset']:06x} +{note['length']:<4} "
              f"{','.join(note['load_commands']) or '-':<12} {note['before']} -> {note['after']}")
    if args.json:
        with open(args.json, "w") as handle:
            json.dump({k: v for k, v in result.items()}, handle, indent=2)
            handle.write("\n")
    if args.markdown:
        with open(args.markdown, "w") as handle:
            handle.write(render_markdown(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
