"""Pure parser tests; synthetic collection stream never relabels exit1 evidence."""
import copy
import hashlib
from pathlib import Path
import tempfile
import unittest

from src.nand2linux.tools import cached_warnings as gate

ROOT = Path(__file__).resolve().parents[3]


class CachedWarningsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.real_contract = gate.load_contract(ROOT / "src/nand2linux/cfg/cached/verilator_warnings.json")
        cls.contract = copy.deepcopy(cls.real_contract)
        # Portable synthetic rendering; no retained compiler log is committed.
        cls.text = "".join(f"%Warning-{c}: {p}:{n}:{col}: {msg}\n" for c, p, n, col, msg in
                           (row["subject"] for row in cls.contract["warnings"]))
        cls.text += "  synthetic context: .init_done  ()\n"
        cls.contract["stderr_sha256"] = hashlib.sha256(cls.text.encode()).hexdigest()

    def rejected(self, text, **kwargs):
        with self.assertRaises(gate.WarningMismatch):
            gate.match_diagnostics(self.contract, text, **kwargs)

    def test_exact_synthetic_collection(self):
        self.assertEqual(gate.match_diagnostics(self.contract, self.text)["warnings"], 194)
        self.assertNotEqual(self.contract["stderr_sha256"], self.real_contract["stderr_sha256"])
        with self.assertRaises(gate.WarningMismatch):
            gate.match_diagnostics(self.real_contract, self.text)

    def test_historical_fatal_warning_exit_is_not_pass(self):
        self.rejected(self.text + "%Error: Exiting due to 194 warning(s)\n", returncode=1)
        self.rejected(self.text, returncode=1)

    def test_new_missing_changed_duplicate_warning(self):
        header = self.text.splitlines()[0]
        self.rejected(self.text + "%Warning-NEW: unexpected.sv:1:1: unexpected\n")
        self.rejected(self.text.replace(header + "\n", "", 1))
        self.rejected(self.text.replace("'init_done'", "'wrong_pin'", 1))
        self.rejected(self.text + header + "\n")

    def test_each_subject_is_sensitive(self):
        for row in self.contract["warnings"]:
            code, path, line, column, message = row["subject"]
            header = f"%Warning-{code}: {path}:{line}:{column}: {message}"
            with self.subTest(subject=row["object"], path=path, line=line):
                self.assertIn(header, self.text)
                self.rejected(self.text.replace(header, header + " CHANGED", 1))

    def test_error_anywhere_and_nonzero_exit(self):
        for error in ("%Error: actual syntax failure\n", "%Error: Internal Error: backend\n"):
            self.rejected(error + self.text)
            self.rejected(self.text + error)
            self.rejected(self.text, stdout=error)
        self.rejected(self.text, returncode=-6)

    def test_context_extra_output_and_malformed_header(self):
        self.rejected(self.text.replace("Instance pin connected", "Changed pin connected", 1))
        self.rejected(self.text + "unexpected diagnostic tail\n")
        self.rejected(self.text, stdout="unexpected tool output\n")
        self.rejected(self.text.replace("%Warning-PINCONNECTEMPTY:", "%Warning:", 1))
        self.rejected(self.text.replace(".init_done  ()", ".different ()", 1))

    def test_source_manifest_tool_and_confinement_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "one.sv"
            source.write_text("module one; endmodule\n")
            manifest = root / "src/nand2linux/cfg/cached/source_manifest.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text("{}\n")
            tool = root / "tool"
            tool.write_text("fake tool bytes\n")
            sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
            contract = {"source_manifest_sha256": sha(manifest), "source_inputs": [{"path": "one.sv", "sha256": sha(source)}], "tool_hashes": {"tool": sha(tool)}}
            bindings = {"tool": tool}
            gate.verify_inputs(contract, root, bindings)
            for wrong_bindings in ({}, {"tool": tool, "extra": tool}):
                with self.assertRaises(gate.WarningMismatch):
                    gate.verify_inputs(contract, root, wrong_bindings)
            for field in ("source", "manifest", "tool"):
                target = {"source": source, "manifest": manifest, "tool": tool}[field]
                original = target.read_bytes()
                target.write_bytes(original + b"changed")
                with self.assertRaises(gate.WarningMismatch):
                    gate.verify_inputs(contract, root, bindings)
                target.write_bytes(original)
            source.unlink()
            with self.assertRaises(gate.WarningMismatch):
                gate.verify_inputs(contract, root, bindings)
            source.symlink_to(tool)
            with self.assertRaises(gate.WarningMismatch):
                gate.verify_inputs(contract, root, bindings)
            wrong = copy.deepcopy(contract)
            wrong["source_inputs"][0]["path"] = "../escape.sv"
            with self.assertRaises(gate.WarningMismatch):
                gate.verify_inputs(wrong, root, bindings)


if __name__ == "__main__":
    unittest.main()
