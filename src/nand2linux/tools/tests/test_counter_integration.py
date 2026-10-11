"""Runtime-capture admission rejects incomplete, altered or mismatched proof."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from src.nand2linux.tools import n2l_counter_integration as check
from src.nand2linux.tools import n2l_perf_identity as identity
from src.nand2linux.tools.n2l_donut_check import write_runtime_manifest


class AcceptedRuntime(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.run = self.root / 'run'
        self.capture = self.run / 'guest/test'
        self.capture.mkdir(parents=True)
        self.manifest_path = self.run / 'capture241-manifest.json'
        self.state = {'cycle': 123, 'priv': 1, **check.MASKS}
        (self.capture / 'snap_241.state').write_text(''.join(f'{k} {v:08x}\n' for k, v in self.state.items()))
        (self.capture / 'snap_241.mem').write_bytes(b'fixture memory')
        (self.capture / 'snap_241.console').write_bytes(b'fixture console')
        artifacts = {}
        for name, relative in [('donut', 'src/nand2linux/sw/demos/donut.c'),
                               ('access', 'src/nand2linux/dv/pmon/counter_access.c')]:
            source = self.root / relative
            source.parent.mkdir(parents=True, exist_ok=True)
            source.write_bytes(name.encode())
            elf = self.run / (name + '.elf')
            elf.write_bytes((name + ' ELF fixture').encode())
            artifacts[name] = dict(path=str(elf), sha256=self.sha(elf), source_sha256=self.sha(source))
        self.capture_meta = dict(index=241, cycle=123, next_command=7, phase=0)
        guest = dict(passed=True, cycles=200, wall_seconds=1.0,
                     render_ipc=['N/A', '0.53', '0.53'], policy_values=check.POLICY,
                     counter_policy=[check.MASKS, check.MASKS], uart_before=dict(rx_drop=0, phy_error=0),
                     uart_after=dict(rx_drop=0, phy_error=0), uploads=[dict(verified=True), dict(verified=True)],
                     captures=[self.capture_meta])
        self.full = dict(passed=True, identity=dict(source_dirty=False, git_sha='a' * 40), artifacts=artifacts,
                         checks=dict(startup=dict(returncode=0, result=dict(passed=True)),
                                     guest=dict(returncode=0, result=guest)))
        self.manifest = dict(passed=True, source='a' * 40, capture=copy.deepcopy(self.capture_meta),
                             artifacts=artifacts, files={})
        for path in self.capture.iterdir():
            self.manifest['files'][path.name] = dict(bytes=path.stat().st_size, sha256=self.sha(path))

    @staticmethod
    def sha(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def seal(self):
        result = self.run / 'result.json'
        result.write_text(json.dumps(self.full))
        self.manifest['receipts'] = {'result.json': {'sha256': self.sha(result)}}
        self.manifest_path.write_text(json.dumps(self.manifest))
        return self.sha(self.manifest_path)

    def accept(self):
        return check.accepted_inputs(self.run, self.manifest_path, self.seal(), root=self.root)

    def test_valid_proof_preserves_capture_and_binds_inputs(self):
        before = {p.name: p.read_bytes() for p in self.capture.iterdir()}
        full, manifest, state, pins = self.accept()
        self.assertEqual(state, self.state)
        self.assertEqual(full['artifacts'], manifest['artifacts'])
        self.assertEqual(len(pins), 9)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.capture.iterdir()})

    def test_manifest_hash_is_required(self):
        self.seal()
        with self.assertRaisesRegex(ValueError, 'checksum'):
            check.accepted_inputs(self.run, self.manifest_path, '0' * 64, root=self.root)

    def test_full_checker_export_round_trips_through_admission(self):
        self.seal()
        path = write_runtime_manifest(self.run, self.full)
        full, _, _, _ = check.accepted_inputs(self.run, path, self.sha(path), root=self.root)
        self.assertTrue(full['passed'])

    def test_full_checker_never_exports_failure_or_missing_capture(self):
        for passed in (False, True):
            with self.subTest(passed=passed):
                self.full['passed'] = passed
                self.full['checks']['guest']['result']['captures'] = []
                with self.assertRaises(ValueError):
                    write_runtime_manifest(self.run, self.full)
                self.assertFalse(self.manifest_path.exists())

    def test_altered_full_receipt_rejected(self):
        digest = self.seal()
        (self.run / 'result.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            check.accepted_inputs(self.run, self.manifest_path, digest, root=self.root)

    def test_semantically_incomplete_proof_rejected(self):
        original = copy.deepcopy(self.full)
        mutations = [
            lambda f: f.update(passed=False),
            lambda f: f['identity'].update(source_dirty=True),
            lambda f: f['checks'].pop('startup'),
            lambda f: f['checks']['startup'].update(returncode=1),
            lambda f: f['checks']['guest']['result'].update(render_ipc=['N/A', 'N/A', '0.53']),
            lambda f: f['checks']['guest']['result'].update(policy_values={'n2l_coherent': 1}),
            lambda f: f['checks']['guest']['result'].update(counter_policy=[{}, {}]),
            lambda f: f['checks']['guest']['result']['uart_after'].update(rx_drop=1),
            lambda f: f['checks']['guest']['result']['uploads'][1].update(verified=False),
            lambda f: f['checks']['guest']['result']['captures'].append(self.capture_meta),
        ]
        for mutation in mutations:
            with self.subTest(mutation=mutations.index(mutation)):
                self.full = copy.deepcopy(original)
                mutation(self.full)
                with self.assertRaises(ValueError):
                    self.accept()

    def test_capture_corruption_rejected(self):
        (self.capture / 'snap_241.mem').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.accept()

    def test_state_metadata_mismatch_rejected_even_with_updated_file_hash(self):
        path = self.capture / 'snap_241.state'
        path.write_text(path.read_text().replace('cycle 0000007b', 'cycle 0000007c'))
        self.manifest['files'][path.name] = dict(bytes=path.stat().st_size, sha256=self.sha(path))
        with self.assertRaisesRegex(ValueError, 'state differs'):
            self.accept()

    def test_changed_product_source_rejected(self):
        (self.root / 'src/nand2linux/sw/demos/donut.c').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.accept()

    def test_foreign_capture_filename_rejected(self):
        self.manifest['files']['../../other'] = dict(bytes=0, sha256='0' * 64)
        with self.assertRaisesRegex(ValueError, 'unexpected runtime capture files'):
            self.accept()

    def test_runner_spec_mutation_fails_even_when_guest_reports_pass(self):
        driver = self.root / check.DRIVER
        driver.parent.mkdir(parents=True, exist_ok=True)
        driver.write_text('fixture driver')
        manifest_sha = self.seal()
        def git(command, **_):
            return '' if command[1] == 'status' else ('b' * 40 if command[-1] == 'HEAD^{tree}' else 'a' * 40)
        for mutate in (False, True):
            with self.subTest(mutate=mutate):
                out = self.root / 'workdir' / ('mutated' if mutate else 'unchanged')
                original_hash = []
                def runner(command, *_args):
                    spec = Path(command[command.index('--spec') + 1])
                    original_hash.append(self.sha(spec))
                    if mutate:
                        data = json.loads(spec.read_text())
                        data['max_cycles'] += 1
                        spec.write_text(json.dumps(data))
                    result = out / 'test/counter-integration.json'
                    result.parent.mkdir()
                    result.write_text(json.dumps({'passed': True}))
                    return 0, {'group': 1.0}
                with mock.patch.object(check, 'ROOT', self.root), \
                     mock.patch.object(check.subprocess, 'check_output', side_effect=git), \
                     mock.patch.object(check.perf, 'check_build', return_value={'fixture': True}), \
                     mock.patch.object(check.perf_snapshot, 'build_stub', return_value=([1, 2], 0)), \
                     mock.patch.object(check.perf, 'run_group', side_effect=runner):
                    code = check.main(['--accepted-run', str(self.run), '--capture-manifest', str(self.manifest_path),
                        '--manifest-sha256', manifest_sha, '--build-dir', str(self.root / 'build'), '--out', str(out)])
                receipt = json.loads((out / 'result.json').read_text())
                self.assertEqual(code, int(mutate))
                self.assertEqual(receipt['passed'], not mutate)
                self.assertEqual(receipt['spec_sha256'], original_hash[0])
                self.assertEqual(receipt['spec_sha256'] == receipt['spec_sha256_after'], not mutate)


class AuthoritativeClosure(unittest.TestCase):
    def test_supported_entrypoints_and_jobs_are_declared(self):
        required = {
            'src/nand2linux/tools/n2l_donut_check.py',
            'src/nand2linux/tools/n2l_counter_integration.py',
            'src/nand2linux/dv/pmon/test_donut_linux.py',
            'src/nand2linux/dv/pmon/test_counter_integration.py',
            'src/nand2linux/dv/pmon/counter_access.c',
        }
        self.assertLessEqual(required, set(identity.RUNTIME))
        closure = identity.source_identity('16k')
        self.assertLessEqual(required, set(closure['files']))
        self.assertIn('src/nand2linux/tools/n2l_workbench.py', closure['files'])


if __name__ == '__main__':
    unittest.main()
