"""Project target compatibility and product source-closure checks."""
from pathlib import Path
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO_ROOT / "tools/build"))
import build


class ProjectTargetTests(unittest.TestCase):
    def test_project_targets(self):
        targets = build.load_targets(REPO_ROOT / "cfg/targets.json", REPO_ROOT)
        self.temp_path = REPO_ROOT / "workdir/unit-tests"
        self.assertEqual("cocotb", targets["n2l_shared_regfile_consumer"].kind)
        self.assertEqual(17, targets["n2l_shared_regfile_consumer"].default_seed)
        self.assertEqual(8, targets["n2l_shared_regfile_consumer"].max_cycles)
        self.assertEqual(
            (
                "src/common/rtl/n2a_rv32_regfile.sv",
                "src/nand2linux/dv/platform/n2l_shared_regfile_consumer.sv",
            ),
            targets["n2l_shared_regfile_consumer"].sources,
        )
        self.assertEqual(
            "src.nand2linux.dv.platform.test_shared_regfile_consumer",
            targets["n2l_shared_regfile_consumer"].test_module,
        )
        self.assertNotIn("n2l_flat_memory_bus", targets)
        self.assertEqual(targets["n2l_canonical_baremetal"].top, "n2l_halt_fixture")

    def test_linux_source_closure(self):
        targets = build.load_targets(REPO_ROOT / "cfg/targets.json", REPO_ROOT)
        for name in ("n2l_canonical_baremetal", "n2l_canonical_m_vectors", "n2l_canonical_compiled_checkpoint", "n2l_linux_shell"):
            with self.subTest(target=name):
                t=targets[name]
                self.assertEqual(1,t.public_depth)
                self.assertTrue(all("nand2doom" not in p for p in t.sources))
                self.assertIn("src/nand2linux/rtl/core/n2l_regfile.sv",t.sources)
        self.assertEqual(300000000,targets["n2l_linux_shell"].max_cycles)
        self.assertEqual(2100,targets["n2l_linux_shell"].timeout_seconds)


CORE_TARGETS = ("n2l_cache_array_contract", "n2l_vga_ram_contract", "n2l_boot_rom_contract", "n2l_boot_rom_plusarg",
                "n2l_loader_smoke", "n2l_mem_ctrl_witness", "n2l_halt_regression", "n2l_linux_extensions",
                "n2l_platform_registers")


class RegistryContractTests(unittest.TestCase):
    def test_runtime_bounds(self):
        targets = build.load_targets(REPO_ROOT / "cfg/targets.json", REPO_ROOT)
        # Independent execution ceilings retained from the registry migration.
        warm = targets['n2l_warm_reset_contract']
        self.assertEqual((warm.clock_hz, warm.max_cycles, warm.timeout_seconds),
                         (12_500_000, 1024, 60))
        shadow = targets['n2l_memset_shadow']
        self.assertEqual((shadow.max_cycles, shadow.timeout_seconds), (128, 30))
        self.assertEqual(targets['n2l_warm_reset_soc'].timeout_seconds, 600)


    def test_default_composition_reaches_the_canonical_targets(self):
        targets = build.load_targets(REPO_ROOT / "cfg/targets.json", REPO_ROOT)
        for name in CORE_TARGETS:
            self.assertIn(name, targets)
        self.assertNotIn("retained_n2l_linux_extensions", targets)
        self.assertEqual(targets["n2l_linux_extensions"].top, "n2l_halt_fixture")
