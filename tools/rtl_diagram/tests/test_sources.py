from pathlib import Path
import unittest

from support import FIXTURE_DIR, TempRepo
import diagram_sources as sources


class SourceScanTests(unittest.TestCase):
    def test_definition_spans_and_loc_metric(self) -> None:
        definitions = sources.scan_definitions(FIXTURE_DIR / "hier.sv", "hier.sv")
        by_name = {d.name: d for d in definitions}
        self.assertEqual(set(by_name), {"hp_pkg", "leaf", "mid", "opaque_vendor", "top", "unreached"})
        self.assertEqual(by_name["hp_pkg"].kind, "package")
        leaf = by_name["leaf"]
        # 'module leaf ...' is line 5 and its endmodule is line 7: three physical lines.
        self.assertEqual((leaf.line, leaf.end_line, leaf.loc), (5, 7, 3))
        top = by_name["top"]
        self.assertEqual(top.loc, top.end_line - top.line + 1)
        self.assertGreater(top.loc, by_name["mid"].loc)

    def test_definition_at_accepts_exact_or_enclosing_line(self) -> None:
        definitions = sources.scan_definitions(FIXTURE_DIR / "hier.sv", "hier.sv")
        self.assertEqual(sources.definition_at(definitions, "leaf", 5).name, "leaf")
        self.assertEqual(sources.definition_at(definitions, "leaf", 6).name, "leaf")
        self.assertIsNone(sources.definition_at(definitions, "leaf", 40))
        self.assertIsNone(sources.definition_at(definitions, "nope", 5))

    def test_unterminated_module_is_an_error(self) -> None:
        repo = TempRepo()
        try:
            broken = repo.root / "rtl" / "broken.sv"
            broken.write_text("module broken;\n  logic a;\n", encoding="utf-8")
            with self.assertRaisesRegex(sources.SourceError, "has no endmodule"):
                sources.scan_definitions(broken, "rtl/broken.sv")
        finally:
            repo.cleanup()

    def test_header_summary_prefers_comment_block_above(self) -> None:
        text = (
            "`include \"x.vh\"\n"
            "// Counts machine cycles.\n"
            "// Second line.\n"
            "\n"
            "module ctr (input logic clk);\n"
            "  // body comment\n"
            "endmodule\n"
        )
        lines = text.splitlines()
        definition = sources.Definition("module", "ctr", "ctr.sv", 5, 7)
        self.assertEqual(sources.header_summary(lines, definition), "Counts machine cycles. Second line.")

    def test_header_summary_falls_back_to_body_comment_and_truncates(self) -> None:
        body = "// " + "word " * 120
        lines = ["module m;", body, "  logic a;", "endmodule"]
        definition = sources.Definition("module", "m", "m.sv", 1, 4)
        summary = sources.header_summary(lines, definition)
        self.assertTrue(summary.startswith("word word"))
        self.assertLessEqual(len(summary), sources.MAX_TLDR_CHARS)
        self.assertTrue(summary.endswith("…"))
        self.assertEqual(sources.header_summary(["module n;", "  logic a;", "endmodule"], sources.Definition("module", "n", "n.sv", 1, 3)), "")

    def test_header_summary_rejects_license_headers_separators_and_port_comments(self) -> None:
        license_block = [
            "// SPDX-License-Identifier: MIT",
            "// Retain LICENSE-MAFIA; full direct/transitive hashes in provenance.json",
            "`include \"x.vh\"",
            "module ctl (input logic clk);",
            "  logic a;",
            "endmodule",
        ]
        definition = sources.Definition("module", "ctl", "ctl.sv", 4, 6)
        self.assertEqual(sources.header_summary(license_block, definition), "")
        separators = ["// ------------------------------", "// Real description here.", "// ==============", "module s;", "endmodule"]
        self.assertEqual(sources.header_summary(separators, sources.Definition("module", "s", "s.sv", 4, 5)), "Real description here.")
        port_comment = [
            "module top (",
            "  input logic clk,",
            "  // CS aliases reset; Verilator may report the reset net by this pad name.",
            "  output logic cs_n",
            ");",
            "endmodule",
        ]
        self.assertEqual(sources.header_summary(port_comment, sources.Definition("module", "top", "top.sv", 1, 6)), "")
        contiguous = ["module t;", "// Directly after the declaration.", "  logic a;", "endmodule"]
        self.assertEqual(sources.header_summary(contiguous, sources.Definition("module", "t", "t.sv", 1, 4)), "Directly after the declaration.")

    def test_project_inventory_is_sorted_and_modules_only(self) -> None:
        repo = TempRepo()
        try:
            inventory = sources.project_module_inventory(repo.root, ("rtl",))
            names = [d.name for d in inventory]
            self.assertEqual(names, ["extra_unreached", "leaf", "mid", "opaque_vendor", "top", "unreached"])
            self.assertTrue(all(d.kind == "module" for d in inventory))
        finally:
            repo.cleanup()

    def test_sha256_matches_hashlib(self) -> None:
        digest = sources.sha256_of(FIXTURE_DIR / "hier.sv")
        self.assertEqual(len(digest), 64)
        import hashlib

        self.assertEqual(digest, hashlib.sha256(Path(FIXTURE_DIR / "hier.sv").read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()
