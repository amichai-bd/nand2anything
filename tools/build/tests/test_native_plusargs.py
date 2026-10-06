"""Explicit native runtime arguments; never compiler switches or shell text."""
from dataclasses import asdict
import json
from pathlib import Path
import unittest

from tools.build import build, inventory

ROOT = Path(__file__).resolve().parents[3]


class NativePlusargsTests(unittest.TestCase):
    def raw(self):
        return json.loads((ROOT/'cfg/targets.json').read_text())['targets']['build_fixture']

    def test_arguments_are_test_only_and_preserve_order(self):
        raw = self.raw() | {'native_plusargs': ['+MODE=A', '+IMAGE=src/fixture.hex']}
        target = build._load_target('unit', raw, ROOT)
        plan = build.make_plan(target, 'test', '/verilator', ROOT/'workdir/plusargs-unit', ROOT)
        self.assertEqual(plan.commands[1][1:], ('+MODE=A', '+IMAGE=src/fixture.hex'))
        self.assertFalse(any(arg.startswith('+') for arg in plan.commands[0]))
        self.assertEqual(len(build.make_plan(target, 'compile', '/verilator', ROOT/'workdir/plusargs-unit', ROOT).commands), 1)

    def test_invalid_arguments_rejected(self):
        for value in ('+X', None, [None], [''], ['+'], ['--help'], ['+X\nY'], ['+X\x7f'], ['+X Y'], ['+X', '+X']):
            with self.subTest(value=value), self.assertRaises(build.BuildError):
                build._load_target('unit', self.raw() | {'native_plusargs': value}, ROOT)

    def test_cocotb_rejects_native_arguments(self):
        raw = json.loads((ROOT/'cfg/targets.json').read_text())['targets']['cocotb_fixture']
        with self.assertRaises(build.BuildError):
            build._load_target('unit', raw | {'native_plusargs': []}, ROOT)

    def test_unconfigured_target_identity_is_unchanged(self):
        target = build._load_target('build_fixture', self.raw(), ROOT)
        old = asdict(target)
        # Fields added after the identity was fixed are omitted while unset,
        # so an unconfigured target keeps its original identity
        self.assertEqual((target.native_plusargs, target.parameters), ((), ()))
        for name in ('name', 'description', 'regression_action', 'native_plusargs', 'parameters', 'trace_fst'):
            old.pop(name)
        entry = next(e for e in inventory.discover(ROOT)['entries'] if e['id'] == 'registry:build_fixture:test')
        self.assertEqual(entry['configuration_sha256'], inventory.identity(old))

    def test_trace_fst_is_native_compile_switch_only(self):
        target = build._load_target('unit', self.raw() | {'trace_fst': True}, ROOT)
        plan = build.make_plan(target, 'test', '/verilator', ROOT/'workdir/trace-unit', ROOT)
        self.assertIn('--trace-fst', plan.commands[0])
        self.assertNotIn('--trace-fst', plan.commands[1])
        plain = build._load_target('unit', self.raw(), ROOT)
        self.assertNotIn('--trace-fst', build.make_plan(plain, 'compile', '/verilator', ROOT/'workdir/trace-unit', ROOT).commands[0])
        for value in (False, 1, 'yes', None):
            with self.subTest(value=value), self.assertRaises(build.BuildError):
                build._load_target('unit', self.raw() | {'trace_fst': value}, ROOT)
        cocotb = json.loads((ROOT/'cfg/targets.json').read_text())['targets']['cocotb_fixture']
        with self.assertRaises(build.BuildError):
            build._load_target('unit', cocotb | {'trace_fst': True}, ROOT)

    def test_linux_image_binding_is_explicit(self):
        target = build.load_targets(ROOT/'cfg/targets.json', ROOT)['n2l_boot_rom_plusarg']
        self.assertEqual(target.native_plusargs, ('+BOOT_ROM_HEX=src/nand2linux/dv/other/rom_images/n2l_boot_rom_fixture.hex',))
        self.assertTrue((ROOT/target.native_plusargs[0].split('=', 1)[1]).is_file())


if __name__ == '__main__':
    unittest.main()
