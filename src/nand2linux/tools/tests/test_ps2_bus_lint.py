"""Exact public packed-field diagnostic disposition, not a generic loop waiver."""
import hashlib
import json
from pathlib import Path
import re
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[4]
FIXTURE = 'src/nand2linux/dv/input/n2l_ps2_bus_fixture.sv'
INNER = 'src/nand2linux/dv/input/n2l_ps2_bus_dut.sv'
CONTROL = 'src/nand2linux/dv/input/n2l_ps2_bus_lint.v'
BUS = 'src/nand2linux/rtl/other/n2l_bus.sv'
PS2 = 'src/nand2linux/rtl/other/n2l_ps2.sv'
# n2l_ps2 gates acceptance during reset and takes keyboard injection from JTAG.
# The inner DUT ties injection idle.
PINS = {FIXTURE: '0f641311900f72b5b2cba6aaa83a57ab6e75d4004db0a7598fca9ea97de78b63',
        INNER: 'b9d1200451a6c626713377f0a2a0cb6fdc85fb0308739029d388892e2f255cf6',  # ties off the eight hostwin/mailbox bus arms
        PS2: '662b683d3c97dde8f6e4e2810525e290880e24b00a2f32f44cc673d668e6bcdf',
        'src/common/rtl/macros.vh': '28e04763dc2994cf3f80185251bac85851deeeb221a1efd68687b112c6b75105',
        'src/common/rtl/assertion_macros.vh': 'cbdc717185b920eba127303a9c6466d9ac16423155f442cf00e64d83c3925210',
        CONTROL: 'c07a730813716926df1cc83c223f07369a1e3821419821399fc9ac31453b0bc0',
        BUS: '0d0afda866c615e668d391ac0729854429ade7909af95d123d27bbc842fd1150'}
NETS = ('clint_req_o', 'vga_req_o', 'host_ram_req_o', 'host_clint_req_o',
        'host_vga_req_o', 'warm_reset_req_o', 'host_warm_reset_req_o')
# The uncontrolled Verilator inventory of this closure has 314 exact subjects; the control
# waives exactly those, including the two reset/assertion subjects of the controlled run.
CLOSURE_SHA = 'e2f0a0a4556ef842b89e125d56a23b01251b49a9f0ab8dd34010094dcca0110b'


def check_closure(sources, reader):
    paths = sources + ['src/common/rtl/macros.vh', 'src/common/rtl/assertion_macros.vh']
    pins = [[p, hashlib.sha256(reader(p)).hexdigest()] for p in paths]
    assert hashlib.sha256(json.dumps(pins, separators=(',', ':')).encode()).hexdigest() == CLOSURE_SHA


def check_rules(text):
    rules = [shlex.split(line) for line in text.splitlines() if line.startswith('lint_off')]
    actual = [r for r in rules if 'UNOPTFLAT' in r]
    expected = [['lint_off', '-rule', 'UNOPTFLAT', '-file', prefix + FIXTURE,
                 '-match', "Signal unoptimizable: Circular combinational logic: "
                 "'n2l_ps2_bus_fixture." + net + "'"]
                for net in NETS if net != 'host_ram_req_o' for prefix in ('', '*/')]
    assert actual == expected
    reset = [r for r in rules if 'SYNCASYNCNET' in r]
    assert reset == [['lint_off', '-rule', 'SYNCASYNCNET', '-file', prefix + FIXTURE,
                      '-match', "Signal flopped as both synchronous and async: 'n2l_ps2_bus_fixture.reset_i'"]
                     for prefix in ('', '*/')]
    # The package helper's unused aggregate bits, in both Verilator wordings
    # (5.052 "function variable", 5.032 "signal"), exact subject and range.
    access = [r for r in rules if 'UNUSEDSIGNAL' in r and r[4].endswith('n2l_pkg.sv')]
    assert access == [['lint_off', '-rule', 'UNUSEDSIGNAL', '-file', prefix + 'src/nand2linux/rtl/core/n2l_pkg.sv',
                       '-match', f"*Bits of {kind} are not used: 'access'[67:36,31:0]*"]
                      for kind in ('function variable', 'signal') for prefix in ('', '*/')]
    assert len(rules) == 24
    return actual


def check_dag(text):
    """Extract real continuous assignments; reject intra-bundle feedback."""
    assignments = re.findall(r'\bassign\s+(\w+)\.(\w+)\s*=\s*(.*?);', text, re.S)
    for net in NETS:
        bundle = net[:-2] if net.startswith('host_') else net[:-2] + '_Q103H'
        fields = [(field, rhs) for name, field, rhs in assignments if name == bundle]
        assert len(fields) == 5 and len(dict(fields)) == 5
        own_refs = {field: re.findall(r'\b' + bundle + r'\.(\w+)', rhs)
                    for field, rhs in fields}
        if bundle == 'host_ram_req':
            # Unsupported host RAM writes have no writer. This one bundle
            # intentionally has no write-side dependency; other six retain
            # their original exact decode/lane dependency contract below.
            assert own_refs == {field: [] for field, _ in fields}
            rhs = {field: ' '.join(value.split()) for field, value in fields}
            assert rhs == dict(rd_en='host_ram && (host_mem_req.cmd == n2l_pkg::MEM_CMD_READ)',
                               wr_en="1'b0", word_idx='host_access.local_addr >> 2',
                               lane_wr_en='n2l_pkg::MEM_BYTE_EN_NONE', wr_word="'0")
            continue
        assert own_refs == {'rd_en': [], 'wr_en': [], 'word_idx': [],
                            'lane_wr_en': ['wr_en'], 'wr_word': []}
        rhs = dict(fields)
        decode = ('host_' + bundle[len('host_'):-len('_req')]
                  if net.startswith('host_') else 'core_' + bundle[:-len('_req_Q103H')] + '_Q103H')
        expected = (decode + ' && (host_mem_req.cmd == n2l_pkg::MEM_CMD_WRITE)'
                    if net.startswith('host_') else decode + ' && core_write_Q103H')
        assert ' '.join(rhs['wr_en'].split()) == expected
        access = 'host_access' if net.startswith('host_') else 'core_access_Q103H'
        assert ' '.join(rhs['lane_wr_en'].split()) == (
            bundle + '.wr_en ? ' + access + '.byte_en : n2l_pkg::MEM_BYTE_EN_NONE')


class Ps2BusLint(unittest.TestCase):
    def test_host_ram_refusal_dag_without_admission_renewal(self):
        text = (ROOT/BUS).read_text()
        check_dag(text)
        for old, new in [
                ("host_ram_req.wr_en      = 1'b0", "host_ram_req.wr_en      = host_ram"),
                ('host_ram_req.lane_wr_en = n2l_pkg::MEM_BYTE_EN_NONE', 'host_ram_req.lane_wr_en = host_access.byte_en'),
                ("host_ram_req.wr_word    = '0", 'host_ram_req.wr_word    = host_access.wr_data'),
                ('host_ram && (host_mem_req.cmd == n2l_pkg::MEM_CMD_READ)', 'host_ram'),
                ('host_ram_req.word_idx   = host_access.local_addr >> 2', 'host_ram_req.word_idx   = host_ram_req.wr_word'),
                ('host_clint && (host_mem_req.cmd == n2l_pkg::MEM_CMD_WRITE)', "1'b0")]:
            with self.subTest(old=old):
                self.assertIn(old, text)
                with self.assertRaises(AssertionError):
                    check_dag(text.replace(old,new))

    def test_reset_subject_and_source_mutants(self):
        text = (ROOT/CONTROL).read_text()
        for old, new in [('SYNCASYNCNET', 'WIDTH'), ('fixture.reset_i', 'fixture.other_reset'),
                         ("async: 'n2l", "async: '*n2l"),
                         (FIXTURE, INNER), ('*/src/', '*src/')]:
            with self.subTest(old=old), self.assertRaises(AssertionError):
                check_rules(text.replace(old, new))
        sources = {p: (ROOT/p).read_bytes() for p in PINS}
        def pins_ok(values):
            return all(hashlib.sha256(values[p]).hexdigest() == pin for p, pin in PINS.items())
        self.assertTrue(pins_ok(sources))
        for p in (FIXTURE, INNER, PS2, BUS, 'src/common/rtl/macros.vh',
                  'src/common/rtl/assertion_macros.vh'):
            self.assertFalse(pins_ok(dict(sources, **{p: sources[p] + b' '})), p)
        inner = sources[INNER].decode()
        self.assertIn('`N2A_ASSERT_ERROR(ps2_bus_fixture_request_accepted_when_presented, clk_i, reset_i,', inner)
        self.assertIn('`N2A_DFF_ARST_VAL(q, d, clk_i, reset_i, RESET)', sources[PS2].decode())

    def test_exact_pins_rules_and_field_dependencies(self):
        for path, pin in PINS.items():
            self.assertEqual(hashlib.sha256((ROOT/path).read_bytes()).hexdigest(), pin)
        check_rules((ROOT/CONTROL).read_text())
        check_dag((ROOT/BUS).read_text())

    def test_no_other_path_net_class_or_message(self):
        text = (ROOT/CONTROL).read_text()
        for old, new in [('UNOPTFLAT', 'WIDTH'), ('host_warm_reset_req_o', 'other'),
                         ('*/src/', '*src/'), ("logic: 'n2l_ps2", "logic: '*n2l_ps2"),
                         (FIXTURE, 'src/other.sv')]:
            with self.subTest(old=old), self.assertRaises(AssertionError):
                check_rules(text.replace(old, new))
        with self.assertRaises(AssertionError):
            check_rules(text + text.splitlines()[-1] + '\n')

    def test_field_feedback_and_missing_driver_rejected(self):
        text = (ROOT/BUS).read_text()
        for net in NETS:
            bundle = net[:-2] if net.startswith('host_') else net[:-2] + '_Q103H'
            changed = re.sub(r'(assign\s+' + bundle + r'\.wr_en\s*=)[^;]*;',
                             r'\1 ' + bundle + '.lane_wr_en[0];', text)
            with self.subTest(net=net), self.assertRaises(AssertionError):
                check_dag(changed)
            if bundle == 'host_ram_req':
                changed = re.sub(r'(assign\s+host_ram_req\.lane_wr_en\s*=)[^;]*;',
                                 r'\1 host_ram_req.wr_en;', text)
            else:
                changed = text.replace(bundle + '.wr_en ?', bundle + '.lane_wr_en[0] ?')
            self.assertNotEqual(changed,text)
            with self.assertRaises(AssertionError):
                check_dag(changed)

    def test_target_and_wrapper_observation_boundary(self):
        targets = json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.assertEqual([n for n, t in targets.items() if CONTROL in t['sources']],
                         ['n2l_ps2_bus_contract'])
        t = targets['n2l_ps2_bus_contract']
        reader = lambda p: (ROOT/p).read_bytes()
        check_closure(t['sources'], reader)
        for sources, read in [(t['sources'][::-1], reader), (t['sources'][:-1], reader),
                              (t['sources'], lambda p: reader(p) + b' ' )]:
            with self.assertRaises(AssertionError):
                check_closure(sources, read)
        self.assertEqual((t['sources'][0], t['top'], t['public_depth'], t['clock_hz'],
                          t['default_seed'], t['max_cycles'], t['timeout_seconds']),
                         (CONTROL, 'n2l_ps2_bus_fixture', 1, 12500000, 74, 120000, 180))
        text = (ROOT/FIXTURE).read_text()
        self.assertEqual(re.findall(r'^module (\w+)', text, re.M),
                         ['n2l_ps2_bus_fixture'])
        self.assertEqual(re.findall(r'^module (\w+)', (ROOT/INNER).read_text(), re.M),
                         ['n2l_ps2_bus_dut'])
        self.assertEqual(t['sources'][-2:], [INNER, FIXTURE])
        self.assertEqual(len(t['sources']), len(set(t['sources'])))
        top = text.split('endmodule')[0]
        pairs = re.findall(r'\.(\w+)\s*\(\s*(\w+)\s*\)', top)
        self.assertEqual(len(pairs), 47)  # CLOCK_HZ plus 46 same-name ports
        self.assertTrue(all(a == b for a, b in pairs))


if __name__ == '__main__':
    unittest.main()
