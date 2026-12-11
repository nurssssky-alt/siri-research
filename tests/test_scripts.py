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
import ane_firmware_diff  # noqa: E402
import compare_device_reports  # noqa: E402
import validate_reports  # noqa: E402
import ane_firmware_matrix  # noqa: E402
import compare_models  # noqa: E402
import e5_ir_compare  # noqa: E402
import e5_platforms  # noqa: E402
import ipsw_listing  # noqa: E402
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

class PlatformTableTests(unittest.TestCase):
    """The Espresso platform dump is a flat cell stream; parse it faithfully."""

    DUMP = ("H13 | t8101 | sicily | H13P | H13C | t6001 | jadec | "
            "H13G | t8103 | tonga | H14G.N301 | t8112.N301 | H18 | t8150 | thera | "
            "M11 | t8310 | caicos | jit | universal\n")

    def test_platforms_keep_soc_and_codename(self) -> None:
        records = e5_platforms.parse_platforms(self.DUMP)
        by_name = {record["platform"]: record for record in records}
        self.assertEqual(by_name["H13"]["soc"], "t8101")
        self.assertEqual(by_name["H13"]["codename"], "sicily")
        self.assertEqual(by_name["H13G"]["soc"], "t8103")
        self.assertEqual(by_name["H13G"]["codename"], "tonga")
        self.assertEqual(by_name["H14G.N301"]["soc"], "t8112.N301")

    def test_variant_inherits_family_soc(self) -> None:
        records = e5_platforms.inherit_soc(e5_platforms.parse_platforms(self.DUMP))
        by_name = {record["platform"]: record for record in records}
        self.assertEqual(by_name["H13P"]["soc"], "t8101")
        self.assertTrue(by_name["H13P"]["soc_inherited"])
        self.assertFalse(by_name["H13"]["soc_inherited"])

    def test_family_drops_variant_suffix(self) -> None:
        self.assertEqual(e5_platforms.family_of("H13G"), "H13")
        self.assertEqual(e5_platforms.family_of("H13"), "H13")
        self.assertEqual(e5_platforms.family_of("H17.Exclave"), "H17")
        self.assertEqual(e5_platforms.family_of("M11"), "M11")

    def test_families_are_deduplicated_and_sorted(self) -> None:
        families = e5_platforms.parse_families(self.DUMP)
        self.assertEqual(families, ["H13", "H14", "H18", "M11"])


class IpwListingTests(unittest.TestCase):
    """The range-request reader parses a real central directory, no network."""

    def test_central_entries_match_zipfile(self) -> None:
        import zipfile

        tmp = tempfile.mkdtemp(prefix="siriai-zip-")
        path = os.path.join(tmp, "fake.ipsw")
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("Firmware/ane/one.im4p", b"payload-one" * 10)
            archive.writestr("Firmware/ane/two.im4p", b"payload-two" * 20)
        with open(path, "rb") as handle:
            blob = handle.read()

        class FakeArchive:
            """Enough of RemoteZip to feed the parser without a network."""

            def central_directory(self):
                start = blob.index(ipsw_listing.CENTRAL_SIG)
                end = blob.index(ipsw_listing.EOCD_SIG, start)
                declared = 2
                return blob[start:end], declared

        records = list(ipsw_listing.central_entries(FakeArchive()))
        found = [item for item in records if "name" in item]
        self.assertEqual(records[-1]["declared_entries"], 2)
        names = sorted(item["name"] for item in found)
        self.assertEqual(names, ["Firmware/ane/one.im4p", "Firmware/ane/two.im4p"])
        by_name = {item["name"]: item for item in found}
        self.assertEqual(by_name["Firmware/ane/one.im4p"]["size"], 110)
        self.assertEqual(by_name["Firmware/ane/one.im4p"]["method"], 8)


class IrCompareTests(unittest.TestCase):
    """Stage comparison normalises the target name out of the paths."""

    def test_platform_name_is_normalised(self) -> None:
        self.assertEqual(
            e5_ir_compare.normalise("run/H13G.bundle/main/main_bnns/x.mil", "H13G"),
            "run/<platform>.bundle/main/main_bnns/x.mil")

    def test_identical_and_different_are_separated(self) -> None:
        tmp = tempfile.mkdtemp(prefix="siriai-ir-")
        for platform, body in (("H13", b"same"), ("H13G", b"same"), ("H14", b"other")):
            target = os.path.join(tmp, platform + ".bundle", "main")
            os.makedirs(target)
            with open(os.path.join(target, "stage.mil"), "wb") as handle:
                handle.write(body)
        report = e5_ir_compare.compare(tmp, "H13", ["H13G", "H14"])
        self.assertTrue(report["files"]["H13G"]["all_identical"])
        self.assertFalse(report["files"]["H14"]["all_identical"])
        rows = {row["file"]: row["state"] for row in report["files"]["H14"]["rows"]}
        self.assertEqual(list(rows.values()), ["different"])


class FirmwareTests(unittest.TestCase):
    """Firmware comparison works on synthetic im4p files, no Apple image needed."""

    def build(self, path: str, uuid_bytes: bytes, banner: str) -> str:
        import struct as _struct

        mh_magic = b"\xcf\xfa\xed\xfe"
        header = mh_magic + _struct.pack("<IIIIIII", 0x0100000C, 0, 2, 1, 24, 0, 0)
        uuid_command = _struct.pack("<II", 0x1B, 24) + uuid_bytes
        payload = header + uuid_command + b"\x00" * 64 + banner.encode("ascii") + b"\x00" * 64
        wrapper = b"\x30\x83\x00\x00\x00\x16\x04IM4P\x16\x04anef\x16\x011"
        with open(path, "wb") as handle:
            handle.write(wrapper + payload)
        return path

    def test_only_the_uuid_differs(self) -> None:
        tmp = tempfile.mkdtemp(prefix="siriai-fw-")
        left = self.build(os.path.join(tmp, "a.im4p"), b"A" * 16, "release Oct 7 2026")
        right = self.build(os.path.join(tmp, "b.im4p"), b"B" * 16, "release Oct 7 2026")
        result = ane_firmware_diff.compare(left, right)
        self.assertEqual(result["differing_bytes"], 16)
        kinds = [note["kind"] for note in result["ranges"]]
        self.assertEqual(kinds, ["uuid"])
        self.assertEqual(result["ranges"][0]["length"], 16)

    def test_banner_change_is_attributed_to_the_string(self) -> None:
        tmp = tempfile.mkdtemp(prefix="siriai-fw-")
        left = self.build(os.path.join(tmp, "a.im4p"), b"A" * 16, "release 22:46:50")
        right = self.build(os.path.join(tmp, "b.im4p"), b"A" * 16, "release 22:48:03")
        result = ane_firmware_diff.compare(left, right)
        # "22:46:50" against "22:48:03" differs in three positions.
        self.assertEqual(result["differing_bytes"], 3)
        self.assertEqual({note["kind"] for note in result["ranges"]}, {"banner"})

    def test_matrix_reports_size_mismatch_instead_of_a_percentage(self) -> None:
        tmp = tempfile.mkdtemp(prefix="siriai-fwm-")
        short = self.build(os.path.join(tmp, "short.im4p"), b"A" * 16, "release a")
        long = self.build(os.path.join(tmp, "long.im4p"), b"A" * 16, "release a" + "x" * 40)
        manifest = write(os.path.join(tmp, "manifest.json"), json.dumps({"samples": [
            {"label": "short", "file": short, "soc": "t8101", "platform": "H13"},
            {"label": "long", "file": long, "soc": "t8103", "platform": "H13G"},
        ]}))
        samples = ane_firmware_matrix.load_manifest(manifest)
        described, pairs = ane_firmware_matrix.matrix(samples)
        self.assertEqual(len(described), 2)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["state"], "size differs")
        self.assertIsNone(pairs[0]["percent_differing"])


class ReportValidationTests(unittest.TestCase):
    """The report tooling, exercised on reports built here.

    A validator that only ever sees well-formed input has not been shown to do
    anything, so each test breaks one property deliberately.
    """

    def report(self, **overrides):
        report = {
            "schema_version": 1,
            "report_id": "0F0F0F0F-0000-0000-0000-000000000000",
            "generated_at": "2026-01-01T00:00:00Z",
            "generator": {"name": "ResearchCore", "version": "1",
                          "hardware_kind": "neural_engine_present"},
            "device": {"model": "iPhone13,3", "soc": "A14", "os_name": "iOS",
                       "os_version": "27.0.1", "os_build": "24A446",
                       "architecture": "arm64", "memory_bytes": 5993496576,
                       "processor_count": 6},
            "experiment": {"id": "M01", "kind": "coreml", "title": "dense",
                           "compute_policy": "cpuOnly", "precision": "fp32",
                           "model_sha256": "a" * 64},
            "runtime": {"status": "ok", "backend_verified": False,
                        "thermal_state_at_start": "nominal",
                        "thermal_state_at_end": "nominal",
                        "low_power_mode": False},
            "stages": {"generated": {"ok": True}, "compiled": {"ok": True},
                       "loaded": {"ok": True}, "plan_built": {"ok": True},
                       "executed": {"ok": True}},
            "metrics": {"median_latency_ms": 1.5, "iterations": 20},
        }
        report.update(overrides)
        return report

    def problems(self, report):
        schema = validate_reports.load_schema()
        return (validate_reports.builtin_validate(report, schema)
                + validate_reports.check_consistency(report)
                + validate_reports.check_privacy(report))

    def test_a_clean_report_passes(self) -> None:
        self.assertEqual(self.problems(self.report()), [])

    def test_variant_identifiers_are_valid(self) -> None:
        # M08, M08-fp16 and M08-int8 are different artefacts. Collapsing them
        # into one id made a comparison average three models together, so the
        # suffix has to be legal in the schema and has to survive.
        for identifier in ("M08", "M08-fp16", "M08-int8", "M10-s3", "MP01"):
            experiment = dict(self.report()["experiment"], id=identifier)
            self.assertEqual(self.problems(self.report(experiment=experiment)), [],
                             identifier)

    def test_a_status_of_ok_without_execution_is_caught(self) -> None:
        report = self.report()
        report["stages"] = dict(report["stages"], executed={"ok": False})
        self.assertTrue(any("stages.executed" in p for p in self.problems(report)))

    def test_plan_counts_must_add_up(self) -> None:
        report = self.report()
        report["compute_plan"] = {"total_operations": 5, "cpu": 2, "gpu": 1,
                                  "neural_engine": 0, "unassigned": 0}
        self.assertTrue(any("sum to" in p for p in self.problems(report)))

    def test_a_zero_latency_is_rejected_as_a_missing_value(self) -> None:
        report = self.report()
        report["metrics"] = dict(report["metrics"], median_latency_ms=0)
        self.assertTrue(any("must be omitted" in p for p in self.problems(report)))

    def test_a_passing_verdict_needs_a_measurement(self) -> None:
        report = self.report()
        report["correctness"] = {"passed": True, "reference": "cpu_generated",
                                 "max_abs_error": None}
        self.assertTrue(any("max_abs_error" in p for p in self.problems(report)))

    def test_identifiers_are_rejected(self) -> None:
        report = self.report()
        report["device"] = dict(report["device"], udid="00008101-000808263422001E")
        self.assertTrue(any("forbidden key" in p for p in self.problems(report)))

    def test_an_unknown_key_is_rejected(self) -> None:
        report = self.report()
        report["stages"] = dict(report["stages"], planBuilt={"ok": True})
        self.assertTrue(any("unexpected key" in p for p in self.problems(report)))


class DeviceReportComparisonTests(unittest.TestCase):
    def test_a_pair_missing_on_one_side_is_missing_not_zero(self) -> None:
        left = [{"experiment": {"id": "M01", "compute_policy": "cpuOnly"},
                 "metrics": {"median_latency_ms": 1.0, "iterations": 20},
                 "stages": {"executed": {"ok": True}}}]
        found = compare_device_reports.finding(left, [])
        self.assertEqual(found["status"], "missing")
        self.assertEqual(found["missing_on"], "b")
        self.assertNotIn("ratio_b_over_a", found)

    def test_different_iteration_counts_are_not_compared(self) -> None:
        left = [{"experiment": {"id": "M01", "compute_policy": "cpuOnly"},
                 "metrics": {"median_latency_ms": 1.0, "iterations": 20},
                 "stages": {"executed": {"ok": True}}}]
        right = [{"experiment": {"id": "M01", "compute_policy": "cpuOnly"},
                  "metrics": {"median_latency_ms": 2.0, "iterations": 5},
                  "stages": {"executed": {"ok": True}}}]
        # Different keys are different groups, so nothing is paired.
        grouped_left = {"M01|cpuOnly|20": left}
        grouped_right = {"M01|cpuOnly|5": right}
        summary = compare_device_reports.summarise(grouped_left, grouped_right)
        self.assertEqual(summary["compared"], 0)

    def test_the_direction_of_a_ratio_is_stated(self) -> None:
        left = [{"experiment": {"id": "M01", "compute_policy": "cpuOnly"},
                 "metrics": {"median_latency_ms": 4.0, "iterations": 20},
                 "stages": {"executed": {"ok": True}}}]
        right = [{"experiment": {"id": "M01", "compute_policy": "cpuOnly"},
                  "metrics": {"median_latency_ms": 1.0, "iterations": 20},
                  "stages": {"executed": {"ok": True}}}]
        found = compare_device_reports.finding(left, right)
        self.assertIn("faster", found["reading"])
        self.assertAlmostEqual(found["ratio_b_over_a"], 0.25)


if __name__ == "__main__":
    unittest.main()
