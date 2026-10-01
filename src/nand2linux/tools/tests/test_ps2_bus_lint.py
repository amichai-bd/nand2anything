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
# N2L-JTAG-01 gates acceptance during reset and changes the injection owner to
# JTAG. The inner DUT still ties injection idle; fixture/bus/control are unchanged.
PINS = {FIXTURE: '54cd37beabf8ef99bd692824e9a7bca1f8a2860b86faed15d6b567752415dcd8',
        INNER: '6aaa3d5bea2515952471aab91d5fb1dc27dccdc5df3a817bdc2dcf7a86c61d5b',  # #167 ties off the eight hostwin/mailbox bus arms
        PS2: '6127fbe642d7a935a291e0a47e5e21809d27bc878c6b595a71dfe85da8e19848',
        'src/common/rtl/macros.vh': '28e04763dc2994cf3f80185251bac85851deeeb221a1efd68687b112c6b75105',
        'src/common/rtl/assertion_macros.vh': '66c8f17b5cfc7868523b03e7da0bf1dc0a82379082830c754433791ee1e2bc81',
        CONTROL: '7e3e4bb8a34d01f4faac81f86f4ede740fc5812d5f1199ecae43c5e46cf1bb6f',
        BUS: 'a3213559167f80de5fb73766d5cea86d9a3fd5326dc4b4b02de930bdf22b84b4'}
NETS = ('clint_req_o', 'vga_req_o', 'host_ram_req_o', 'host_clint_req_o',
        'host_vga_req_o', 'warm_reset_req_o', 'host_warm_reset_req_o')
# Source3035b69 uncontrolled inventory:303 exact subjects, only DECLFILENAME
# removed from the304-subject order-only experiment. Controlled behavior01
# exposed the exact reset/assertion subject later; only its two controls added.
# #161 re-pins only n2l_ps2 and the inner DUT inside this closure; #167 re-pins n2l_bus (hostwin/mailbox arms) and the inner DUT (arms tied off).
# Fresh uncontrolled before/after inventories have identical 314 subjects;
# controlled Verilator behavior passes with the existing exact rules.
CLOSURE_SHA = 'c5721e5e7ddc1a1e2a0dc2fe01d77786bf10b4887c4e1cdb3f7bfd36108d62da'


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
    assert len(rules) == 22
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
