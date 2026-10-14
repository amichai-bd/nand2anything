"""Exact G2 source/control/consumer guard; no compiler or HDL invoked."""
import hashlib
import json
import re
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[4]
# Same ordered halt closure inventoried at console strict01 (4c84de42),
# admitted at1095fa0; shared per-file pins keep later drift fail-closed.
from .test_reset_reservation_lint import PINS as HALT_PINS
from .test_jtag_soc_lint import CONTROL as JTAG_SOC_LINT, ENDPOINT as JTAG_ENDPOINT
from .test_split_dq_compatibility import SPLIT_CONTROL, SOC, check_soc_controls, check_split_control


def validate(target, baseline, reader):
    assert target['sources'] == baseline['sources']
    assert (target['top'], target['test_module'], target['testcase']) == (
        'n2l_halt_fixture', 'src.nand2linux.dv.platform.test_g2_cache_events', 'canonical_cache_events')
    assert (target['clock_hz'], target['default_seed'], target['max_cycles'],
            target['timeout_seconds'], target['public_depth']) == (25000000, 85, 50000, 120, 1)
    # The halt closure's composed targets compile at 1ns/1ps (no TIMESCALEMOD mix)
    assert not target.get('runtime_inputs') and target.get('timescale') == '1ns/1ps'
    paths = target['sources'][1:] + ['src/common/rtl/macros.vh', 'src/common/rtl/assertion_macros.vh']
    # The idle-JTAG SoC lint companion (owned and pinned by test_jtag_soc_lint) follows the endpoint.
    # The historical closure order is unchanged. The new split-DQ subject
    # belongs immediately before n2l_soc, regardless of pin-map insertion order.
    expected = [p for p in HALT_PINS if p != SPLIT_CONTROL]
    expected.insert(expected.index(SOC), SPLIT_CONTROL)
    expected.insert(expected.index(JTAG_ENDPOINT) + 1, JTAG_SOC_LINT)
    check_soc_controls(target['sources'], 'src/nand2linux/dv/platform/n2l_halt_lint.v')
    check_split_control(reader(SPLIT_CONTROL))
    assert paths == expected
    for path, digest in HALT_PINS.items():
        assert hashlib.sha256(reader(path)).hexdigest() == digest, path


class G2Registry(unittest.TestCase):
    def test_rom_complete_public_bindings(self):
        public=(ROOT/'src/nand2linux/dv/platform/n2l_halt_fixture.sv').read_text()
        wrapper=(ROOT/'src/nand2linux/dv/platform/n2l_rom_shell_fixture.sv').read_text()
        def check(text):
            declaration=re.sub(r'//[^\n]*|/\*.*?\*/','',public,flags=re.S)
            declaration=declaration.split('module n2l_halt_fixture #(',1)[1]
            header=declaration.split(') (',1)[1].split(');',1)[0]
            names=[part.strip().split()[-1] for part in header.split(',') if part.strip()]
            inst=text.split('u_fixture (',1)[1].split(');',1)[0]
            bindings=re.findall(r'\.(\w+)\s*\(\s*([^()]*)\s*\)',inst)
            bindings=[(name,expression.strip()) for name,expression in bindings]
            self.assertEqual(len(bindings),len(names))
            self.assertEqual({a for a,b in bindings},set(names))
            self.assertTrue(all(expression for _,expression in bindings))
            for name in ('dv_ps2_clk','dv_ps2_data'):
                self.assertIn((name,"1'b1"),bindings)
            for name in ('rst_func','warm_busy','warm_failed','platform_ready','dram_cke_o'):
                self.assertRegex(header,r'output\s+logic\s+'+name+r'\b')
                self.assertIn((name,'unused_'+name),bindings)
                declarations=re.findall(r'\blogic\s+([^;]+);',text)
                decl=next(d for d in declarations if re.search(r'\bunused_'+name+r'\b',d))
                self.assertNotIn('[',decl)  # all five outputs are scalar logic
        check(wrapper)
        for name in ('dv_ps2_clk','dv_ps2_data'):
            with self.subTest(name=name),self.assertRaises(AssertionError):
                check(wrapper.replace(f".{name} (1'b1)",f".{name} (1'b0)"))
        for name in ('rst_func','warm_busy','warm_failed','platform_ready','dram_cke_o'):
            with self.subTest(name=name),self.assertRaises(AssertionError):
                check(wrapper.replace('.'+name+'(unused_'+name+')','.'+name+'()'))

    def test_rom_observation_sinks_match_public_widths(self):
        wrapper = (ROOT / 'src/nand2linux/dv/platform/n2l_rom_shell_fixture.sv').read_text()
        public = (ROOT / 'src/nand2linux/dv/platform/n2l_halt_fixture.sv').read_text()
        def declarations(text, prefix):
            result = {}
            for width, names in re.findall(r'logic\s*(\[\d+:\d+\])?\s+([^;\n]+)', text):
                for name in names.split(','):
                    name = name.strip()
                    if name.startswith(prefix):
                        result[name] = width or 'scalar'
            return result
        sinks = declarations(wrapper, 'unused_sdram_pin_')
        ports = declarations(public, 'sdram_pin_')
        self.assertEqual(len(sinks), 8)
        self.assertEqual({name.removeprefix('unused_'):width for name,width in sinks.items()}, ports)
        for name in ports:
            self.assertEqual(wrapper.count(f'.{name}(unused_{name})'), 1)
            self.assertNotIn(f'.{name}()', wrapper)

    def setUp(self):
        targets = json.loads((ROOT / 'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.target = targets['n2l_g2_cache_events']
        self.baseline = targets['n2l_halt_regression']
        self.reader = lambda p: (ROOT / p).read_bytes()

    def test_exact_closure_and_unchanged_control_body(self):
        validate(self.target, self.baseline, self.reader)
        from .test_rtl_paths import check_halt_lint_control
        check_halt_lint_control(self.reader(self.target['sources'][0]).decode())

    def test_changed_contract_or_source_rejected(self):
        for field, value in (('max_cycles', 50001), ('timeout_seconds', 121),
                             ('default_seed', 86), ('top', 'other'), ('public_depth', 2),
                             ('testcase', 'canonical_raster')):
            with self.subTest(field=field), self.assertRaises(AssertionError):
                validate(dict(self.target, **{field: value}), self.baseline, self.reader)
        with self.assertRaises(AssertionError):
            validate(self.target, self.baseline, lambda p: self.reader(p) + b' ')
        with self.assertRaises(AssertionError):
            validate(dict(self.target, sources=self.target['sources'][1:]), self.baseline, self.reader)

    def test_shared_closure_corruption_cannot_hide_in_baseline(self):
        sources = self.target['sources']
        moved = sources.copy()
        moved.remove(SPLIT_CONTROL)
        moved.insert(1, SPLIT_CONTROL)
        for bad in ([p for p in sources if p != SPLIT_CONTROL],
                    sources + [SPLIT_CONTROL], moved, sources + ['foreign_lint.v']):
            with self.subTest(sources=bad), self.assertRaises(AssertionError):
                validate(dict(self.target, sources=bad), dict(self.baseline, sources=bad), self.reader)
        # Source pins must still reject changes to every existing source/header.
        for path in HALT_PINS:
            with self.subTest(path=path), self.assertRaises(AssertionError):
                validate(self.target, self.baseline,
                         lambda p: self.reader(p) + (b' ' if p == path else b''))


if __name__ == '__main__':
    unittest.main()
