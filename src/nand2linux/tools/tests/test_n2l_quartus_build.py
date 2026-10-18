"""Synthetic native reports: fail-closed gates and bench receipt refusal, no Quartus."""
import copy
import contextlib
import io
import shutil
from types import SimpleNamespace
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import n2l_quartus_build as q


class BuildGateTests(unittest.TestCase):
    def setUp(self):
        (q.ROOT / 'workdir').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=q.ROOT / 'workdir')
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name)
        self.project = self.out / 'stage/src/nand2linux/fpga'
        self.reports = self.project / 'output_files'
        self.reports.mkdir(parents=True)
        self.config = json.loads(q.CONFIG.read_text())
        self.record = dict(failures=[], input_sha256={'rtl.sv': 'a' * 64}, tools={},
                           config_sha256=q.sha(q.CONFIG), audit_sha256='b' * 64)
        self.write('compile.log', 'Info (293000): Quartus Prime Full Compilation was successful. 0 errors, 1 warnings\nWarning (10036): exact reviewed sink\n')
        self.write('audit.log', 'Info: audit complete\n')
        for suffix in ('map.rpt', 'fit.rpt', 'sta.rpt', 'asm.rpt', 'sof'):
            (self.reports / f'{q.PROJECT}.{suffix}').write_text('native artifact\n')
        (self.reports / f'{q.PROJECT}.map.rpt').write_text('; BOOT_DMA_ENABLE ; 1 ;\n')
        (self.reports / f'{q.PROJECT}.fit.summary').write_text(
            'Fitter Status : Successful - Thu Oct 15 12:00:00 2026\nDevice : EP4CE115F29C7\nTop-level Entity Name : n2l_de2_115\n')
        rows = []
        for corner in self.config['corners']:
            for clock, kinds in self.config['timing_checks'].items():
                for kind in kinds:
                    rows.append(f"Type : {corner} Model {kind} '{clock}'\nSlack : 0.125\nTNS : 0.000\n")
        (self.reports / f'{q.PROJECT}.sta.summary').write_text('\n'.join(rows))
        (self.project / 'clocks.tsv').write_text(''.join(f'{n}\t{v}\n' for n, v in self.config['clocks'].items()))
        (self.project / 'corners.tsv').write_text(''.join(f'{i}\t{m}\t{t}\n' for i, (m, t) in enumerate(self.config['audit_corners'])))
        for i in range(3):
            (self.project / f'ignored-{i}.rpt').write_text('-----\n; SDC Assignments ;\n-----\nNo constraints were ignored.\n')
            (self.project / f'ucp-{i}.rpt').write_text(''.join(f'; {k} ; 0 ; 0 ;\n' for k in ('Illegal Clocks', 'Unconstrained Clocks', 'Unconstrained Input Ports', 'Unconstrained Input Port Paths', 'Unconstrained Output Ports', 'Unconstrained Output Port Paths')))
            (self.project / f'check-{i}.rpt').write_text('source-bound diagnostic findings\n')
            (self.project / f'pulse-{i}.rpt').write_text('native pulse detail\n')
            for k in ('setup', 'hold', 'recovery', 'removal'):
                (self.project / f'paths-{i}-{k}.rpt').write_text('native path detail\n')
        (self.project / f'{q.PROJECT}.qsf').write_text('source QSF\n')
        manifest = dict(qsf=f'src/nand2linux/fpga/{q.PROJECT}.qsf',
                        files={f'src/nand2linux/fpga/{q.PROJECT}.qsf': q.sha(self.project / f'{q.PROJECT}.qsf')})
        self.write('stage/inputs.json', json.dumps(manifest))
        self.record['stage_manifest_sha256'] = q.sha(self.out / 'stage/inputs.json')
        self.acceptance = dict(schema='n2l.de2-115-acceptance.v1', review='synthetic test review only',
            input_sha256=self.record['input_sha256'], tools={}, config_sha256=self.record['config_sha256'],
            audit_sha256=self.record['audit_sha256'], warnings={'compile': ['Warning (10036): exact reviewed sink'], 'audit': []},
            check_timing_sha256={f'check-{i}.rpt': q.sha(self.project / f'check-{i}.rpt') for i in range(3)})

    def write(self, name, value):
        path = self.out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)

    def evaluate(self, acceptance=True):
        return q.evaluate(self.out, self.config, self.acceptance if acceptance else None, copy.deepcopy(self.record))

    def test_complete_synthetic_reports_and_exact_inventory_pass(self):
        result = self.evaluate()
        self.assertTrue(result['passed'], result['failures'])
        self.assertEqual(result['worst_slack_ns'], .125)
        self.assertEqual(result['sof_sha256'], q.sha(self.reports / f'{q.PROJECT}.sof'))
        self.assertIn('stage/src/nand2linux/fpga/clocks.tsv', result['report_sha256'])

    def test_missing_acceptance_preserves_evidence_but_refuses_admission(self):
        result = self.evaluate(False)
        self.assertFalse(result['passed'])
        self.assertTrue(result['fit_passed'])
        self.assertTrue(result['timing_passed'])
        self.assertFalse(result['warnings_passed'])
        self.assertIn('warning_inventory', result)
        self.assertIn('sof_sha256', result)

    def test_negative_hold_zero_exit_is_rejected(self):
        path = self.reports / f'{q.PROJECT}.sta.summary'
        path.write_text(path.read_text().replace('Slack : 0.125', 'Slack : -0.001', 1))
        self.assertFalse(self.evaluate()['timing_passed'])

    def test_missing_corner_and_nonzero_tns_are_rejected(self):
        path = self.reports / f'{q.PROJECT}.sta.summary'
        original = path.read_text()
        for text in (original.replace('TNS : 0.000', 'TNS : -0.100', 1), original.split('Type : Fast')[0]):
            path.write_text(text)
            self.assertFalse(self.evaluate()['timing_passed'])

    def test_unknown_critical_duplicate_changed_warning_rejected(self):
        for text in ('Critical Warning (1): no', 'Warning: unknown', 'Error (1): broken',
                     'Warning (10036): changed', 'Warning (10036): exact reviewed sink'):
            with self.subTest(text=text):
                baseline = (self.out / 'compile.log').read_text()
                self.write('compile.log', baseline + text + '\n')
                self.assertFalse(self.evaluate()['warnings_passed'])
                self.write('compile.log', baseline)

    def test_source_tool_or_diagnostic_change_invalidates_acceptance(self):
        for field in ('input_sha256', 'tools', 'config_sha256', 'audit_sha256', 'check_timing_sha256'):
            with self.subTest(field=field):
                original = self.acceptance[field]
                self.acceptance[field] = {'changed': True}
                self.assertFalse(self.evaluate()['warnings_passed'])
                self.acceptance[field] = original

    def test_failed_fit_missing_sof_or_wrong_device_rejected(self):
        path = self.reports / f'{q.PROJECT}.fit.summary'
        baseline = path.read_text()
        for text in (baseline.replace('Successful', 'Failed'), baseline.replace('EP4CE115F29C7', '10M50')):
            path.write_text(text)
            self.assertFalse(self.evaluate()['fit_passed'])
        path.write_text(baseline)
        (self.reports / f'{q.PROJECT}.sof').unlink()
        self.assertFalse(self.evaluate()['fit_passed'])

    def test_ignored_unconstrained_and_clock_change_rejected(self):
        for name, text in [('ignored-1.rpt', 'ignored constraint\n'), ('ucp-2.rpt', '; Setup ; 1 ; 0 ;\n'),
                           ('clocks.tsv', 'clk_50\t10\n'), ('corners.tsv', '0\tslow\t85\n')]:
            with self.subTest(name=name):
                path = self.project / name
                old = path.read_text()
                path.write_text(text)
                self.assertFalse(self.evaluate()['timing_passed'])
                path.write_text(old)

    def test_input_mutation_and_unreviewed_qsf_rewrite_rejected(self):
        path = self.project / f'{q.PROJECT}.qsf'
        path.write_text('native rewritten QSF\n')
        self.assertFalse(self.evaluate()['inputs_passed'])
        self.acceptance['post_qsf_sha256'] = q.sha(path)
        self.assertTrue(self.evaluate()['inputs_passed'])

    def original_build(self):
        record = self.evaluate(False)
        record.update(schema='n2l.de2-115-build.v1', source_commit='a' * 40,
                      source_post_commit='a' * 40, source_dirty=False, source_checkout=str(q.ROOT),
                      launcher_sha256={}, tool_paths={}, boot_tools={})
        record['commands'] = [dict(name=n, result='PASS', returncode=0, leftover_owned={},
                                  unexpected_descendants=False, monitor_error=None, cancelled=False)
                              for n in ('quartus_sh-version', 'quartus_sta-version', 'boot', 'stage', 'verify', 'compile', 'audit')]
        record['evidence_sha256'] = q.artifact_hashes(self.out)
        self.write('compile.json', json.dumps(record))
        self.acceptance.update(source_commit='a' * 40, build_sha256=q.sha(self.out / 'compile.json'))
        self.write('reviewed.json', json.dumps(self.acceptance))
        return SimpleNamespace(check_build=self.out, expected_build_sha256=q.sha(self.out / 'compile.json'),
                               acceptance=self.out / 'reviewed.json')

    def qualify(self, args):
        with patch.object(q, 'source_identity', return_value='a' * 40), \
             patch.object(q.subprocess, 'run', side_effect=AssertionError('no native execution')), \
             contextlib.redirect_stdout(io.StringIO()):
            return q.check_build(args)

    def test_offline_qualification_preserves_failed_original(self):
        args = self.original_build()
        before = (self.out / 'compile.json').read_bytes()
        self.assertEqual(self.qualify(args), 0)
        self.assertEqual(before, (self.out / 'compile.json').read_bytes())
        self.assertFalse(json.loads(before)['passed'])
        self.assertTrue(json.loads((self.out / 'qualification.json').read_text())['passed'])
        with self.assertRaises(FileExistsError):
            self.qualify(args)

    def test_offline_mutated_report_sof_input_or_inventory_rejected(self):
        args = self.original_build()
        for path in (self.project / 'check-1.rpt', self.reports / f'{q.PROJECT}.sof',
                     self.project / f'{q.PROJECT}.qsf', self.out / 'stage/inputs.json'):
            with self.subTest(path=path.name):
                before = path.read_bytes()
                path.write_bytes(before + b'changed')
                self.assertEqual(self.qualify(args), 1)
                path.write_bytes(before)
                (self.out / 'qualification.json').rename(self.out / ('refused-' + path.name + '.json'))
        self.acceptance['build_sha256'] = '0' * 64
        self.write('reviewed.json', json.dumps(self.acceptance))
        self.assertEqual(self.qualify(args), 1)

    def test_offline_original_pin_and_missing_report_rejected(self):
        args = self.original_build()
        args.expected_build_sha256 = '0' * 64
        with self.assertRaisesRegex(ValueError, 'caller pin'):
            self.qualify(args)
        args.expected_build_sha256 = q.sha(self.out / 'compile.json')
        (self.project / 'clocks.tsv').unlink()
        self.assertEqual(self.qualify(args), 1)

    def test_offline_failed_native_step_cannot_be_qualified(self):
        args = self.original_build()
        record = json.loads((self.out / 'compile.json').read_text())
        record['commands'][-1]['returncode'] = 1
        self.write('compile.json', json.dumps(record))
        args.expected_build_sha256 = q.sha(self.out / 'compile.json')
        self.acceptance['build_sha256'] = args.expected_build_sha256
        self.write('reviewed.json', json.dumps(self.acceptance))
        self.assertEqual(self.qualify(args), 1)

    def test_build_orchestrates_other_clean_checkout_and_retains_unqualified_fit(self):
        source = self.out / 'source'
        (source / '.git').mkdir(parents=True)
        vendor = self.out / 'quartus/bin'
        vendor.mkdir(parents=True)
        for tool in ('quartus_sh', 'quartus_sta', 'quartus_map', 'quartus_fit', 'quartus_asm', 'quartus_cdb'):
            (vendor / tool).write_text('fake executable')
        output = source / 'workdir/fit'
        args = SimpleNamespace(source_checkout=source, output=str(output), boot=None,
            timeout_seconds=5400, quartus_root=vendor.parent, acceptance=None,
            expected_source_commit='a' * 40, gcc=None, objcopy=None, dtc=None)
        calls = []
        def fake_step(name, argv, cwd, out, timeout, record):
            calls.append((name, argv, cwd))
            record['commands'].append(dict(name=name, result='PASS', returncode=0, leftover_owned={},
                unexpected_descendants=False, monitor_error=None, cancelled=False))
            if name.endswith('-version'):
                (out / f'{name}.log').write_text('Quartus Prime 25.1std.0 Build 1129')
            elif name == 'boot':
                (out / 'boot').mkdir()
                (out / 'boot/tools.json').write_text('{}')
            elif name == 'stage':
                shutil.copytree(self.out / 'stage', out / 'stage')
                manifest_hash = q.sha(out / 'stage/inputs.json')
                (out / 'stage.log').write_text(json.dumps(dict(input_sha256={'rtl.sv': 'a' * 64},
                    staged=dict(manifest_sha256=manifest_hash))))
            elif name in ('compile', 'audit'):
                shutil.copyfile(self.out / f'{name}.log', out / f'{name}.log')
        with patch.object(q, 'source_identity', return_value='a' * 40) as identity, \
             patch.object(q, 'lock_paths', return_value=[]), patch.object(q, 'run_step', side_effect=fake_step), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(q.build(args), 1)
        self.assertEqual(identity.call_count, 2)
        self.assertEqual(calls[2][1][2], str(source / 'src/nand2linux/tools/n2l_boot_build.py'))
        self.assertEqual(calls[3][1][2], str(source / 'src/nand2linux/tools/n2l_quartus.py'))
        result = json.loads((output / 'compile.json').read_text())
        self.assertEqual(result['source_commit'], 'a' * 40)
        self.assertFalse(result['passed'])
        self.assertTrue(result['fit_passed'], result['failures'])
        self.assertTrue(result['timing_passed'], result['failures'])
        self.assertIn('evidence_sha256', result)
        self.assertIn('+00:00', result['completed_utc'])

    def test_source_post_change_and_tool_change_refuse_offline(self):
        args = self.original_build()
        with patch.object(q, 'source_identity', side_effect=ValueError('source changed')), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(q.check_build(args), 1)
        (self.out / 'qualification.json').rename(self.out / 'refused-source.json')
        record = json.loads((self.out / 'compile.json').read_text())
        tool = self.out / 'fake-tool'
        tool.write_text('modified executable')
        record['tool_paths'] = {'quartus_sh': str(tool)}
        record['tools'] = {'quartus_sh': {'sha256': '0' * 64}}
        self.write('compile.json', json.dumps(record))
        args.expected_build_sha256 = q.sha(self.out / 'compile.json')
        self.acceptance['build_sha256'] = args.expected_build_sha256
        self.write('reviewed.json', json.dumps(self.acceptance))
        self.assertEqual(self.qualify(args), 1)

    def test_owned_fake_step_records_exit_failure_and_cleanup(self):
        record = {'commands': []}
        with contextlib.redirect_stdout(io.StringIO()):
            q.run_step('fake-pass', [sys.executable, '-c', 'print("fake tool")'], q.ROOT, self.out, 10, record)
            with self.assertRaisesRegex(ValueError, 'FAIL'):
                q.run_step('fake-fail', [sys.executable, '-c', 'raise SystemExit(7)'], q.ROOT, self.out, 10, record)
        self.assertEqual([c['returncode'] for c in record['commands']], [0, 7])
        self.assertTrue(all(c['leftover_owned'] == {} for c in record['commands']))
        self.assertTrue((self.out / 'steps/fake-fail/result.json').is_file())

    def test_bench_declares_all_gates_and_refuses_failed_flow(self):
        sys.path.insert(0, str(q.ROOT / 'tools/bench'))
        import synthesis
        config = json.loads((q.ROOT / 'cfg/bench.json').read_text())
        flow = config['projects']['n2l']['boards']['de2-115']['synthesis']
        self.assertEqual(flow['quartus_lock'], 'flow')
        self.assertEqual({c['key'] for c in flow['checks']},
                         {'passed', 'inputs_passed', 'fit_passed', 'timing_passed', 'warnings_passed'})
        from types import SimpleNamespace
        queue = synthesis.Queue(SimpleNamespace())
        job = SimpleNamespace(returncode=1, flow=flow)
        self.assertEqual(queue._check(job, q.ROOT), 'flow exited 1')
        self.assertFalse((self.out / 'receipt.json').exists())


if __name__ == '__main__':
    unittest.main()
