"""Fast independent geometry and cache-initialization source contracts.

Raster output and font-address behavior are checked by n2l_vga_scanout;
this module does not pin internal counter names or cast spellings.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
WRAP = ROOT / 'src/nand2linux/rtl/ls/n2l_cache_pipe_wrap.sv'
PKG = ROOT / 'src/nand2linux/rtl/core/n2l_pkg.sv'
CACHE_PKG = ROOT / 'src/nand2linux/rtl/ls/n2l_cache_pkg.sv'


def compact(text):
    return re.sub(r'\s+', '', re.sub(r'//[^\n]*', '', text))


def check_cache_initialization(text, geometry):
    """Bind one line-wide data RAM and the per-side tag store and readiness.

    The D side sweeps its tag array after reset; the I side keeps tags and
    tree-PLRU bits in its array (never swept) and clears per-set valid flops
    in one cycle on reset or `clear`.

    This source guard complements the enabled-RAM/cache behavior tests; it
    does not infer primitive read activity or physical M9K packing.
    """
    text, geometry = compact(text), compact(geometry)
    arrays = re.findall(r'n2l_cache_array#\((.*?)\)(u_rv_cache_array_\w+)\((.*?)\);', text)
    assert len(arrays) == text.count('n2l_cache_array#(') == 2
    assert 'u_rv_cache_array_data[' not in text and text.count('u_rv_cache_array_data(') == 1, \
        'the data instance must not replicate per way'
    instances = {name: (params, ports) for params, name, ports in arrays}
    assert set(instances) == {'u_rv_cache_array_tag', 'u_rv_cache_array_data'}
    tag_params, tag_ports = instances['u_rv_cache_array_tag']
    data_params, data_ports = instances['u_rv_cache_array_data']
    for binding in ('.WORD_WIDTH(TAG_RAM_WIDTH)',
                    '.ADRS_WIDTH(SET_ADRS_WIDTH)', '.CLEAR_ON_RESET(DATA_SIDE)'):
        assert binding in tag_params
    assert '.init_done(init_done)' in tag_ports and ".clear(DATA_SIDE?clear:1'b0)" in tag_ports
    # I side: one-cycle invalidate of the per-set valid flops, no sweep
    assert 'assignvalid_reset=rst||clear;' in text
    assert 'localparamintTAG_RAM_WIDTH=DATA_SIDE?SET_WIDTH:TAGS_WIDTH+NUM_WAYS-1;' in text
    for binding in ('.WORD_WIDTH(n2l_cache_pkg::CACHE_CL_WIDTH)',
                    '.ADRS_WIDTH(DATA_ADRS_WIDTH)', ".CLEAR_ON_RESET(1'b0)"):
        assert binding in data_params
    assert '.init_done(data_init_done_unused)' in data_ports
    assert ".clear(1'b0)" in data_ports
    assert 'logicdata_init_done_unused;' in text
    assert text.count('data_init_done_unused') == 2, 'data readiness is an unused scalar sink'
    # The owning geometry: 16-byte lines; the product I-cache 512 sets x 8 ways
    # (64 KiB, physically indexed) and D-cache 256 sets x 4 ways (16 KiB, one
    # (256x4)x128 data array) whose way never exceeds a 4 KiB page. The side's set and way counts are the
    # wrap's SET_ADRS_WIDTH and WAY_WIDTH parameters.
    for declaration in ('CACHE_WORD_WIDTH=32', 'CACHE_NUM_WORDS_IN_CL=4',
                        'CACHE_NUM_BYTES_IN_CL=16', 'DCACHE_SET_ADRS_WIDTH=8', 'DCACHE_WAY_WIDTH=2',
                        'ICACHE_SET_ADRS_WIDTH=9', 'ICACHE_WAY_WIDTH=3', 'CACHE_WAY_BYTES_MAX=4096',
                        'CACHE_CL_WIDTH=CACHE_WORD_WIDTH*CACHE_NUM_WORDS_IN_CL'):
        assert 'parameterint' + declaration + ';' in geometry
    for declaration in ('parameterintSET_ADRS_WIDTH=DATA_SIDE?n2l_cache_pkg::DCACHE_SET_ADRS_WIDTH'
                        ':n2l_cache_pkg::ICACHE_SET_ADRS_WIDTH',
                        'parameterintWAY_WIDTH=DATA_SIDE?n2l_cache_pkg::DCACHE_WAY_WIDTH'
                        ':n2l_cache_pkg::ICACHE_WAY_WIDTH',
                        'localparamintDATA_ADRS_WIDTH=SET_ADRS_WIDTH+WAY_WIDTH;'):
        assert declaration in text


class VgaWidthTests(unittest.TestCase):

    def test_package_geometry_unchanged(self):
        text = PKG.read_text()
        values = dict(re.findall(r'parameter int (N2L_VGA_\w+) = (\d+);', text))
        self.assertEqual({k: values[k] for k in ('N2L_VGA_H_VISIBLE', 'N2L_VGA_H_FRONT_PORCH', 'N2L_VGA_H_SYNC', 'N2L_VGA_H_BACK_PORCH',
                                                 'N2L_VGA_V_VISIBLE', 'N2L_VGA_V_FRONT_PORCH', 'N2L_VGA_V_SYNC', 'N2L_VGA_V_BACK_PORCH',
                                                 'N2L_VGA_TEXT_COLS', 'N2L_VGA_TEXT_ROWS')},
                         {'N2L_VGA_H_VISIBLE': '640', 'N2L_VGA_H_FRONT_PORCH': '16', 'N2L_VGA_H_SYNC': '96', 'N2L_VGA_H_BACK_PORCH': '48',
                          'N2L_VGA_V_VISIBLE': '480', 'N2L_VGA_V_FRONT_PORCH': '10', 'N2L_VGA_V_SYNC': '2', 'N2L_VGA_V_BACK_PORCH': '33',
                          'N2L_VGA_TEXT_COLS': '80', 'N2L_VGA_TEXT_ROWS': '30'})
        self.assertIn("N2L_VGA_FONT_SIZE_BYTES = 32'h0000_1000", text)

    def test_data_array_init_done_sink_keeps_tag_readiness(self):
        check_cache_initialization(WRAP.read_text(), CACHE_PKG.read_text())

    def test_reject_data_reset_tag_readiness_loss_or_per_way_array(self):
        text, geometry = compact(WRAP.read_text()), compact(CACHE_PKG.read_text())
        for old, new in ((".CLEAR_ON_RESET(1'b0)", ".CLEAR_ON_RESET(1'b1)"),
                         ('.CLEAR_ON_RESET(DATA_SIDE)', ".CLEAR_ON_RESET(1'b0)"),
                         ('assignvalid_reset=rst||clear;', 'assignvalid_reset=rst;'),
                         (".clear(1'b0)", '.clear(clear)'),
                         ('.init_done(init_done)', '.init_done()'),
                         ('.init_done(data_init_done_unused)', '.init_done(init_done)'),
                         ('.init_done(data_init_done_unused)', '.init_done(data_init_done_unused[way])'),
                         ('.ADRS_WIDTH(DATA_ADRS_WIDTH)', '.ADRS_WIDTH(SET_ADRS_WIDTH)'),
                         ('CACHE_CL_WIDTH)', 'CACHE_WORD_WIDTH)'),
                         ('endmodule', 'assigninit_done=data_init_done_unused;endmodule'),
                         ('u_rv_cache_array_data(', 'u_rv_cache_array_data[3:0](')):
            self.assertIn(old, text)
            with self.subTest(old=old), self.assertRaises(AssertionError):
                check_cache_initialization(text.replace(old, new), geometry)
        for old, new in (('DCACHE_SET_ADRS_WIDTH=8', 'DCACHE_SET_ADRS_WIDTH=6'),
                         ('ICACHE_SET_ADRS_WIDTH=9', 'ICACHE_SET_ADRS_WIDTH=8'),
                         ('CACHE_WAY_BYTES_MAX=4096', 'CACHE_WAY_BYTES_MAX=8192'),
                         ('DCACHE_WAY_WIDTH=2', 'DCACHE_WAY_WIDTH=1'),
                         ('ICACHE_WAY_WIDTH=3', 'ICACHE_WAY_WIDTH=2'),
                         ('CACHE_NUM_WORDS_IN_CL=4', 'CACHE_NUM_WORDS_IN_CL=1')):
            self.assertIn(old, geometry)
            with self.subTest(old=old), self.assertRaises(AssertionError):
                check_cache_initialization(text, geometry.replace(old, new))


if __name__ == '__main__':
    unittest.main()
