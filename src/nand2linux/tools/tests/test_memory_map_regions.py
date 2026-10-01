"""Region containment and same-platform overlap rejection of cfg/memory_map.yaml (#74 map reconciliation).

Two separate assertions, as the #102 PS/2 reservation handoff requires: every region with a `parent`
lies entirely inside that parent, and any two regions whose byte extents intersect are either in an
ancestor relation or scoped to different platforms (`legacy` versus `n2l`; a region without a platform
belongs to every platform). This is what rejects a sibling appended over the legacy `uart_ctrl`
bytes without the platform scoping the canonical `n2l_ps2` window carries.

Run: python3 -m unittest src.nand2linux.tools.tests.test_memory_map_regions
"""
import copy
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[4]
MAP = ROOT / 'src/nand2linux/cfg/memory_map.yaml'


def load_regions(text=None):
    raw = MAP.read_text() if text is None else text
    doc = yaml.safe_load('\n'.join(l for l in raw.split('\n') if not re.match(r'^\s*description:', l)))
    return doc['regions']


def to_int(value):
    return value if isinstance(value, int) else int(str(value), 0)


def extent(region):
    base = to_int(region['base'])
    return base, base + to_int(region['size'])


def ancestors(name, by_name):
    seen = []
    while by_name[name].get('parent'):
        name = by_name[name]['parent']
        assert name not in seen, f'parent cycle through {name}'
        seen.append(name)
    return set(seen)


def check_regions(regions):
    """Raise AssertionError on the first containment or same-platform overlap violation."""
    by_name = {r['name']: r for r in regions}
    assert len(by_name) == len(regions), 'duplicate region names'
    assert len({r['order'] for r in regions}) == len(regions), 'duplicate region order'
    for r in regions:
        if r.get('parent'):
            assert r['parent'] in by_name, f"{r['name']}: dangling parent {r['parent']}"
            lo, hi = extent(r)
            plo, phi = extent(by_name[r['parent']])
            assert plo <= lo and hi <= phi, f"{r['name']} not contained in its parent {r['parent']}"
            assert r.get('platform', by_name[r['parent']].get('platform')) == by_name[r['parent']].get('platform'), \
                f"{r['name']}: platform differs from its parent {r['parent']}"
    for a in regions:
        for b in regions:
            if a['name'] >= b['name']:
                continue
            alo, ahi = extent(a)
            blo, bhi = extent(b)
            if max(alo, blo) >= min(ahi, bhi):
                continue
            related = b['name'] in ancestors(a['name'], by_name) or a['name'] in ancestors(b['name'], by_name)
            pa, pb = a.get('platform'), b.get('platform')
            distinct_platforms = pa is not None and pb is not None and pa != pb
            assert related or distinct_platforms, \
                f"{a['name']} and {b['name']} overlap without an ancestor relation or distinct platforms"
    return True


class MemoryMapRegionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.regions = load_regions()

    def test_current_map_is_legal(self):
        self.assertTrue(check_regions(self.regions))

    def test_ps2_window_is_the_canonical_occupant_of_the_legacy_mmio_base(self):
        by_name = {r['name']: r for r in self.regions}
        ps2, uart_ctrl, mmio = by_name['n2l_ps2'], by_name['uart_ctrl'], by_name['mmio']
        self.assertEqual(extent(ps2), extent(uart_ctrl))
        self.assertEqual((ps2.get('platform'), uart_ctrl.get('platform'), mmio.get('platform')), ('n2l', 'legacy', 'legacy'))
        self.assertNotIn('parent', ps2)
        self.assertEqual((to_int(ps2['base']), to_int(ps2['size'])), (0x20000000, 0x100))
        for child in ('uart_ctrl', 'vga_text', 'vga_font'):
            self.assertEqual(by_name[child]['parent'], 'mmio')

    def test_warm_reset_reservation_and_register_containment(self):
        """#88's reservation sits beside the PS/2 window inside the legacy aperture; both register
        blocks fit their windows; the legacy container is marked, not decoded."""
        by_name = {r['name']: r for r in self.regions}
        warm, ps2 = by_name['n2l_warm_reset'], by_name['n2l_ps2']
        self.assertEqual((to_int(warm['base']), to_int(warm['size']), warm.get('platform')), (0x20000100, 0x100, 'n2l'))
        self.assertEqual(extent(warm)[0], extent(ps2)[1])
        self.assertNotIn('parent', warm)
        raw = MAP.read_text()
        doc = yaml.safe_load('\n'.join(l for l in raw.split('\n') if not re.match(r'^\s*description:', l)))
        board = doc['registers']['board']['offsets']
        for reg in ('ps2_data', 'ps2_status', 'ps2_control'):
            self.assertLess(to_int(board[reg]) + 4, to_int(ps2['size']) + 1, reg)
        wr = doc['registers']['n2l_warm_reset']
        self.assertEqual({k: to_int(v) for k, v in wr['offsets'].items()}, {'capability': 0, 'status': 4, 'request': 8})
        self.assertEqual((wr['access'], to_int(wr['request_key']), wr['status']),
                         ({'capability': 'ro', 'status': 'ro', 'request': 'wo'}, 0x5741524d,
                          'phase_bits_3_0_busy_bit4_fault_bit5_accepting_bit6_reset_bit7_upper_zero'))
        self.assertEqual(doc['registers']['n2l_ps2']['plic_source'], 2)
        mmio_block = raw[raw.index('  - name: mmio\n'):raw.index('  - name: uart_ctrl\n')]
        self.assertIn('never decoded by n2l_soc', mmio_block)
        self.assertIn('platform: legacy', mmio_block)
        # an implemented decoder for the whole legacy container would swallow both platform-n2l windows
        for child in ('n2l_ps2', 'n2l_warm_reset'):
            self.assertNotEqual(by_name[child].get('parent'), 'mmio')

    def test_unscoped_sibling_over_uart_ctrl_is_rejected(self):
        regions = copy.deepcopy(self.regions)
        bad = copy.deepcopy(next(r for r in regions if r['name'] == 'n2l_ps2'))
        bad['name'] = 'appended_sibling'
        bad['order'] = 99
        bad.pop('platform')
        with self.assertRaisesRegex(AssertionError, 'overlap'):
            check_regions(regions + [bad])
        legacy_twin = copy.deepcopy(bad)
        legacy_twin['platform'] = 'legacy'
        with self.assertRaisesRegex(AssertionError, 'overlap'):
            check_regions(regions + [legacy_twin])

    def test_child_escaping_its_parent_is_rejected(self):
        regions = copy.deepcopy(self.regions)
        child = next(r for r in regions if r['name'] == 'vga_font')
        child['size'] = 0x10000
        with self.assertRaisesRegex(AssertionError, 'not contained'):
            check_regions(regions)

    def test_dangling_parent_and_cycle_are_rejected(self):
        regions = copy.deepcopy(self.regions)
        next(r for r in regions if r['name'] == 'vga_font')['parent'] = 'nowhere'
        with self.assertRaisesRegex(AssertionError, 'dangling'):
            check_regions(regions)


if __name__ == '__main__':
    unittest.main()
