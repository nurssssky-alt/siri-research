"""Unit tests for the inventory and analysis scripts.

These tests do not need macOS: they run on Linux CI as well, using small
synthetic inventories. Anything that requires a real device belongs in the
macOS probe workflows instead.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

import analyze_inventory  # noqa: E402
import compare_models  # noqa: E402
import sanitize_results  # noqa: E402

TSV_HEADER = "kind\tpath\tsize_kib\tfile_count\tarch_variants\tmtime_iso\n"


def write(path: str, text: str) -> str:
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


class InventoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="siriai-tests-")

    def inventory(self, rows: list[tuple[str, str, int, str]]) -> str:
        lines = [TSV_HEADER]
        for kind, path, size, variants in rows:
            lines.append("%s\t%s\t%d\t2\t%s\t2026-01-01T00:00:00Z\n"
                         % (kind, path, size, variants))
        return write(os.path.join(self.tmp, "inventory.tsv"), "".join(lines))

    def test_read_tsv_roundtrip(self) -> None:
        path = self.inventory([("mlmodelc", "/x/U2Head.mlmodelc", 12, "H13,H13G")])
        rows = analyze_inventory.read_tsv(path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["kind"], "mlmodelc")
        self.assertEqual(rows[0]["arch_variants"], "H13,H13G")

    def test_summary_counts_architectures(self) -> None:
        path = self.inventory([
            ("mlmodelc", "/x/U2Head.mlmodelc", 100, "H13,H13G,universal"),
            ("mlmodelc", "/x/megatron_8bit_compressed_v1.mlmodelc", 200, ""),
            ("e5", "/x/model.bundle/universal.e5", 50, "universal"),
        ])
        summary = analyze_inventory.summarize(analyze_inventory.read_tsv(path), None)
        self.assertEqual(summary["counts_by_kind"]["mlmodelc"], 2)
        self.assertEqual(summary["arch_variant_histogram"]["H13"], 1)
        self.assertEqual(summary["arch_variant_histogram"]["H13G"], 1)
        self.assertIn("universal", summary["arch_variants_present"])
        self.assertEqual(summary["apple_intelligence_payload_count"], 0)

    def test_apple_intelligence_hits_are_reported(self) -> None:
        path = self.inventory([
            ("bundle", "/x/nlrouter.base/model.bundle", 10, "H13"),
            ("mlmodelc", "/x/U2Head.mlmodelc", 10, ""),
        ])
        summary = analyze_inventory.summarize(analyze_inventory.read_tsv(path), None)
        self.assertEqual(summary["apple_intelligence_payload_count"], 1)
        self.assertIn("nlrouter", summary["apple_intelligence_payload_hits"][0]["path"])

    def test_markdown_render_is_stable(self) -> None:
        path = self.inventory([("mlmodelc", "/x/U2Head.mlmodelc", 10, "H13")])
        summary = analyze_inventory.summarize(analyze_inventory.read_tsv(path), None)
        text = analyze_inventory.render_markdown(summary, "Title")
        self.assertIn("# Title", text)
        self.assertIn("`mlmodelc`", text)


class ArchDetectionTests(unittest.TestCase):
    def test_container_names_the_chip(self) -> None:
        import inspect_metadata

        self.assertEqual(inspect_metadata.path_arch_variant("/x/MLModels/CVM-H13"), "H13")
        self.assertEqual(inspect_metadata.path_arch_variant("/x/H17.bundle/"), "H17")
        self.assertEqual(inspect_metadata.path_arch_variant("/x/model.H14.espresso.hwx"), "H14")
        self.assertIsNone(inspect_metadata.path_arch_variant("/x/U2Head.mlmodelc"))

    def test_summary_counts_container_level_chip(self) -> None:
        tmp = tempfile.mkdtemp(prefix="siriai-arch-")
        inventory = os.path.join(tmp, "inv.tsv")
        write(inventory, TSV_HEADER
              + "other\t/x/MLModels/CVM-H13\t10\t3\t\tnow\n")
        metadata = {"entries": [{"path": "/x/MLModels/CVM-H13", "arch_variant": "H13"}]}
        summary = analyze_inventory.summarize(
            analyze_inventory.read_tsv(inventory), metadata)
        self.assertEqual(summary["arch_variant_histogram"].get("H13"), 1)


class CompareTests(unittest.TestCase):
    def test_normalise_key_ignores_machine_prefix(self) -> None:
        left = compare_models.normalise_key("/System/Library/A/Foo.framework/Bar.mlmodelc")
        right = compare_models.normalise_key("/other/A/Foo.framework/Bar.mlmodelc")
        self.assertEqual(left, right)

    def test_normalise_key_drops_hash_directories(self) -> None:
        left = compare_models.normalise_key(
            "/System/Library/AssetsV2/abc/purpose_auto/" + "a" * 40 + ".asset/AssetData/x")
        self.assertNotIn("a" * 40, left)

    def test_variant_difference_is_reported(self) -> None:
        baseline = {"U2Head.mlmodelc": {"path": "a/U2Head.mlmodelc",
                                        "arch_variants": [{"variant": "H13"}]}}
        candidate = {"U2Head.mlmodelc": {"path": "b/U2Head.mlmodelc",
                                         "arch_variants": [{"variant": "H13"},
                                                           {"variant": "H13G"}]}}
        result = compare_models.compare(baseline, candidate)
        self.assertEqual(result["variant_change_count"], 1)
        change = result["variant_changes"][0]
        self.assertEqual(change["added"], ["H13G"])
        self.assertEqual(change["removed"], [])

    def test_a14_readiness_marks_missing_variants(self) -> None:
        candidate = {"nlrouter.base": {"path": "nlrouter.base",
                                       "arch_variants": [{"variant": "H17"}]}}
        result = compare_models.compare({}, candidate)
        entry = result["a14_readiness"]["nlrouter.base"]
        self.assertIn("H13", entry["missing_expected"])
        self.assertIn("H13G", entry["missing_expected"])
        self.assertEqual(entry["usable_on_a14"], "unknown")


class SanitizeTests(unittest.TestCase):
    def test_hostname_and_user_are_removed(self) -> None:
        text = "hostname: testers-macbook\nhome: /Users/testers/Models\n"
        cleaned, counts = sanitize_results.sanitize_text(text, "testers-macbook", "testers")
        self.assertNotIn("testers-macbook", cleaned)
        self.assertNotIn("/Users/testers", cleaned)
        self.assertGreater(sum(counts.values()), 1)

    def test_serial_and_ecid_are_redacted(self) -> None:
        text = "serial: C02ABCDEFGHI\necid: 1234567890123\n"
        cleaned, counts = sanitize_results.sanitize_text(text, None, None)
        self.assertNotIn("C02ABCDEFGHI", cleaned)
        self.assertNotIn("1234567890123", cleaned)
        self.assertIn("serial", counts)
        self.assertIn("ecid", counts)

    def test_asset_content_hash_is_kept(self) -> None:
        # A MobileAsset directory name is a 40-char content hash, not a device
        # identifier, and it is useful evidence.
        text = "/System/Library/AssetsV2/x/purpose_auto/" + "a" * 40 + ".asset/AssetData\n"
        cleaned, _counts = sanitize_results.sanitize_text(text, None, None)
        self.assertIn("a" * 40, cleaned)

    def test_json_document_is_sanitized(self) -> None:
        document = {"hostname": "mac-1", "nested": [{"user": "alice"}]}
        counts: dict = {}
        cleaned = sanitize_results.sanitize_document(document, None, None, counts)
        self.assertEqual(cleaned["hostname"], "<redacted>")
        self.assertEqual(cleaned["nested"][0]["user"], "<redacted>")
        self.assertGreater(sum(counts.values()), 1)


class ScriptSmokeTests(unittest.TestCase):
    def test_analyze_inventory_cli(self) -> None:
        tmp = tempfile.mkdtemp(prefix="siriai-cli-")
        inventory = write(os.path.join(tmp, "inv.tsv"),
                          TSV_HEADER + "mlmodelc\t/x/A.mlmodelc\t5\t1\tH13\tnow\n")
        output = os.path.join(tmp, "summary.json")
        proc = subprocess.run([sys.executable, os.path.join(SCRIPTS, "analyze_inventory.py"),
                               inventory, "-o", output],
                              capture_output=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode())
        with open(output, encoding="utf-8") as fh:
            summary = json.load(fh)
        self.assertEqual(summary["inventory_rows"], 1)

    def test_compare_models_cli(self) -> None:
        tmp = tempfile.mkdtemp(prefix="siriai-cli-")
        base = write(os.path.join(tmp, "base.json"), json.dumps(
            {"entries": [{"path": "/System/Library/X/U2Head.mlmodelc", "arch_variants": [{"variant": "H13"}]}]}))
        cand = write(os.path.join(tmp, "cand.json"), json.dumps(
            {"entries": [{"path": "/other/X/U2Head.mlmodelc", "arch_variants": [{"variant": "H13G"}]}]}))
        output = os.path.join(tmp, "cmp.json")
        proc = subprocess.run([sys.executable, os.path.join(SCRIPTS, "compare_models.py"),
                               base, cand, "-o", output],
                              capture_output=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode())
        with open(output, encoding="utf-8") as fh:
            result = json.load(fh)
        self.assertEqual(result["variant_change_count"], 1)


if __name__ == "__main__":
    unittest.main()


class SpecializationTests(unittest.TestCase):
    """The per-chip bundle inspector works on synthetic trees only."""

    def setUp(self) -> None:
        import inspect_specialization

        self.module = inspect_specialization
        self.root = tempfile.mkdtemp(prefix="siriai-spec-")
        self.container = os.path.join(self.root, "Foo.mlmodelc")
        self.spec = os.path.join(self.container, "model.specialization.bundle")
        # Bodies are large and nearly identical: same-family bundles differ in
        # a couple of bytes, exactly as the shipping artifacts do.
        for platform, tail in (("H13", b"\x01\x02"), ("H13G", b"\x01\x03"),
                               ("jit", b"\x01\x04")):
            bundle = os.path.join(self.spec, "%s.bundle" % platform)
            os.makedirs(os.path.join(bundle, "main_ane"))
            body = (b"\xce\xfa\xef\xbe\x80\x00\x00\x00" + b"\x04\x00\x00\x00"
                    + b"\x00" * 4088 + tail)
            with open(os.path.join(bundle, "main_ane", "model.hwx"), "wb") as fh:
                fh.write(body)
            with open(os.path.join(bundle, "%s.e5" % platform), "wb") as fh:
                fh.write(b"padding\x00espressoc_host -i model.mil -o out"
                         b" --e5-platforms H13,H13G,jit --e5-compute-units cpu,ane\x00"
                         b"false\x00on-device-compilation\x003525.1.1\x00espressoc-version\x00")

    def test_container_is_described(self) -> None:
        document = self.module.inspect_container(self.container)
        self.assertTrue(document["specialization_bundle"])
        self.assertEqual(document["platforms"], ["H13", "H13G", "jit"])

    def test_layout_dword_is_read_from_the_graph(self) -> None:
        document = self.module.inspect_container(self.container)
        for variant in document["variants"]:
            self.assertEqual(variant["graph_header"]["layout_dword"], 4)
            self.assertEqual(variant["graph_header"]["magic_hex"], "cefaefbe")

    def test_build_command_yields_the_target_platforms(self) -> None:
        path = os.path.join(self.spec, "H13.bundle", "H13.e5")
        info = self.module.build_info(path)
        self.assertEqual(info["e5_platforms"], ["H13", "H13G", "jit"])
        self.assertEqual(info["e5_compute_units"], ["cpu", "ane"])
        self.assertIs(info["on_device_compilation"], False)
        self.assertEqual(info["espressoc_version"], "3525.1.1")

    def test_same_family_payloads_are_reported_as_nearly_equal(self) -> None:
        rows = self.module.diff_platforms(self.container)
        pair = {(row["left"], row["right"]): row for row in rows}
        close = pair[("H13", "H13G")]
        self.assertGreater(close["differing_bytes"], 0)
        self.assertLess(close["differing_percent"], 1.0)
        self.assertEqual(close["payload"], "main_ane/model.hwx")

    def test_markdown_is_generated(self) -> None:
        rows = self.module.diff_platforms(self.container)
        text = self.module.render_diff_markdown(rows, "Diff")
        self.assertIn("# Diff", text)
        self.assertIn("`main_ane/model.hwx`", text)

    def test_descriptor_names_the_soc(self) -> None:
        # The last words of an .e5 identify the SoC: 0x8101 = t8101 = A14,
        # 0x8103 = t8103 = M1.
        path = os.path.join(self.root, "soc.e5")
        with open(path, "wb") as fh:
            fh.write(b"padding\x00" + b"\x00" * 8
                     + b"\x0c\x00\x00\x00\xe5\xe4\x02\x00\x03\x81\x00\x00\x00\x00\x00\x00")
        info = self.module.build_info(path)
        self.assertEqual(info["soc_id"], "0x8103")
        self.assertEqual(info["soc_name"], "t8103")


class VariantFromFileNameTests(unittest.TestCase):
    def test_split_weight_file_names_are_counted(self) -> None:
        tmp = tempfile.mkdtemp(prefix="siriai-variant-")
        inventory = os.path.join(tmp, "inv.tsv")
        write(inventory, TSV_HEADER
              + "hwx-weight-file\t/L/F.framework/M/net.H13.espresso.hwx\t10\t1\t\tnow\n"
              + "hwx-weight-file\t/L/F.framework/M/net.H17.espresso.hwx\t10\t1\t\tnow\n")
        rows = analyze_inventory.read_tsv(inventory)
        variants = analyze_inventory.gather_variants(rows, None)
        found = set()
        for names in variants.values():
            found.update(names)
        self.assertIn("H13", found)
        self.assertIn("H17", found)
