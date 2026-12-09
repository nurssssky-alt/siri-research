#!/usr/bin/env python3
"""List the file names inside a remote IPSW without downloading it.

An IPSW is a ZIP archive, so its central directory can be read with HTTP range
requests. Only names and sizes are read: no member is extracted and no model
bytes are downloaded.

The transport is `curl`, because the system Python ships without a CA bundle
here and its TLS handshake to `updates.cdn-apple.com` times out.
"""

import argparse
import json
import struct
import subprocess
import sys

EOCD_SIG = b"PK\x05\x06"
ZIP64_LOCATOR_SIG = b"PK\x06\x07"
ZIP64_EOCD_SIG = b"PK\x06\x06"
CENTRAL_SIG = b"PK\x01\x02"


def curl_range(url, start, end, retries=3):
    """Return the bytes in [start, end], retrying a flaky CDN."""
    for attempt in range(retries):
        result = subprocess.run(
            ["curl", "-sS", "--max-time", "180", "--retry", "2",
             "-r", f"{start}-{end}", url],
            capture_output=True)
        if result.returncode == 0 and result.stdout:
            return result.stdout
        if attempt == retries - 1:
            raise RuntimeError(
                f"range {start}-{end} failed: {result.returncode} "
                f"{result.stderr.decode(errors='replace').strip()}")
    raise AssertionError("unreachable")


def total_size(url):
    result = subprocess.run(
        ["curl", "-sS", "--max-time", "60", "--retry", "2", "-r", "0-0",
         "-D", "-", "-o", "/dev/null", url],
        capture_output=True, text=True)
    for line in result.stdout.splitlines():
        if line.lower().startswith("content-range"):
            return int(line.split("/")[-1].strip())
    raise RuntimeError(f"no Content-Range in the reply to a range request "
                       f"(curl exit {result.returncode})")


class RemoteZip:
    def __init__(self, url, tail_size=1 << 20):
        self.url = url
        self.total = total_size(url)
        self.tail_base = max(0, self.total - tail_size)
        self.tail = curl_range(url, self.tail_base, self.total - 1)

    def read(self, offset, length):
        start = offset - self.tail_base
        if 0 <= start and start + length <= len(self.tail):
            return self.tail[start:start + length]
        return curl_range(self.url, offset, offset + length - 1)

    def central_directory(self):
        index = self.tail.rfind(EOCD_SIG)
        if index < 0:
            raise RuntimeError("no end-of-central-directory record in the tail")
        (_, _, _, _, count, cd_size, cd_offset, _) = struct.unpack(
            "<4s4H2LH", self.tail[index:index + 22])

        locator = self.tail.rfind(ZIP64_LOCATOR_SIG)
        if locator >= 0:
            (_, _, zip64_offset, _) = struct.unpack(
                "<4sLQL", self.tail[locator:locator + 20])
            record = self.read(zip64_offset, 56)
            if record[0:4] != ZIP64_EOCD_SIG:
                raise RuntimeError("zip64 end-of-central-directory not found")
            (_, _, _, _, _, _, _, count, cd_size,
             cd_offset) = struct.unpack("<4sQ2H2L4Q", record[:56])
        return self.read(cd_offset, cd_size), count


ZIP64_EXTRA = 0x0001


def central_entries(archive):
    """Yield one dict per central directory record, with zip64 fields resolved."""
    data, declared = archive.central_directory()
    index = 0
    while index + 46 <= len(data) and data[index:index + 4] == CENTRAL_SIG:
        (method,) = struct.unpack("<H", data[index + 10:index + 12])
        compressed, uncompressed = struct.unpack("<2L", data[index + 20:index + 28])
        name_len, extra_len, comment_len = struct.unpack(
            "<3H", data[index + 28:index + 34])
        (offset,) = struct.unpack("<L", data[index + 42:index + 46])
        name = data[index + 46:index + 46 + name_len].decode("utf-8", "replace")

        extra = data[index + 46 + name_len:index + 46 + name_len + extra_len]
        position = 0
        while position + 4 <= len(extra):
            tag, size = struct.unpack("<2H", extra[position:position + 4])
            body = extra[position + 4:position + 4 + size]
            if tag == ZIP64_EXTRA:
                # The extra field carries only the fields that were masked with
                # 0xffffffff, in the fixed order below.
                cursor = 0
                for field in ("uncompressed", "compressed", "offset"):
                    masked = (uncompressed, compressed, offset)[
                        ("uncompressed", "compressed", "offset").index(field)]
                    if masked != 0xFFFFFFFF:
                        continue
                    if cursor + 8 > len(body):
                        raise RuntimeError(f"{name}: truncated zip64 extra field")
                    value = struct.unpack("<Q", body[cursor:cursor + 8])[0]
                    cursor += 8
                    if field == "uncompressed":
                        uncompressed = value
                    elif field == "compressed":
                        compressed = value
                    else:
                        offset = value
            position += 4 + size

        yield {"name": name, "size": uncompressed or compressed, "method": method,
               "compressed_size": compressed, "offset": offset}
        index += 46 + name_len + extra_len + comment_len
    yield {"declared_entries": declared}


def entries(url):
    archive = RemoteZip(url)
    found = []
    declared = None
    for record in central_entries(archive):
        if "declared_entries" in record:
            declared = record["declared_entries"]
            continue
        found.append({"name": record["name"], "size": record["size"]})
    return {"url": url, "total_bytes": archive.total,
            "declared_entries": declared, "entries": found}


def extract_member(url, wanted, destination):
    """Write one archive member to `destination` and report its hashes."""
    import hashlib
    import zlib

    archive = RemoteZip(url)
    match = None
    for record in central_entries(archive):
        if "declared_entries" in record:
            break
        if record["name"] == wanted:
            match = record
            break
    if match is None:
        raise RuntimeError(f"{wanted} is not in the archive")

    header = archive.read(match["offset"], 30)
    if header[0:4] != b"PK\x03\x04":
        raise RuntimeError("bad local file header")
    name_len, extra_len = struct.unpack("<2H", header[26:30])
    data_start = match["offset"] + 30 + name_len + extra_len
    payload = archive.read(data_start, data_start + match["compressed_size"] - 1)

    if match["method"] == 0:
        body = payload
    elif match["method"] == 8:
        body = zlib.decompress(payload, -zlib.MAX_WBITS)
    else:
        raise RuntimeError(f"unsupported compression method {match['method']}")
    if len(body) != match["size"]:
        raise RuntimeError(f"{wanted}: inflated {len(body)} bytes, "
                           f"the archive declares {match['size']}")

    with open(destination, "wb") as handle:
        handle.write(body)
    return {"name": wanted, "method": match["method"],
            "stored_bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
            "head_hex": body[:32].hex()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("-o", "--output", help="write JSON here")
    parser.add_argument("--match", action="append", default=[],
                        help="only keep names containing one of these")
    parser.add_argument("--show", type=int, default=40)
    parser.add_argument("--extract", metavar="MEMBER",
                        help="download one archive member to the path in --output")
    args = parser.parse_args()

    if args.extract:
        info = extract_member(args.url, args.extract, args.output)
        print(json.dumps(info, indent=1))
        return

    result = entries(args.url)
    if args.match:
        needle = [m.lower() for m in args.match]
        result["entries"] = [e for e in result["entries"]
                             if any(n in e["name"].lower() for n in needle)]
        result["filtered"] = True
    print(f"{result['total_bytes']} bytes, {result['declared_entries']} entries, "
          f"{len(result['entries'])} kept")
    for entry in result["entries"][:args.show]:
        print(f"  {entry['size']:>12} {entry['name']}")
    if args.output:
        with open(args.output, "w") as handle:
            handle.write(json.dumps(result, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    sys.exit(main())
