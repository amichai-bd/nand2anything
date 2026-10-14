"""Cheap source-boundary checks; behavior is owned by the Verilator targets."""
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location('n2d_asic_core', ROOT / 'src/nand2doom/tools/n2d_asic_core.py')
asic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(asic)


class AsicCoreTests(unittest.TestCase):
    def test_complete_portable_closure_has_controller_and_scan(self):
        paths = [p.name for p in asic.source_paths()]
        for required in ('n2d_asic_soc.sv', 'n2d_system.sv', 'n2d_memory_controller.sv',
                         'n2d_sdram_controller.sv', 'n2d_framebuffer_vga.sv',
                         'n2d_icache.sv', 'n2d_dcache.sv', 'n2a_jtag_keyboard.sv'):
            self.assertIn(required, paths)
        self.assertFalse(any('clock_' in p or 'jtag_tap_' in p or '_intel' in p for p in paths))
        self.assertEqual(len(paths), len(set(paths)))

    def test_frozen_full_product_parameters(self):
        m = asic.manifest()
        self.assertEqual(m['feature_parameters'], {'FRAMEBUFFER_FULL_WIDTH': 1,
                         'DCACHE_WAYS': 4, 'DCACHE_PREFETCH_LINES': 2,
                         'UART_BAUD': 3000000, 'EXTERNAL_JTAG': 1})
        self.assertEqual(m['clock_hz'], 25000000)
        self.assertEqual(m['external_sdram_bytes'], 64 * 1024 * 1024)
        self.assertEqual(len(m['input_sha256']), 64)
        self.assertTrue(all(len(v) == 64 for v in m['files'].values()))

    def test_split_dq_and_no_pll_or_inert_tap(self):
        rtl = (ROOT / 'src/nand2doom/rtl/other/n2d_asic_soc.sv').read_text()
        self.assertIn('.EXTERNAL_JTAG(1\'b1)', rtl)
        self.assertIn('sdram_dq_oe_o', rtl)
        self.assertIn('assign dq_in = sdram_dq_i;', rtl)
        self.assertNotIn('altpll', rtl)
        self.assertNotIn('inout', rtl)
        self.assertNotIn('jtag_tap_portable', rtl)

    def test_unknown_backend_fails(self):
        with self.assertRaisesRegex(ValueError, 'unsupported memory backend'):
            asic.source_paths('unqualified')
