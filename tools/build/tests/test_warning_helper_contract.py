"""Compile-time lint helper and assertion sampling contract, using Verilator.

This non-product macro-boundary fixture deliberately changes HOLD at an active
edge, which is the timing race protected by N2A_ASSERT_ERROR_STABLE_WHEN. Python
owns the vectors, observable payload oracle, and exact negative diagnostic.
The existing native builder supplies the strict compile command; all generated
vectors, preprocessed sources, binaries, and logs remain under workdir/.
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from tools.build import build

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = "src/common/dv/clock_reset/n2a_warning_helper_fixture.sv"
TOP = "n2a_warning_helper_fixture"
SAMPLE = re.compile(r"HELPER_SAMPLE cycle=(\d+) hold=([01]) payload=([0-9a-fA-F]+)")
DIAGNOSTIC = re.compile(
    r"^\[\d+\] %Error: n2a_warning_helper_fixture\.sv:\d+: "
    r"Assertion failed in n2a_warning_helper_fixture\.e_payload_stable: "
    r"N2A_ASSERT n2a_warning_helper_fixture\.e_payload_stable\.e_payload_stable failed$",
    re.MULTILINE,
)


class WarningHelperContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.verilator = shutil.which("verilator")
        if cls.verilator is None:
            raise RuntimeError("Verilator is required for the warning-helper contract")
        (ROOT / "workdir").mkdir(exist_ok=True)
        cls.output = Path(tempfile.mkdtemp(prefix="warning-helper-", dir=ROOT / "workdir"))

    def command(self, name, argv, timeout=120):
        result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        (self.output / f"{name}.log").write_text(result.stdout + result.stderr)
        return result

    def preprocess(self, name, defines=(), undefine_verilator=False):
        argv = [self.verilator, "-E", "-P"]
        if undefine_verilator:
            argv.append("-UVERILATOR")
        argv += [f"-D{define}" for define in defines]
        argv.append(FIXTURE)
        result = self.command(name, argv)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (self.output / f"{name}.sv").write_text(result.stdout)
        return result.stdout

    def test_preprocessing_keeps_guards_independent(self):
        for synthesis in (False, True):
            for disabled in (False, True):
                defines = (["SYNTHESIS"] if synthesis else []) + (
                    ["N2A_DISABLE_ASSERTIONS"] if disabled else [])
                for verilator in (False, True):
                    with self.subTest(synthesis=synthesis, disabled=disabled, verilator=verilator):
                        text = self.preprocess(f"pp-{int(synthesis)}-{int(disabled)}-{int(verilator)}",
                                               defines, not verilator)
                        self.assertEqual("logic unused_data_bits;" in text, verilator)
                        self.assertEqual("assign unused_data_bits = ^(data_i[15:8]);" in text, verilator)
                        self.assertEqual("logic e_payload_stable_held_prev;" in text, not disabled)
                        self.assertEqual("e_payload_stable: assert property" in text, not disabled)
                        if disabled:
                            self.assertNotIn("e_payload_stable", text)
                        if not verilator:
                            self.assertNotIn("unused_data_bits", text)

    @staticmethod
    def vectors(corrupt):
        # Alternating HOLD at posedges distinguishes flopped active-edge history
        # from $past(HOLD), whose pre-edge sample would raise a false failure.
        values = [(1, 0, 0xA000), (0, 0, 0xB111), (0, 1, 0xC222),
                  (0, 0, 0xD333), (0, 1, 0xE444), (0, 1, 0xF555),
                  (0, 0, 0xA666), (0, 1, 0xB777), (0, 0, 0xC888)]
        return [(reset, hold, int(corrupt and cycle == 4), data)
                for cycle, (reset, hold, data) in enumerate(values)]

    def simulate(self, name, binary, corrupt, disabled):
        vectors = self.vectors(corrupt)
        path = self.output / f"{name}.txt"
        path.write_text(str(len(vectors)) + "\n" + "".join(
            f"{reset:b} {hold:b} {fault:b} {data:04x}\n"
            for reset, hold, fault, data in vectors))
        result = self.command(name, [str(binary), f"+VECTORS={path}"], timeout=10)
        output = result.stdout + result.stderr
        samples = [(int(cycle), int(hold), int(payload, 16))
                   for cycle, hold, payload in SAMPLE.findall(output)]
        payload = 0
        expected = []
        for cycle, (reset, hold, fault, data) in enumerate(vectors):
            if reset:
                payload = 0
            elif not hold or fault:
                payload = data & 0xFF
            expected.append((cycle, hold, payload))
        if corrupt and not disabled:
            # The corrupt update is at cycle 4; the concurrent assertion sees
            # that changed held payload on the next edge, before sample 5.
            self.assertNotEqual(result.returncode, 0, output)
            self.assertEqual(len(DIAGNOSTIC.findall(output)), 1, output)
            # Apart from the one assertion, accept only its matching $stop.
            diagnostics = [line for line in output.splitlines() if "%" in line]
            self.assertEqual(len(diagnostics), 2, output)
            self.assertRegex(diagnostics[1],
                             r"^%Error: src/common/dv/clock_reset/"
                             r"n2a_warning_helper_fixture\.sv:\d+: Verilog \$stop$")
            self.assertEqual(re.search(r"\.sv:(\d+):", diagnostics[0]).group(1),
                             re.search(r"\.sv:(\d+):", diagnostics[1]).group(1))
            self.assertNotIn("HELPER_DONE", output)
            self.assertEqual(samples, expected[:5], output)
        else:
            self.assertEqual(result.returncode, 0, output)
            self.assertNotRegex(output, r"%(?:Warning|Error|Fatal):")
            self.assertIn(f"HELPER_DONE cycles={len(vectors)}", output)
            self.assertEqual(samples, expected, output)

    def test_active_edge_hold_and_explicit_assertion_disable(self):
        for synthesis in (False, True):
            for disabled in (False, True):
                name = f"helper_s{int(synthesis)}_d{int(disabled)}"
                with self.subTest(synthesis=synthesis, disabled=disabled):
                    defines = (["SYNTHESIS"] if synthesis else []) + (
                        ["N2A_DISABLE_ASSERTIONS"] if disabled else [])
                    target = build._load_target(name, {
                        "kind": "native", "description": "warning helper macro boundary",
                        "top": TOP, "sources": [FIXTURE], "clock_hz": 25000000,
                        "timeout_seconds": 120, "defines": defines,
                    }, ROOT)
                    plan = build.make_plan(target, "compile", self.verilator, self.output, ROOT)
                    plan.object_dir.mkdir(parents=True)
                    compiled = self.command(f"{name}-compile", plan.commands[0])
                    self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
                    self.simulate(f"{name}-stable", plan.binary_path, False, disabled)
                    self.simulate(f"{name}-corrupt", plan.binary_path, True, disabled)


if __name__ == "__main__":
    unittest.main()
