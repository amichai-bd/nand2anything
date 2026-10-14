"""Fast source-only regression inventory contracts."""
import unittest
import ast
import json
import copy
from pathlib import Path

from tools.build.inventory import AREAS, area_for, discover, identity, has_unittest_cases, standalone


class InventoryTests(unittest.TestCase):
    def test_compile_action_is_explicit_native_only(self):
        from tools.build.build import _load_target, BuildError
        root = Path(__file__).resolve().parents[3]
        targets = json.loads((root / 'cfg/targets.json').read_text())['targets']
        for value in (None, True, [], 'synthesize'):
            raw = dict(targets['build_fixture'], regression_action=value)
            with self.subTest(value=value), self.assertRaises(BuildError):
                _load_target('probe', raw, root)
        raw = dict(targets['cocotb_fixture'], regression_action='compile')
        with self.assertRaises(BuildError):
            _load_target('probe', raw, root)
        default = _load_target('probe', targets['build_fixture'], root)
        self.assertEqual(default.regression_action, 'test')
        compiled = _load_target('probe', dict(targets['build_fixture'], regression_action='compile'), root)
        self.assertEqual(compiled.regression_action, 'compile')

    def test_standalone_checks_are_explicit_exclusive_and_unclassified(self):
        root = Path(__file__).resolve().parents[3]
        entries = standalone(root)
        self.assertEqual({item['area'] for item in entries}, {'common', 'tetris', 'mario', 'doom', 'linux'})
        self.assertTrue(all(item['level'] is None and item['physical'] is False for item in entries))
        config = json.loads((root / 'cfg/regression_actions.json').read_text())
        for field, value in [('physical', True), ('timeout_seconds', float('nan')),
                             ('timeout_seconds', True), ('argv', []), ('source', '../outside')]:
            broken = copy.deepcopy(config)
            broken['entries'][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                standalone(root, lambda path: json.dumps(broken))
        config['entries'].append(config['entries'][0])
        with self.assertRaises(ValueError):
            standalone(root, lambda path: json.dumps(config))

    def test_ownership(self):
        self.assertEqual(area_for("src/common/rtl/n2a_ram.sv"), "common")
        self.assertEqual(area_for("src/nand2linux/tools/test_boot.py"), "linux")
        self.assertEqual(area_for("tools/build/tests/test_build.py"), "infra")

    def test_freshness_checks_do_not_regenerate_or_duplicate_all(self):
        entries = standalone(Path(__file__).resolve().parents[3])
        checks = [item for item in entries if item['id'].startswith('check:diagram-freshness:')]
        self.assertEqual({item['area'] for item in checks}, {'tetris', 'mario', 'doom', 'linux'})
        for item in checks:
            self.assertEqual(item['argv'][-2:], ['check', 'nand2' + item['area']])
            self.assertNotIn('publish', item['argv'])
            self.assertNotIn('build', item['argv'])
            self.assertNotIn('all', item['argv'])

    def test_vendor_verification_declares_the_complete_input_manifest(self):
        root = Path(__file__).resolve().parents[3]
        entry = next(e for e in standalone(root) if e['id'] == 'check:linux:vendor-inputs')
        prefix = 'src/nand2linux/sw/third_party/'
        manifest = json.loads((root / (prefix + 'manifest.json')).read_text())
        expected = {prefix + row['file'] for row in manifest['files']}
        expected |= {prefix + 'manifest.json', 'src/nand2linux/cfg/software.json', 'src/nand2linux/cfg/platform.json'}
        self.assertEqual(set(entry['inputs']), expected)
        self.assertEqual(len(entry['inputs']), len(expected))
        self.assertEqual(entry['argv'][-1], 'verify')
        self.assertEqual(entry['stages'], ['verify'])
        self.assertNotIn('--output', entry['argv'])

    def test_diagram_builds_cover_each_owned_profile_without_publication(self):
        root = Path(__file__).resolve().parents[3]
        profiles = json.loads((root/'cfg/rtl_diagram.json').read_text())['projects']
        expected = {(p, n) for p, config in profiles.items() for n in config['profiles']}
        entries = [e for e in standalone(root) if e['id'].startswith('check:diagram-build:')]
        actual = set()
        for e in entries:
            argv = e['argv']
            actual.add((argv[argv.index('build')+1], argv[argv.index('--profile')+1]))
            self.assertEqual(argv[-2:], ['--workdir', '{output}'])
            self.assertNotIn('publish', argv)
            self.assertEqual(e['stages'], ['elaborate', 'render'])
            self.assertEqual(e['tools'], {'VERILATOR': 'verilator'})
            self.assertEqual(len(e['artifacts']), 2)
        self.assertEqual(actual, expected)
        self.assertEqual(len(entries), len(expected))

    def test_stable_fingerprint(self):
        self.assertEqual(identity({"a": 1, "b": 2}), identity({"b": 2, "a": 1}))
        self.assertNotEqual(identity({"seed": 1}), identity({"seed": 2}))

    def test_static_dv_unit_discovery_handles_aliases_without_importing(self):
        for source in ('import unittest as u\nclass X(u.TestCase): pass',
                       'from unittest import IsolatedAsyncioTestCase as C\nclass X(C): pass'):
            self.assertTrue(has_unittest_cases(ast.parse(source)))
        self.assertFalse(has_unittest_cases(ast.parse('import cocotb\nasync def test(dut): pass')))

    def test_dv_oracle_is_separate_from_registered_simulator_module(self):
        entries = discover(Path(__file__).resolve().parents[3])['entries']
        ids = {entry['id'] for entry in entries}
        self.assertIn('python:src/nand2linux/dv/memory/test_mmu_epoch_oracle.py', ids)
        self.assertNotIn('python:src/nand2linux/dv/memory/test_mmu_epoch.py', ids)

    def test_repository_inventory_has_no_premature_classification(self):
        result = discover(Path(__file__).resolve().parents[3])
        self.assertFalse(result["complete"])
        self.assertEqual(set(result["areas"]), set(AREAS))
        entries = result["entries"]
        package_test = next(e for e in entries if e['id'] == 'python:src/nand2linux/tools/tests/test_g2_registry.py')
        self.assertEqual(package_test['argv'][-1], 'src.nand2linux.tools.tests.test_g2_registry')
        self.assertNotIn('discover', package_test['argv'])
        self.assertEqual(len(entries), len({e["id"] for e in entries}))
        self.assertTrue(all(e["level"] is None for e in entries))
        self.assertTrue(all(e["qualification"] == "pending" for e in entries))
        compile_entries = [e for e in entries if e['id'].endswith(':compile')]
        self.assertEqual({e['id'] for e in compile_entries}, {
            'registry:common_vga_timing_640x480:compile',
            'registry:n2d_system_product:compile',
            'registry:n2d_system_product_synthesis:compile',
            'registry:n2d_asic_soc:compile',
            'registry:n2d_perf_fast:compile', 'registry:n2d_perf_sdram:compile',
            'registry:n2d_perf_fast_fst:compile', 'registry:n2d_perf_sdram_fst:compile',
            'registry:n2d_perf_fast_half:compile', 'registry:n2d_perf_sdram_half:compile'})
        for entry in compile_entries:
            self.assertEqual(entry['stages'], ['compile'])
            self.assertEqual(entry['argv'][-2], 'compile')
            self.assertNotIn(entry['id'].replace(':compile', ':test'), {e['id'] for e in entries})
        shared = next(e for e in entries if e["id"] == "registry:n2d_rv32_regfile:test")
        self.assertEqual(shared["area"], "common")
        self.assertEqual(shared["stages"], ["prepare", "compile", "test"])


if __name__ == "__main__":
    unittest.main()
