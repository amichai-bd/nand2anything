"""Exact reviewed UART OE closure and one-target unit-control admission."""
import ast
import copy
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[4]
TARGET = 'n2l_uart_observed_overrun'
CONTROL = 'src/nand2linux/dv/other/n2l_unit_lint.v'
# The n2l_pkg.sv pin covers the hostwin/mailbox constants and address predicates.
# n2l_pkg is pinned with its memory-map provenance header; behavioral constants are part of the pin.
PINS = {
    'src/nand2linux/rtl/core/n2l_pkg.sv': 'f3f340d1533feb000ae1a6d860af7a0bed0b2777ee2c64fcb24265f79d5bba21',
    'src/nand2linux/rtl/other/n2l_uart16550.sv': 'eeb12b2d6d0fbf9e85cc634ac210731f32fcd17493ad9451b52cd22401ad1fb0',
    'src/nand2linux/dv/loader_host/n2l_uart_oe_fixture.sv': '2c4fb12d9a76862080161940df57029c50ec67b918494ccee4a396eda97cecc8',
    'src/common/rtl/macros.vh': '28e04763dc2994cf3f80185251bac85851deeeb221a1efd68687b112c6b75105',
    'src/common/rtl/assertion_macros.vh': 'cbdc717185b920eba127303a9c6466d9ac16423155f442cf00e64d83c3925210',
}
SOURCES = [CONTROL, *list(PINS)[:3]]


def check(target, read):
    from src.nand2linux.tools.tests.test_rtl_paths import check_cached_lint_control
    expected = dict(kind='cocotb', top='n2l_uart_oe_fixture', sources=SOURCES,
                    clock_hz=25000000, timeout_seconds=30,
                    test_module='src.nand2linux.dv.loader_host.test_uart_oe',
                    testcase='simultaneous_lsr_overflow', default_seed=85,
                    max_cycles=5000, public_depth=1)
    assert set(target) == set(expected) | {'description'}
    assert all(target[key] == value for key, value in expected.items())
    check_cached_lint_control(read(CONTROL).decode())
    for path, digest in PINS.items():
        assert hashlib.sha256(read(path)).hexdigest() == digest, path


class UARTRegistry(unittest.TestCase):
    def target(self):
        return json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets'][TARGET]

    def test_exact_target_and_reviewed_closure(self):
        check(self.target(), lambda p: (ROOT/p).read_bytes())

    def test_each_contract_field_negative(self):
        for key in self.target():
            if key == 'description':
                continue
            t = copy.deepcopy(self.target())
            t[key] = None
            with self.subTest(key=key), self.assertRaises(AssertionError):
                check(t, lambda p: (ROOT/p).read_bytes())
        t = self.target(); t['verilator_flags'] = ['-Wno-fatal']
        with self.assertRaises(AssertionError):
            check(t, lambda p: (ROOT/p).read_bytes())

    def test_each_source_drift_negative(self):
        for changed in PINS:
            with self.subTest(path=changed), self.assertRaises(AssertionError):
                check(self.target(), lambda p: (ROOT/p).read_bytes() + (b'\n' if p == changed else b''))

    def test_control_membership_and_watchdog(self):
        from src.nand2linux.tools.tests.test_rtl_paths import CACHED_UNIT_LINT_TARGETS
        self.assertEqual(CACHED_UNIT_LINT_TARGETS.count(('targets.json', TARGET)), 1)
        source = (ROOT/'src/nand2linux/dv/loader_host/test_uart_oe.py').read_text()
        tree = ast.parse(source)
        tests = [n.name for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.decorator_list]
        self.assertEqual(tests, ['simultaneous_lsr_overflow'])
        self.assertIn("assert cycles <= 5000", source)


if __name__ == '__main__':
    unittest.main()
