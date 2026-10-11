"""Independent Git-tree and byte-change challenges for new evidence reuse."""
import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.nand2linux.tools import n2l_perf, n2l_perf_history as history
from src.nand2linux.tools import n2l_perf_identity as qualification
from src.nand2linux.tools import n2l_perf_report as report
from src.nand2linux.tools.tests.test_n2l_perf_history import summary


class EvidenceReuse(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.git('init', '-q')
        for name in qualification.RUNTIME:
            self.write(name, '# audited dependency\n')
        self.write('src/nand2linux/cfg/perf.json', json.dumps({'profiles': {'16k': {'target': 'n2l_perf_linux'}}}))
        self.write(qualification.REGISTRY, json.dumps({'schema_version': 2, 'targets': {
            'n2l_perf_linux': {'kind': 'cocotb', 'top': 'soc', 'sources': ['rtl/soc.sv'],
                             'clock_hz': 25000000, 'public_depth': 1}}}))
        self.write('rtl/soc.sv', '`include "rtl/nested.vh"\nmodule soc; endmodule\n')
        self.write('rtl/nested.vh', '`include "rtl/leaf.vh"\n')
        self.write('rtl/leaf.vh', '// assertion owner\n')
        self.write('src/nand2linux/sw/sample.c', 'int main(void) { return 0; }\n')
        self.measured = self.commit('measured')
        self.run = summary(self.measured)
        self.run['identity']['windows'] = {'selected': [['shell', 251]], 'window_instret': 500000}
        self.run['identity']['measurement'] = {
            'schema': qualification.SCHEMA, 'target': 'n2l_perf_linux',
            'source_sha256': self.source()['sha256'], 'tools_sha256': '2' * 64,
            'binary_sha256': '3' * 64, 'inputs_sha256': '4' * 64,
            'windows_sha256': qualification.digest(self.run['identity']['windows']),
            'work_sha256': qualification.work_digest(self.run['identity']), 'verified_unchanged': True}
        self.record = history.build_record(pr=392, title='reuse', tldr='Same executed work.',
                                          date='2026-10-10', tiers=[(self.run, None)], host='test')

    def git(self, *args):
        return subprocess.run(['git', '-c', 'user.name=test', '-c', 'user.email=test@example.invalid',
                               *args], cwd=self.root, capture_output=True, text=True, check=True).stdout.strip()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self, message):
        self.git('add', '-A')
        self.git('commit', '-qm', message)
        return self.git('rev-parse', 'HEAD')

    def source(self, revision='HEAD'):
        return qualification.source_identity('16k', revision=revision, root=self.root)

    def test_new_record_accepts_only_outside_closure_changes(self):
        self.assertEqual(self.record['schema_version'], 3)
        self.assertEqual(history.schema_errors(self.record), [])
        self.write('wiki/explanation.md', 'A documentation correction.\n')
        self.write('src/nand2linux/tools/tests/test_unrelated.py', '# host-only unit test\n')
        self.commit('review follow-up outside measured work')
        self.assertEqual(history.measured_source_problems(self.record, cwd=self.root), [])
        self.assertEqual(self.record['commits']['measured'], self.measured)
        self.assertEqual(self.record['tiers'][0]['head']['identity']['git_sha'], self.measured)
        self.assertLess(len(history.dumps(self.record).encode()), history.max_record_bytes(self.record))

    def test_required_closure_changes_reject_even_a_forged_new_hash(self):
        paths = ['rtl/soc.sv', 'rtl/leaf.vh', 'src/nand2linux/tools/n2l_perf_job.py',
                 'src/nand2linux/tools/n2l_perf_report.py',
                 'src/nand2linux/dv/platform/linux_driver.py',
                 'src/nand2doom/dv/core/rv32im_model.py',
                 'src/nand2doom/dv/core/rv32i_smoke_model.py',
                 'src/nand2linux/sw/sample.c', 'tools/build/requirements-dv.txt',
                 'cfg/host.json', 'src/nand2linux/cfg/shell_image.json']
        for name in paths:
            with self.subTest(path=name):
                path = self.root / name
                old = path.read_text()
                path.write_text(old + ('\n# changed\n' if name.endswith('.py') else '\n// changed\n'))
                self.commit('dependency changed')
                problems = history.measured_source_problems(self.record, cwd=self.root)
                self.assertTrue(any('closure changed' in p for p in problems), problems)
                forged = copy.deepcopy(self.record)
                forged['tiers'][0]['head']['identity']['measurement']['source_sha256'] = self.source()['sha256']
                self.assertTrue(any('reconstructed measured source' in p for p in
                                    history.measured_source_problems(forged, cwd=self.root)))
                path.write_text(old)
                self.commit('restore exact bytes')
        self.assertEqual(self.source(self.measured), self.source())

    def test_missing_dependency_and_unsupported_include_fail_closed(self):
        (self.root / 'rtl/leaf.vh').unlink()
        self.commit('missing include')
        self.assertTrue(history.measured_source_problems(self.record, cwd=self.root))
        self.write('rtl/leaf.vh', '// assertion owner\n')
        self.write('rtl/soc.sv', '`include GENERATED_INCLUDE\nmodule soc; endmodule\n')
        self.commit('dynamic include')
        with self.assertRaisesRegex(ValueError, 'nonliteral include'):
            self.source()

    def test_new_initializer_and_registry_recipe_invalidate(self):
        self.write('src/nand2linux/dv/__init__.py', 'print("new package behavior")\n')
        self.commit('new initializer')
        self.assertTrue(history.measured_source_problems(self.record, cwd=self.root))
        (self.root / 'src/nand2linux/dv/__init__.py').unlink()
        config = json.loads((self.root / qualification.REGISTRY).read_text())
        config['targets']['n2l_perf_linux']['public_depth'] = 2
        self.write(qualification.REGISTRY, json.dumps(config))
        self.commit('changed compile recipe')
        self.assertTrue(history.measured_source_problems(self.record, cwd=self.root))

    def test_malformed_unknown_and_legacy_opt_in_are_rejected(self):
        for change in ('version', 'receipt_version', 'incomplete_v1', 'missing', 'forged_list', 'work', 'legacy'):
            with self.subTest(change=change):
                record = copy.deepcopy(self.record)
                ident = record['tiers'][0]['head']['identity']
                if change == 'version': record['schema_version'] = 4
                if change == 'receipt_version': ident['measurement']['schema'] = 'n2l-perf-measurement/99'
                if change == 'incomplete_v1': ident['measurement']['schema'] = 'n2l-perf-measurement/1'
                if change == 'missing': del ident['measurement']['inputs_sha256']
                if change == 'forged_list': ident['measurement']['files'] = []
                if change == 'work': ident['seed'] += 1
                if change == 'legacy': record['schema_version'] = 2
                self.assertTrue(history.schema_errors(record) or history.record_problems(record))
        for version in (1, 2):
            old = history.build_record(pr=392, title='legacy', tldr='Legacy.', date='2026-10-10',
                                       tiers=[(summary(self.measured), None)], host='test')
            old['schema_version'] = version
            self.write('wiki/outside-history.md', 'legacy must rerun\n')
            if not (self.root / 'committed').exists():
                self.write('committed', 'marker\n')
                self.commit('docs change')
            self.assertTrue(history.measured_source_problems(old, cwd=self.root))

    def test_work_changes_and_partial_runs_cannot_be_compared_or_recorded(self):
        for key in ('image', 'workload', 'tier', 'windows', 'phase_table', 'seed'):
            changed = copy.deepcopy(self.run)
            changed['identity'][key] = 'different'
            with self.subTest(key=key), self.assertRaises(ValueError):
                report.check_same_work(self.run, changed)
        changed = copy.deepcopy(self.run)
        changed['identity']['measurement']['inputs_sha256'] = '9' * 64
        with self.assertRaisesRegex(ValueError, 'qualified measurement inputs'):
            report.check_same_work(self.run, changed)
        changed = copy.deepcopy(self.run)
        changed['identity']['partial_tier'] = True
        with self.assertRaisesRegex(ValueError, 'partial diagnostic'):
            history.build_record(pr=392, title='partial', tldr='Partial.', date='2026-10-10',
                                 tiers=[(changed, None)], host='test')

    def test_new_local_imports_and_initializers_join_closure_automatically(self):
        owner = 'src/nand2linux/tools/n2l_perf_job.py'
        self.write(owner, 'from .extra_runtime import marker\n')
        self.write('src/nand2linux/tools/extra_runtime.py', 'from .nested_runtime import marker\n')
        self.write('src/nand2linux/tools/nested_runtime.py', 'marker = 1\n')
        self.write('src/nand2linux/tools/__init__.py', 'from .initialization import ready\n')
        self.write('src/nand2linux/tools/initialization.py', 'ready = True\n')
        self.commit('new transitive imports')
        source = self.source()
        for name in ('extra_runtime', 'nested_runtime', 'initialization'):
            self.assertIn('src/nand2linux/tools/' + name + '.py', source['files'])
        self.write('src/nand2linux/tools/nested_runtime.py', 'marker = 2\n')
        self.commit('new dependency changed')
        self.assertNotEqual(source['sha256'], self.source()['sha256'])
        self.write(owner, '__import__("unknown_runtime")\n')
        self.commit('dynamic import')
        with self.assertRaisesRegex(ValueError, 'dynamic Python dependency'):
            self.source()

    def test_relative_subpackages_join_closure(self):
        self.write('src/nand2linux/tools/n2l_perf_job.py', 'from . import subpkg\n')
        self.write('src/nand2linux/tools/__init__.py', '# parent initializer\n')
        self.write('src/nand2linux/tools/subpkg/__init__.py', 'from . import nested\n')
        self.write('src/nand2linux/tools/subpkg/nested/__init__.py', 'marker = 1\n')
        self.commit('relative subpackages')
        source = self.source()
        path = 'src/nand2linux/tools/subpkg/nested/__init__.py'
        self.assertIn(path, source['files'])
        self.write(path, 'marker = 2\n')
        self.commit('subpackage changed')
        self.assertNotEqual(source['sha256'], self.source()['sha256'])

    def test_external_imports_and_runtime_inputs_fail_closed(self):
        owner = 'src/nand2linux/tools/n2l_perf_job.py'
        for code in ('import extra_runtime_package\n',
                     'from extra_runtime_package import function\n'):
            self.write(owner, code)
            self.commit('unknown external import')
            with self.assertRaisesRegex(ValueError, 'unqualified external Python dependency'):
                self.source()
        self.write(owner, 'import json\nimport cocotb\n')
        self.commit('qualified imports')
        self.source()
        registry = json.loads((self.root / qualification.REGISTRY).read_text())
        registry['targets']['n2l_perf_linux']['runtime_inputs'] = ['external.json']
        self.write(qualification.REGISTRY, json.dumps(registry))
        self.commit('unsupported runtime inputs')
        with self.assertRaisesRegex(ValueError, 'runtime_inputs'):
            self.source()

    def test_record_size_limits_are_version_specific(self):
        legacy = history.build_record(pr=392, title='legacy', tldr='Legacy.', date='2026-10-10',
                                      tiers=[(summary(self.measured), None)], host='test')
        for record, limit in ((legacy, 10000), (self.record, 14000)):
            with self.subTest(version=record['schema_version']), tempfile.TemporaryDirectory() as output:
                payload = history.dumps(record)
                self.assertLess(len(payload.encode()), limit)
                path = Path(output) / history.record_name(record)
                path.write_text(payload + ' ' * (limit - len(payload.encode())))
                self.assertEqual(history.validate_history(output), [])
                path.write_text(path.read_text() + ' ')
                self.assertTrue(any(f'exceeds {limit}' in problem
                                    for problem in history.validate_history(output)))

    def test_qualified_base_requires_receipt_work_and_source_proof(self):
        record = history.build_record(pr=392, title='base', tldr='Matched work.', date='2026-10-10',
                                      tiers=[(self.run, self.run)], host='test')
        self.assertEqual(history.record_problems(record), [])
        self.assertEqual(history.measured_source_problems(record, cwd=self.root), [])
        for key in ('measurement',):
            bad = copy.deepcopy(record)
            del bad['tiers'][0]['base']['identity'][key]
            self.assertTrue(history.record_problems(bad))
        for key in ('inputs_sha256', 'tools_sha256', 'source_sha256'):
            bad = copy.deepcopy(record)
            bad['tiers'][0]['base']['identity']['measurement'][key] = '9' * 64
            self.assertTrue(history.measured_source_problems(bad, cwd=self.root))

    def test_each_external_input_byte_is_bound(self):
        paths = {}
        for name in ('index.json', 'snap_1.json', 'snap_1.mem', 'snap_1.stub', 'snap_1.console', 'memory.hex'):
            self.write(name, 'original bytes\n')
            paths[name] = self.root / name
        before = qualification.input_identity(paths)
        for name, path in paths.items():
            with self.subTest(name=name):
                path.write_text('changed bytes\n')
                self.assertNotEqual(qualification.input_identity(paths), before)
                path.write_text('original bytes\n')
        paths['snap_1.stub'].unlink()
        with self.assertRaises(FileNotFoundError):
            qualification.input_identity(paths)

    def test_unsupported_execution_overrides_cannot_forge_seed_or_loader(self):
        for name in ('COCOTB_RANDOM_SEED', 'LIBPYTHON_LOC', 'GPI_USERS', 'PYGPI_USERS',
                     'SIM_CMD_PREFIX', 'SIM_CMD_SUFFIX', 'COCOTB_TRUST_INERTIAL_WRITES',
                     'WAVES', 'GUI', 'LD_PRELOAD', 'LD_LIBRARY_PATH', 'LD_AUDIT',
                     'DYLD_LIBRARY_PATH', 'GLIBC_TUNABLES', 'COVERAGE', 'COVERAGE_RCFILE'):
            with self.subTest(name=name), patch.dict('os.environ', {name: 'untrusted'}):
                with self.assertRaisesRegex(ValueError, 'unsupported performance execution override'):
                    qualification.tool_identity()

    def test_installed_distribution_closure_binds_transitive_bytes_and_loaded_paths(self):
        from types import SimpleNamespace
        class Distribution:
            def __init__(self, root, name, requires=()):
                self.root = root / name
                self.root.mkdir(parents=True)
                self.metadata = {'Name': name}
                self.version = '9.0'
                self.requires = requires
                self.files = ['module.py', 'METADATA']
                (self.root / 'module.py').write_text('marker = 1\n')
                (self.root / 'METADATA').write_text(json.dumps(dict(name=name, requires=requires)))
            def locate_file(self, path):
                return self.root / path
        specs = {'cocotb': ['find-libpython', 'pytest>=6'], 'find-libpython': [],
                 'jsonschema': ['referencing'], 'packaging': [],
                 'referencing': ['typing-extensions; python_version >= "3.0"',
                                 'never-installed; python_version < "0"'],
                 'typing-extensions': [], 'pytest': ['pluggy'], 'pluggy': [],
                 'optional-handler': []}
        distributions = [Distribution(self.root / 'installed', n, r) for n, r in specs.items()]
        by_name = {d.metadata['Name']: d for d in distributions}
        module = SimpleNamespace(__file__=str(by_name['optional-handler'].root / 'module.py'))
        options = dict(distributions=distributions, modules={'optional_handler': module},
                       stdlib=self.root / 'stdlib')
        before = qualification.distribution_identity(**options)
        self.assertEqual(set(before), set(specs))
        self.assertEqual(before, qualification.distribution_identity(**options))
        path = by_name['typing-extensions'].root / 'module.py'
        path.write_text('marker = 2\n')
        self.assertNotEqual(before, qualification.distribution_identity(**options))
        path.write_text('marker = 1\n')
        self.assertEqual(before, qualification.distribution_identity(**options))
        unknown = self.root / 'stdlib/site-packages/undeclared.py'
        unknown.parent.mkdir(parents=True)
        unknown.write_text('marker = 1\n')
        options['modules'] = {'undeclared': SimpleNamespace(__file__=str(unknown))}
        with self.assertRaisesRegex(ValueError, 'unqualified loaded Python module path'):
            qualification.distribution_identity(**options)
        options['modules'] = {}
        options['distributions'] = [d for d in distributions if d.metadata['Name'] != 'typing-extensions']
        with self.assertRaisesRegex(ValueError, 'unsatisfied runtime dependency'):
            qualification.distribution_identity(**options)
        options['distributions'] = distributions
        path.unlink()
        with self.assertRaisesRegex(ValueError, 'missing installed runtime file'):
            qualification.distribution_identity(**options)

    def test_same_host_runtime_guard_changes_with_host_or_runtime(self):
        before = qualification.host_runtime_identity()
        for name, value in (('node', 'different-host'), ('release', 'different-kernel'),
                            ('libc_ver', ('different-libc', 'different-version'))):
            with self.subTest(fact=name), patch.object(qualification.platform, name, return_value=value):
                self.assertNotEqual(before, qualification.host_runtime_identity())

    def test_resummarizing_cannot_preserve_old_qualification(self):
        from types import SimpleNamespace
        self.write('run.json', json.dumps({'identity': {'measurement': {}}}))
        with self.assertRaisesRegex(SystemExit, 'cannot be resummarized'):
            n2l_perf.cmd_summarize(SimpleNamespace(run=str(self.root)))

    def test_non_line_start_include_is_rejected(self):
        self.write('rtl/soc.sv', 'module soc; `include "rtl/leaf.vh"\nendmodule\n')
        self.commit('non-line-start include')
        with self.assertRaisesRegex(ValueError, 'nonliteral include'):
            self.source()

    def test_real_four_identity_record_remains_bounded(self):
        candidates = [json.loads(p.read_text()) for p in history.RECORDS.glob('*.json')]
        record = max((r for r in candidates if len(r.get('tiers', [])) == 2 and
                      all(t.get('base') for t in r['tiers'])), key=lambda r: len(history.dumps(r)))
        record['schema_version'] = 3
        for entry in record['tiers']:
            for side in ('head', 'base'):
                ident = entry[side]['identity']
                ident['measurement'] = dict(self.run['identity']['measurement'])
                ident['measurement']['work_sha256'] = qualification.record_work_digest(ident)
        self.assertEqual(history.schema_errors(record), [])
        size = len(history.dumps(record).encode())
        self.assertGreater(size, history.MAX_BYTES)
        self.assertLessEqual(size, history.max_record_bytes(record))
        with tempfile.TemporaryDirectory() as output:
            path = Path(output) / history.record_name(record)
            path.write_text(history.dumps(record))
            self.assertEqual(history.validate_history(output), [])

    def test_stale_binary_tool_and_legacy_build_are_rejected(self):
        # Byte-level executable checking uses an actual file; only the external
        # compiler installation is substituted so this guard stays CI-eligible.
        build = self.root / 'build'
        build.mkdir()
        binary = build / 'n2l_perf_fixture'
        binary.write_bytes(b'original executable')
        expected = {'source_digest': 'a' * 64, 'tools_digest': 'b' * 64}
        with patch.object(n2l_perf, 'build_qualification', return_value=expected):
            n2l_perf.stamp_build(build, 'n2l_perf_linux')
            self.assertEqual(n2l_perf.check_build(build, 'n2l_perf_linux')['schema'], 'n2l-perf-build/2')
            binary.write_bytes(b'modified executable')
            with self.assertRaisesRegex(SystemExit, 'executable identity changed'):
                n2l_perf.check_build(build, 'n2l_perf_linux')
            binary.write_bytes(b'original executable')
            stamp = json.loads((build / n2l_perf.BUILD_STAMP).read_text())
            stamp['tools_digest'] = 'c' * 64
            (build / n2l_perf.BUILD_STAMP).write_text(json.dumps(stamp))
            with self.assertRaisesRegex(SystemExit, 'different tools'):
                n2l_perf.check_build(build, 'n2l_perf_linux')
            stamp.pop('schema')
            (build / n2l_perf.BUILD_STAMP).write_text(json.dumps(stamp))
            with self.assertRaisesRegex(SystemExit, 'unsupported build qualification'):
                n2l_perf.check_build(build, 'n2l_perf_linux')
            with self.assertRaisesRegex(SystemExit, 'changed during compilation'):
                n2l_perf.stamp_build(build, 'n2l_perf_linux', expected={})


if __name__ == '__main__':
    unittest.main()
