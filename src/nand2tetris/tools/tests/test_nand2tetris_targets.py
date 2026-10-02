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
from src.nand2tetris.tools.n2t_build import build as build_rom

SYSTEM_TARGETS = {
    "hack_cpu_step_enable": ("src.nand2tetris.dv.core.test_hack_cpu", "cpu_step_enable"),
    "hack_ps2_keys": ("src.nand2tetris.dv.system.test_hack_ps2_keys", "ps2_key_codes"),
    "hack_uart_mmio": ("src.nand2tetris.dv.system.test_hack_uart_mmio", "uart_mmio_busy_and_priority"),
    "hack_vga": ("src.nand2tetris.dv.system.test_hack_vga", "vga_letterbox_and_sync"),
    "hack_system_smoke": ("src.nand2tetris.dv.system.test_hack_system", "system_smoke"),
    "hack_uart_bridge": ("src.nand2tetris.dv.system.test_hack_uart_bridge", "uart_bridge_peek_poke"),
    "hack_tetris": ("src.nand2tetris.dv.system.test_hack_tetris", "tetris_plays"),
}
TETRIS_ROM_IMAGE = REPO_ROOT / "src/nand2tetris/dv/system/rom_images/hack_tetris_rom.hex"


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

    def test_tetris_rom_image_is_the_built_program(self):
        """The tracked Tetris ROM equals a fresh build of the Jack OS and Tetris
        sources (so a source change without a rebuild fails here), and the
        hack_tetris target stages exactly it."""
        summary = build_rom([REPO_ROOT / "src/nand2tetris/sw/tetris", REPO_ROOT / "src/nand2tetris/sw/os"],
                            REPO_ROOT / "workdir/n2t/unit-tests/tetris-rom")
        self.assertEqual(rom_image.read_text_exact(TETRIS_ROM_IMAGE),
                         summary["rom"].read_text(encoding="ascii"),
                         "rebuild with: python3 src/nand2tetris/tools/n2t_build.py src/nand2tetris/sw/tetris "
                         "src/nand2tetris/sw/os -o workdir/n2t/tetris && cp workdir/n2t/tetris/rom.hex "
                         "src/nand2tetris/dv/system/rom_images/hack_tetris_rom.hex")
        targets = build.load_targets(REPO_ROOT / "cfg/targets.json", REPO_ROOT)
        self.assertEqual(targets["hack_tetris"].runtime_inputs,
                         (TETRIS_ROM_IMAGE.relative_to(REPO_ROOT).as_posix(),))
        fixture = REPO_ROOT / "src/nand2tetris/dv/system/hack_tetris_fixture.sv"
        self.assertIn('.ROM_INIT_FILE("hack_tetris_rom.hex")', fixture.read_text())
