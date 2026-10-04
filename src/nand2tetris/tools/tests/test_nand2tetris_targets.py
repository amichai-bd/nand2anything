"""Project target compatibility and product source-closure checks."""
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "tools/build"))
sys.path.insert(0, str(REPO_ROOT))
import build
import rom_image
from src.nand2tetris.dv.system import hack_smoke_program
from src.nand2tetris.tools import tetris_sim

SYSTEM_TARGETS = {
    "hack_cpu_step_enable": ("src.nand2tetris.dv.core.test_hack_cpu", "cpu_step_enable"),
    "hack_ps2_keys": ("src.nand2tetris.dv.system.test_hack_ps2_keys", "ps2_key_codes"),
    "hack_jtag_keys": ("src.nand2tetris.dv.system.test_hack_jtag_keys", "jtag_keys_reach_kbd"),
    "hack_uart_mmio": ("src.nand2tetris.dv.system.test_hack_uart_mmio", "uart_mmio_busy_and_priority"),
    "hack_vga": ("src.nand2tetris.dv.system.test_hack_vga", "vga_letterbox_and_sync"),
    "hack_system_smoke": ("src.nand2tetris.dv.system.test_hack_system", "system_smoke"),
    "hack_uart_bridge": ("src.nand2tetris.dv.system.test_hack_uart_bridge", "uart_bridge_peek_poke"),
    "hack_tetris": ("src.nand2tetris.dv.system.test_hack_tetris", "tetris_plays"),
}


class ProjectTargetTests(unittest.TestCase):
    def test_project_targets(self):
        targets = build.load_targets(REPO_ROOT / "cfg/targets.json", REPO_ROOT)
        self.temp_path = REPO_ROOT / "workdir/unit-tests"
        self.assertEqual("cocotb", targets["hack_alu"].kind)
        self.assertEqual(4_096, targets["hack_alu"].max_cycles)
        self.assertEqual(
            "src.nand2tetris.dv.core.test_hack_alu",
            targets["hack_alu"].test_module,
        )
        self.assertEqual("cocotb", targets["hack_cpu_step"].kind)
        self.assertEqual(16, targets["hack_cpu_step"].max_cycles)
        self.assertEqual(
            "src.nand2tetris.dv.core.test_hack_cpu",
            targets["hack_cpu_step"].test_module,
        )
        self.assertEqual("cocotb", targets["hack_program_smoke"].kind)
        self.assertEqual(12, targets["hack_program_smoke"].max_cycles)
        self.assertEqual(
            "src.nand2tetris.dv.core.test_hack_program",
            targets["hack_program_smoke"].test_module,
        )
        for name, (module, testcase) in SYSTEM_TARGETS.items():
            with self.subTest(target=name):
                self.assertEqual("cocotb", targets[name].kind)
                self.assertEqual(module, targets[name].test_module)
                self.assertEqual(testcase, targets[name].testcase)
                self.assertGreaterEqual(targets[name].timeout_seconds, 120)

    def test_smoke_rom_image_is_the_generated_program(self):
        """The tracked smoke ROM equals the hand-encoded program, padded to
        the complete 32Kx16 n2a_rom image, and the target stages exactly it."""
        image = (
            REPO_ROOT / "src/nand2tetris/dv/system/rom_images"
            / hack_smoke_program.ROM_IMAGE_NAME
        )
        text = rom_image.read_text_exact(image)
        self.assertEqual(text, hack_smoke_program.rom_image_text())
        parsed = rom_image.parse_hex_text(text, 16, hack_smoke_program.ROM_DEPTH)
        self.assertEqual(parsed.words[: len(hack_smoke_program.program())],
                         hack_smoke_program.program())
        targets = build.load_targets(REPO_ROOT / "cfg/targets.json", REPO_ROOT)
        self.assertEqual(
            targets["hack_system_smoke"].runtime_inputs,
            (image.relative_to(REPO_ROOT).as_posix(),),
        )
        fixture = REPO_ROOT / "src/nand2tetris/dv/system/hack_system_fixture.sv"
        self.assertIn(f'.ROM_INIT_FILE("{hack_smoke_program.ROM_IMAGE_NAME}")',
                      fixture.read_text())

    def test_tetris_target_takes_its_rom_from_the_adapter(self):
        """hack_tetris declares no tracked ROM: tetris_sim.py builds the image
        from the Jack sources and adds it as the only runtime input, under the
        basename the fixture names."""
        targets = build.load_targets(REPO_ROOT / "cfg/targets.json", REPO_ROOT)
        self.assertEqual((), targets["hack_tetris"].runtime_inputs)
        fixture = REPO_ROOT / "src/nand2tetris/dv/system/hack_tetris_fixture.sv"
        self.assertIn(f'.ROM_INIT_FILE("{tetris_sim.ROM_IMAGE_NAME}")', fixture.read_text())
        self.assertEqual(("hack_tetris",), tetris_sim.TARGETS)
