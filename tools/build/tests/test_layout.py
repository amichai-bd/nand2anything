"""Repository layout, registry composition, and operational path contracts."""
import ast
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools/build'))
import build


class RegistryCompositionTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / 'workdir/unit-tests'
        parent.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.target = json.loads((ROOT / 'cfg/targets.json').read_text())['targets']['build_fixture']

    def write(self, name, targets, **extra):
        path = self.directory / name
        path.write_text(json.dumps(dict(schema_version=2, targets=targets, **extra)))
        return path

    def test_composition_and_unchanged_cli(self):
        project = self.write('project.json', {'z_project': self.target})
        registry = self.write('root.json', {'a_shared': self.target},
                              project_registries=[str(project.relative_to(ROOT))])
        self.assertEqual(['a_shared', 'z_project'], list(build.load_targets(registry, ROOT)))
        for command in (['list'], ['plan', 'z_project', '--action', 'compile']):
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(0, build.main(['--registry', str(registry), *command], ROOT))
            self.assertIn('z_project', output.getvalue())
        self.assertFalse((self.directory / 'workdir').exists())

    def test_rejects_duplicate_targets(self):
        for shared in ({'same': self.target}, {'shared': self.target}):
            with self.subTest(shared=list(shared)):
                first = self.write('first.json', {'same': self.target})
                second = self.write('second.json', {'same': self.target})
                registry = self.write('root.json', shared, project_registries=[
                    str(p.relative_to(ROOT)) for p in (first, second)])
                with self.assertRaisesRegex(build.BuildError, 'duplicate targets'):
                    build.load_targets(registry, ROOT)

    def test_rejects_invalid_or_missing_project_registry(self):
        valid = self.write('valid.json', {'project': self.target})
        invalid = self.write('invalid.json', {'project': self.target}, unknown=True)
        nested = self.write('nested.json', {'project': self.target}, project_registries=[])
        bad_source = self.write('source.json', {'project': dict(self.target, sources=['missing.sv'])})
        bad_json = self.directory / 'bad.json'
        bad_json.write_text('{')
        relative = lambda p: str(p.relative_to(ROOT))
        cases = [None, 'not-a-list', [None], [''], ['/absolute.json'], ['../outside.json'],
                 ['file.txt'], ['workdir/missing-registry.json'], [relative(invalid)],
                 [relative(nested)], [relative(bad_source)], [relative(bad_json)],
                 [relative(valid), relative(valid)]]
        for includes in cases:
            with self.subTest(includes=includes):
                registry = self.write('root.json', {'shared': self.target}, project_registries=includes)
                with self.assertRaises(build.BuildError):
                    build.load_targets(registry, ROOT)


class RepositoryLayoutTests(unittest.TestCase):
    def test_project_categories_and_product_dv_separation(self):
        self.assert_project_layout(ROOT)

    def assert_project_layout(self, root):
        categories = {'rtl', 'dv', 'sw', 'fpga', 'tools', 'cfg', 'asic'}
        for project in (root / 'src').glob('nand2*'):
            for child in project.iterdir():
                with self.subTest(path=child.relative_to(root)):
                    if child.is_dir():
                        self.assertIn(child.name, categories)
                    else:
                        self.assertEqual('README.md', child.name)
            for source in (project / 'asic').rglob('*'):
                relative = source.relative_to(project / 'asic')
                if source.is_dir():
                    self.assertLessEqual(len(relative.parts), 3, str(source))
                elif source.is_file() and len(relative.parts) == 2:
                    # One shared design include per design: <flow>/<design>.mk.
                    self.assertEqual('.mk', source.suffix,
                                     f'only a <flow>/<design>.mk include may sit beside platforms: {source}')
                elif source.is_file():
                    self.assertEqual(4, len(relative.parts),
                                     f'ASIC inputs must use flow/platform/design: {source}')
                    self.assertIn(source.suffix, {'.mk', '.sdc', '.tcl'}, str(source))
            for source in (project / 'rtl').rglob('*'):
                if project.name in {'nand2linux', 'nand2doom'}:
                    relative = source.relative_to(project / 'rtl')
                    if source.is_dir():
                        self.assertEqual(1, len(relative.parts), f'unexpected RTL nesting: {source}')
                        self.assertIn(source.name, {'core', 'ls', 'other'}, str(source))
                    elif source.is_file():
                        self.assertEqual(2, len(relative.parts), f'product RTL must be grouped: {source}')
                        self.assertIn(relative.parts[0], {'core', 'ls', 'other'}, str(source))
                        prefix = 'n2l_' if project.name == 'nand2linux' else 'n2d_'
                        self.assertTrue(source.name.startswith(prefix), str(source))
                if source.is_file():
                    # Adapted third-party RTL keeps its licence notice beside it.
                    if source.name.startswith('LICENSE-') and source.suffix == '.txt':
                        continue
                    self.assertIn(source.suffix, {'.sv', '.svh', '.v'}, str(source))
                    self.assertNotIn('dv', source.relative_to(project).parts)
                    self.assertNotRegex(source.stem, r'(^test_|_fixture$|_fast_model$|_smoke$|_preload_)')

    def test_asic_inputs_are_scoped_and_other_categories_remain_rejected(self):
        parent = ROOT / 'workdir/unit-tests'
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as temporary:
            root = Path(temporary)
            project = root / 'src/nand2tetris'
            asic = project / 'asic'
            design = asic / 'openroad/sky130hd/hack_cpu'
            design.mkdir(parents=True)
            for name in ('config.mk', 'constraint.sdc', 'floorplan.tcl'):
                (design / name).write_text('# physical-design input\n')
            (asic / 'openroad/hack_cpu.mk').write_text('# shared design include\n')
            self.assert_project_layout(root)
            for relative in ('config.mk', 'openroad/constraint.sdc', 'openroad/hack_cpu.tcl',
                             'openroad/sky130hd/hack_cpu/rtl.sv',
                             'openroad/sky130hd/hack_cpu/test_model.py',
                             'openroad/sky130hd/hack_cpu/layout.gds',
                             'openroad/sky130hd/hack_cpu/timing.rpt',
                             'openroad/sky130hd/hack_cpu/results/generated.tcl'):
                extra = asic / relative
                extra.parent.mkdir(parents=True, exist_ok=True)
                extra.write_text('misplaced input or generated output\n')
                with self.assertRaises(AssertionError):
                    self.assert_project_layout(root)
                extra.unlink()
                if extra.parent != design and extra.parent.name == 'results':
                    extra.parent.rmdir()
            unexpected = project / 'arbitrary'
            unexpected.mkdir()
            with self.assertRaises(AssertionError):
                RepositoryLayoutTests().assert_project_layout(root)

    def test_product_rtl_rejects_misplaced_and_non_hdl_files(self):
        parent = ROOT / 'workdir/unit-tests'
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as temporary:
            root = Path(temporary)
            (root / 'src').mkdir()
            self.assert_project_layout(root)
            for project, prefix in (('nand2linux', 'n2l_'), ('nand2doom', 'n2d_')):
                rtl = root / 'src' / project / 'rtl'
                rtl.mkdir(parents=True, exist_ok=True)
                for group in ('core', 'ls', 'other'):
                    good = rtl / group / f'{prefix}valid.sv'
                    good.parent.mkdir()
                    good.write_text('module valid; endmodule\n')
                    self.assert_project_layout(root)
                    good.unlink()
                    good.parent.rmdir()
                for name in (f'nested/{prefix}bad.sv', 'core/wrong_prefix.sv',
                             f'core/deeper/{prefix}bad.sv', f'{prefix}flat.sv'):
                    extra = rtl / name
                    extra.parent.mkdir(parents=True, exist_ok=True)
                    extra.write_text('module wrong; endmodule\n')
                    with self.assertRaises(AssertionError):
                        self.assert_project_layout(root)
                    extra.unlink()
                    parent = extra.parent
                    while parent != rtl:
                        parent.rmdir()
                        parent = parent.parent
                for name in ('notes.txt', 'LICENSE-OTHER'):
                    extra = rtl / 'core' / name
                    extra.parent.mkdir(parents=True, exist_ok=True)
                    extra.write_text('not hdl\n')
                    with self.assertRaises(AssertionError):
                        self.assert_project_layout(root)
                    extra.unlink()

    def test_shared_registry_does_not_own_project_sources(self):
        raw = json.loads((ROOT / 'cfg/targets.json').read_text())
        for target in raw['targets'].values():
            self.assertFalse(any(source.startswith('src/nand2') for source in target['sources']))
        for include in raw['project_registries']:
            project = Path(include).parents[1].name
            self.assertEqual(Path('src') / project / 'cfg/targets.json', Path(include))
            targets = build.load_targets(ROOT / include, ROOT)
            for target in targets.values():
                if (project, target.name) == ('nand2doom', 'n2d_rv32_regfile'):
                    # Retained public test name after removing the rename-only
                    # RTL wrapper; this exception cannot own project hardware.
                    self.assertEqual(target.top, 'n2a_rv32_regfile')
                    self.assertEqual(target.sources, ('src/common/rtl/n2a_rv32_regfile.sv',))
                    self.assertEqual(target.test_module, 'src.common.dv.riscv.test_rv32_regfile')
                    self.assertEqual(target.testcase, 'register_file_contract')
                    continue
                self.assertTrue(any(source.startswith(f'src/{project}/') for source in target.sources))

    def test_common_rtl_is_flat_and_canonical_headers_exist(self):
        directory = ROOT / 'src/common/rtl'
        self.assertTrue(directory.is_dir())
        for header in ('macros.vh', 'assertion_macros.vh'):
            self.assertTrue((directory / header).is_file())
        for path in directory.iterdir():
            self.assertTrue(path.is_file(), str(path))
            self.assertIn(path.suffix, {'.sv', '.svh', '.vh', '.v'})
        for path in (ROOT / 'src/common').rglob('*.sv'):
            self.assertIn(path.relative_to(ROOT / 'src/common').parts[0], {'rtl', 'dv', 'fpga'})

    def test_every_target_plans_and_python_imports_resolve(self):
        targets = build.load_targets(ROOT / 'cfg/targets.json', ROOT)
        checked_modules = set()
        # CLI dispatch is covered by RegistryCompositionTests and test_build;
        # validate every real plan without reloading the whole registry per target.
        for name, target in targets.items():
            with self.subTest(target=name):
                if target.kind == 'native':
                    plan = build.make_plan(target, 'compile', 'verilator', ROOT / 'workdir', ROOT)
                    rendered = build.render_plan(plan, ROOT)
                else:
                    plan = build.make_cocotb_plan(target, 'compile', 'python3', 'verilator',
                                                 ROOT / 'workdir', ROOT, None, False)
                    rendered = build.render_cocotb_plan(plan, ROOT)
                self.assertIn(f'target: {name}', rendered)
                if target.test_module and target.test_module not in checked_modules:
                    checked_modules.add(target.test_module)
                    module = ROOT.joinpath(*target.test_module.split('.')).with_suffix('.py')
                    for node in ast.walk(ast.parse(module.read_text())):
                        if isinstance(node, ast.ImportFrom) and node.module:
                            if node.level:
                                base = module.parent
                                for _ in range(node.level - 1):
                                    base = base.parent
                                path = base.joinpath(*node.module.split('.'))
                            elif node.module.startswith('src.'):
                                path = ROOT.joinpath(*node.module.split('.'))
                            else:
                                continue
                            self.assertTrue(path.with_suffix('.py').is_file() or path.is_dir(), str(path))

    def test_local_markdown_links_and_policy_symlinks(self):
        files = subprocess.check_output(['git', 'ls-files', '--cached', '--others', '--exclude-standard'], cwd=ROOT, text=True).splitlines()
        for name in files:
            path = ROOT / name
            if path.suffix != '.md' or not path.is_file() or path.is_symlink():
                continue
            for destination in re.findall(r'\]\(([^)]+)\)', path.read_text()):
                destination = destination.split('#')[0]
                if not destination or '://' in destination or destination.startswith('mailto:'):
                    continue
                with self.subTest(document=name, destination=destination):
                    self.assertTrue((path.parent / destination).exists())
        self.assertFalse((ROOT / 'CLAUDE.md').exists())
        self.assertTrue((ROOT / '.claude/skills').is_symlink())
        self.assertEqual((ROOT / '.agents/skills').resolve(), (ROOT / '.claude/skills').resolve())
