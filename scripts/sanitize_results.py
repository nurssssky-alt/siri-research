#!/usr/bin/env python3
"""Strip personal and machine-identifying data from collected artefacts.

Everything under ``results/`` is uploaded as a public build artefact, so the
files must not contain a hostname, user name, hardware serial, ECID, UDID,
Apple ID or e-mail address. The script rewrites text artefacts in place and is
deliberately conservative: it replaces matches instead of deleting lines, so
the surrounding evidence survives.

Usage:
    sanitize_results.py results/ [--report results/sanitization.txt]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Dict, List, Tuple

TEXT_SUFFIXES = {".json", ".md", ".txt", ".tsv", ".log", ".plist", ".csv", ".yaml", ".yml"}

# A serial number is 10-12 upper-case alphanumerics; a UDID is 40 hex chars;
# an ECID is a long decimal. These patterns are only replaced when the key name
# or a nearby label makes the meaning explicit, plus a few unambiguous shapes.
PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    # A UDID is 40 hex characters, but so is a MobileAsset content hash, which
    # is useful evidence. Only redact it when a label says what it is.
    ("udid", re.compile(r"(?i)\b(udid|unique_device_id)[\"'=:\s]+([0-9a-f-]{24,45})\b")),
    ("uuid", re.compile(r"\b[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-"
                        r"[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}\b")),
    ("serial", re.compile(r"(?i)\b(serial(number)?|serial_number)[\"'=:\s]+([A-Z0-9]{8,14})\b")),
    ("ecid", re.compile(r"(?i)\b(ecid|chip_id|unique_chip_id)[\"'=:\s]+([0-9]{6,20})\b")),
    ("appleid", re.compile(r"(?i)\b(apple[ _-]?id|dsid)[\"'=:\s]+([A-Za-z0-9@._-]{4,64})")),
    ("token", re.compile(r"(?i)\b(token|secret|password|api[_-]?key)[\"'=:\s]+([A-Za-z0-9._\-]{12,})")),
]

HOST_KEYS = {"hostname", "host_name", "local_hostname", "computername",
             "computer_name", "user", "username", "login", "account"}

REDACTION = "<redacted>"


def sanitize_text(text: str, hostname: str | None, username: str | None
                  ) -> Tuple[str, Dict[str, int]]:
    counts: Dict[str, int] = {}

    def bump(name: str) -> None:
        counts[name] = counts.get(name, 0) + 1

    if hostname and len(hostname) >= 3:
        for variant in {hostname, hostname.split(".")[0] + ".local", hostname + ".local"}:
            if variant in text:
                text = text.replace(variant, "<host>")
                bump("hostname")
    if username and len(username) >= 3:
        private = "/Users/%s" % username
        if private in text:
            text = text.replace(private, "/Users/<user>")
            bump("home-path")

    for name, pattern in PATTERNS:
        def repl(match: re.Match, name: str = name) -> str:
            bump(name)
            if name in {"serial", "ecid", "appleid", "token"} and match.lastindex:
                return "%s: %s" % (match.group(1), REDACTION)
            return REDACTION
        text = pattern.sub(repl, text)

    # JSON/TSV/YAML keys whose value is identifying regardless of shape.
    for key in HOST_KEYS:
        text = re.sub(r'(?im)^(\s*"?%s"?\s*[:=]\s*)("[^"]*"|\S+)' % re.escape(key),
                      lambda m: m.group(1) + REDACTION, text)
    return text, counts


def sanitize_document(document: object, hostname: str | None, username: str | None,
                      counts: Dict[str, int]) -> object:
    if isinstance(document, dict):
        result = {}
        for key, value in document.items():
            if isinstance(value, str) and key.lower() in HOST_KEYS:
                counts["field:%s" % key.lower()] = counts.get("field:%s" % key.lower(), 0) + 1
                result[key] = REDACTION
                continue
            result[key] = sanitize_document(value, hostname, username, counts)
        return result
    if isinstance(document, list):
        return [sanitize_document(item, hostname, username, counts) for item in document]
    if isinstance(document, str):
        cleaned, extra = sanitize_text(document, hostname, username)
        for key, value in extra.items():
            counts[key] = counts.get(key, 0) + value
        return cleaned
    return document


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", help="directory to sanitize in place")
    parser.add_argument("--report", help="write a summary of redactions here")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    hostname = os.environ.get("HOSTNAME") or os.uname().nodename
    username = os.environ.get("USER") or os.environ.get("LOGNAME")

    totals: Dict[str, int] = {}
    touched = 0
    for base, _dirs, files in os.walk(args.root):
        for filename in files:
            path = os.path.join(base, filename)
            suffix = os.path.splitext(filename)[1].lower()
            if suffix not in TEXT_SUFFIXES:
                continue
            try:
                with open(path, encoding="utf-8") as fh:
                    original = fh.read()
            except (OSError, UnicodeDecodeError):
                continue

            counts: Dict[str, int] = {}
            if suffix == ".json":
                try:
                    document = json.loads(original)
                    document = sanitize_document(document, hostname, username, counts)
                    updated = json.dumps(document, indent=2) + "\n"
                except (json.JSONDecodeError, TypeError):
                    updated, counts = sanitize_text(original, hostname, username)
            else:
                updated, counts = sanitize_text(original, hostname, username)

            if updated != original:
                touched += 1
                if not args.dry_run:
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(updated)
                for key, value in counts.items():
                    totals[key] = totals.get(key, 0) + value
                print("sanitized %s (%s)" % (path, counts))

    summary = {"files_changed": touched, "redactions": totals, "dry_run": args.dry_run}
    if args.report:
        os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, indent=2)
            fh.write("\n")
    print("sanitize: %d files, %d redactions" % (touched, sum(totals.values())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
