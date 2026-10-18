"""Full Linux boundary/source closure and fail-closed receipt checks."""
import json
import re
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_asic_core as asic


class AsicCoreTests(unittest.TestCase):
    def test_ihp_keeps_all_portable_pixel_memories(self):
        portable, ihp = asic.profile(), asic.profile('ihp')
        self.assertEqual(ihp['sources'], [asic.IHP_SOURCES.get(p, p) for p in portable['sources']])
        dc = 'src/common/rtl/n2a_sdp_ram_dc_portable.sv'
        self.assertEqual(ihp['sources'].count(dc), 1)
        self.assertFalse(any('_dc_ihp_' in p or '/dv/' in p for p in ihp['sources']))
        self.assertEqual(asic.IHP_SOURCES, {
            'src/common/rtl/n2a_sync_ram.sv': 'src/common/rtl/n2a_sync_ram_ihp_edge.sv',
            'src/common/rtl/n2a_sdp_ram_portable.sv': 'src/common/rtl/n2a_sdp_ram_ihp_edge.sv',
            'src/common/rtl/n2a_tdp_ram_portable.sv': 'src/common/rtl/n2a_tdp_ram_ihp_edge.sv',
        })
        self.assertTrue(all(p in ihp['sources'] for p in asic.IHP_SOURCES.values()))
        self.assertEqual({k: ihp['dc_fallback'][k] for k in
                          ('pixel_copies', 'bits_per_copy', 'total_bits')},
                         {'pixel_copies': 8, 'bits_per_copy': 8192, 'total_bits': 65536})

    def test_board_compilation_unit_prefix_has_no_declarations(self):
        board = (asic.ROOT/'src/nand2linux/rtl/other/n2l_de2_115.sv').read_text()
        prefix = board[:board.index('module n2l_de2_115')]
        prefix = re.sub(r'//[^\n]*|/\*.*?\*/', '', prefix, flags=re.S)
        prefix = re.sub(r'`include "[^"]+"', '', prefix)
        self.assertFalse(prefix.strip(), 'board declarations must be inside its module')

    def test_full_board_source_adaptation(self):
        data = asic.profile()
        self.assertEqual(data['top'], 'n2l_asic_core')
        self.assertEqual(len(data['sources']), 86)
        self.assertFalse(any('_intel.' in p or 'virtual' in p or '_pll.' in p for p in data['sources']))
        for leaf in ('n2l_soc.sv', 'n2l_uart_phy.sv', 'n2l_boot_dma_board.sv',
                     'n2l_boot_uart_handoff.sv', 'n2l_hostwin.sv',
                     'n2l_sdram_crossing.sv', 'n2a_jtag_keyboard.sv'):
            self.assertTrue(any(Path(p).name == leaf for p in data['sources']), leaf)

    def test_source_drift_rejected(self):
        data = asic.profile()
        data['sources'].remove('src/nand2linux/rtl/other/n2l_boot_dma_board.sv')
        with tempfile.TemporaryDirectory(dir=asic.ROOT/'workdir') as tmp:
            config = Path(tmp)/'profile.json'
            config.write_text(json.dumps(data))
            with patch.object(asic, 'CONFIG', config), self.assertRaisesRegex(ValueError, 'full board adaptation'):
                asic.profile()

    def test_fixture_receipt_is_complete_and_never_product_evidence(self):
        image = asic.ROOT/'src/nand2linux/dv/other/rom_images/n2l_boot_rom_fixture.hex'
        result = asic.receipt(fixture_rom=image)
        self.assertEqual(result['purpose'], 'structural-fixture-only')
        self.assertEqual(result['boot_sha256'], {})
        self.assertEqual(result['rom_sha256'], asic.board.digest(image.read_bytes()))
        self.assertEqual(len(result['file_sha256']), len(result['sources'])+len(result['headers']))
        self.assertIn('src/common/rtl/assertion_macros.vh', result['headers'])
        self.assertEqual(result['closure_sha256'], asic.receipt(fixture_rom=image)['closure_sha256'])
        self.assertFalse(result['synthesis_eligible'])
        with self.assertRaisesRegex(ValueError, 'validated product'):
            asic.receipt(fixture_rom=image, emit_rom_binding=Path('workdir/invalid'))

    def test_product_receipt_requires_boot_producer(self):
        with tempfile.TemporaryDirectory(dir=asic.ROOT/'workdir') as tmp:
            with self.assertRaises(FileNotFoundError):
                asic.receipt(boot=Path(tmp))
        for args in ({}, {'boot':Path('x'), 'fixture_rom':Path('y')}):
            with self.assertRaisesRegex(ValueError, 'exactly one'):
                asic.receipt(**args)

    def test_exact_asic_lint_scope_and_source_identity(self):
        import re
        record = json.loads((asic.ROOT/'src/nand2linux/cfg/asic_core_lint.json').read_text())
        control = asic.ROOT/'src/nand2linux/dv/platform/n2l_asic_core_lint.v'
        self.assertEqual(asic.board.digest(control.read_bytes()), record['control_sha256'])
        target = json.loads((asic.ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']['n2l_asic_core_smoke']
        self.assertEqual(target, record['target'])
        sources = asic.profile()['sources']
        self.assertEqual(record['sources'], sources + asic.board.header_closure(sources) +
                         ['src/nand2linux/dv/platform/n2l_asic_core_fixture.sv'])
        for name, expected in record['source_sha256'].items():
            self.assertEqual(asic.board.digest((asic.ROOT/name).read_bytes()), expected, name)
        actual = re.findall(r'^lint_off -rule (\w+) -file "([^"\n]+)" -match "([^"\n]+)"$',
                            control.read_text(), re.M)
        expected = [(row['rule'], path, '*'+row['message']+'*')
                    for row in record['subjects'] for path in (row['file'],'*/'+row['file'])]
        self.assertEqual(actual, expected)
        self.assertEqual(len(record['subjects']), 135)
        self.assertEqual(len(expected), 270)

    def test_asic_functional_body_matches_board(self):
        """Drift guard, not formal equivalence: admit only boundary substitutions."""
        rtl = asic.ROOT/'src/nand2linux/rtl/other'
        board = (rtl/'n2l_de2_115.sv').read_text()
        core = (rtl/'n2l_asic_core.sv').read_text()
        body = board[board.index('    n2l_soc #('):]
        body = body.replace("        .SDRAM_FAST                 (1'b1),",
                            "        .SDRAM_FAST                 (1'b1),\n        .SDRAM_DQ_SPLIT             (1'b1),")
        body = body.replace("        .DRAM_DQ            (DRAM_DQ), .DRAM_DQ_i('0), .DRAM_DQ_o(unused_split_dq_output), .DRAM_DQ_oe(unused_split_dq_enable),",
                            '        .DRAM_DQ            (),\n        .DRAM_DQ_i          (DRAM_DQ_i),\n        .DRAM_DQ_o          (DRAM_DQ_o),\n        .DRAM_DQ_oe         (DRAM_DQ_oe),')
        body = body.replace('assign LEDR[1] = pll_locked;', 'assign LEDR[1] = clocks_valid;')
        body = body.replace('assign LEDR[9] = !KEY[1];', 'assign LEDR[9] = status_key;')
        self.assertEqual(core[core.index('    n2l_soc #('):], body)
        self.assertIn("localparam bit BOOT_DMA_ENABLE = 1'b1;", core)
        self.assertIn('async_reset || !clocks_valid', core)
        self.assertNotIn('inout', core)
        for name, value in [('ICACHE_SET_ADRS_WIDTH',9),('ICACHE_WAY_WIDTH',3),
                            ('DCACHE_SET_ADRS_WIDTH',8),('DCACHE_WAY_WIDTH',2)]:
            self.assertIn(f'localparam int {name} = {value};',core)


if __name__ == '__main__':
    unittest.main()
