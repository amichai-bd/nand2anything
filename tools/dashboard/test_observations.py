"""Durable import/history adversaries: no tool/device execution."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from observations import append, main, normalize, summaries, validate
from catalog import collect_catalog, select_rows, row


def record(**changes):
    r=dict(id='gate:integration',run_id='run-1',revision='a'*40,observed_at=None,
           recorded_at='2026-09-21T00:00:00Z',result='PASS',cache='cold',tool_profile='v5-seed85-targetA',
           evidence='retained result.json',evidence_sha256='b'*64,command='python test.py',
           scope='Historical measured wall time; run UTC unknown.',total_s=12,build_s=None,execution_s=None,metrics={'cycles':123})
    return dict(r,**changes)


class History(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[2]
        with patch('catalog.attach', return_value=[]), patch('catalog.local_runs', return_value=[]):
            cls.committed_catalog = collect_catalog(root)
        cls.committed_records = normalize(json.loads((root / 'cfg/dashboard-observations.json').read_text()))

    def committed_snapshot(self):
        # Keep test mutation isolated while sharing only read-only discovery work.
        return copy.deepcopy(self.committed_catalog)

    def setUp(self):
        # These assertions concern the committed historical import, not newer
        # machine-local runs. SQLite precedence is tested with isolated databases
        # in test_local_history; never depend on the developer's run history.
        for target in ('catalog.attach', 'catalog.local_runs'):
            isolation = patch(target, return_value=[])
            isolation.start()
            self.addCleanup(isolation.stop)

    def test_canonical_cpu_and_warm_history_is_terminal_and_distinct(self):
        records=copy.deepcopy(self.committed_records)
        items=[r for r in records if r['run_id'].startswith('issue119-retained-')]
        expected={
            'gate:c6-literal-historical':('slot102c6literalbehavior01',
                '8e3cd8f629c6e8d83b15233777424279219ff5bd','PASS',15.044,
                'dd41d49833cca33512dac03f4f5df97975603f10b98c93bc0b154c4a8b84ac8d'),
            'gate:warm-consumers-combined-historical':('slot88consumersbehavior02',
                'f8bee9121acfacd8a9b440c3646e5afa131ebd4c','FAIL',105.353,
                '3af1e3de59bf4ca295f8ec3d4b45d366c5d950762deaf9ac483bb959d2a603b2'),
            'gate:warm-consumers-response-historical':('slot88consumersresponse03',
                '26362bf3028a24d5e9bd18b850c5ab891adfbc59','PASS',103.786,
                '8993f51e2789a63a67ab2d221360b6f1966b86dcac770430eafa3bddfb747163'),
            'gate:warm-consumers-refresh-historical':('slot88consumersrefresh03',
                '26362bf3028a24d5e9bd18b850c5ab891adfbc59','PASS',102.88,
                '7fbe39cc656b29d24d4a94891f95c5a70587df23550e6ca0a875eabdee116a68'),
            'gate:c6-m-vectors-historical':('slot102c6mbehavior01',
                '949bbdd07959b9d0fbd5ece413c96f13cad5578e','PASS',17.649,
                '53cbcbd19026174089832caf15ad2973d0a4051124e7764068eb5c0303a85c1e'),
        }
        self.assertEqual(len(items),len(expected))  # no overlapping campaign aggregate
        self.assertEqual({r['id']:(r['run_id'].removeprefix('issue119-retained-'),
            r['revision'],r['result'],r['total_s'],r['evidence_sha256']) for r in items},expected)
        rows={r['id']:r for r in self.committed_snapshot()['rows']}
        for r in items:
            self.assertIsNone(r['observed_at']);self.assertEqual(r['cache'],'unknown')
            self.assertIsNone(r['build_s']);self.assertIsNone(r['execution_s'])
            self.assertGreater(r['total_s'],r['metrics']['exit_observed_s'])
            self.assertEqual(len(rows[r['id']]['observations']),1)
            self.assertIn('Whole-supervisor',r['scope'])
            self.assertIn('Manifest SHA256',r['command_provenance'])
            self.assertIn('runner SHA256',r['command_provenance'])
            self.assertEqual(append(records,r),(records,False))
            with self.assertRaises(ValueError):append(records,dict(r,total_s=0))
        combined=next(r for r in items if r['result']=='FAIL')
        self.assertIn('not TIMEOUT',combined['scope'])
        self.assertIn('cancellation RuntimeError',combined['scope'])

    def test_profile_discrimination_is_not_wrong_timing_success(self):
        items=copy.deepcopy(self.committed_records)
        records=[r for r in items if r['run_id'].startswith('issue118-retained-')]
        self.assertEqual(len(records),3)
        self.assertEqual({r['id']:r['total_s'] for r in records},{
            'gate:g5-structural-disabled-historical':26.809,
            'gate:g3-capture1-historical':5.199,
            'gate:g3-capture2-negative-historical':5.201})
        rows={r['id']:r for r in self.committed_snapshot()['rows']}
        for r in records:
            self.assertEqual(r['result'],'PASS')
            self.assertIsNone(r['observed_at'])
            self.assertEqual(r['cache'],'unknown')
            self.assertIsNone(r['build_s']);self.assertIsNone(r['execution_s'])
            self.assertEqual(len(rows[r['id']]['observations']),1)
            if 'g3-' in r['id']:
                self.assertEqual((r['metrics']['matches'],r['metrics']['mismatches']),(1,1))
                self.assertEqual(r['metrics']['clock_hz'],12500000)
                self.assertIn('EXPECTED_MISMATCH_DETECTED',r['scope'])
                self.assertIn('not wrong-timing DUT success',r['scope'])
                self.assertIn('EXPECTED_MISMATCH_DETECTED',rows[r['id']]['purpose'])

    def test_retained_build_and_scanout_case_costs(self):
        records=copy.deepcopy(self.committed_records)
        campaign=[r for r in records if r['run_id'].startswith('issue117-retained-')]
        expected={
            'c6-vga-bus-historical':4.182, 'g2-compiler-historical':.919,
            'g5-raster-historical':54.294, 'g5-palette-historical':54.294,
            'g5-runtime-disabled-historical':51.453, 'g5-color-before7-historical':52.923,
            'g5-color-after19-historical':49.789, 'g5-disable-before19-historical':53.894,
            'g5-enable-after7-historical':51.847, 'g5-reset-reacquire-historical':52.483,
        }
        self.assertEqual({r['id']:r['total_s'] for r in campaign},
                         {'gate:'+k:v for k,v in expected.items()})
        self.assertEqual(len(campaign),10)  # no additional campaign-total record
        rows={r['id']:r for r in self.committed_snapshot()['rows']}
        for r in campaign:
            self.assertEqual(r['result'],'PASS')
            self.assertEqual(r['cache'],'unknown')
            self.assertIsNone(r['observed_at'])
            self.assertIsNone(r['build_s']);self.assertIsNone(r['execution_s'])
            self.assertIn('Whole-supervisor',r['scope'])
            self.assertIn('Manifest SHA256',r['command_provenance'])
            self.assertGreater(r['total_s'],r['metrics']['exit_observed_s'])
            self.assertEqual(len(rows[r['id']]['observations']),1)
        reused=[r for r in campaign if 'reused shared binary' in r['tool_profile']]
        self.assertEqual(len(reused),6)
        self.assertEqual(len([r for r in campaign if 'first shared-build case' in r['tool_profile']]),1)
        self.assertTrue(all('not a same-test speedup' in r['scope'] for r in reused))

    def test_host_preparation_campaign_exact_modules_and_cost_boundaries(self):
        items=copy.deepcopy(self.committed_records)
        campaign=[r for r in items if r['run_id'].startswith('issue116-campaign01-')]
        expected={
            'python:tools/build/tests/test_build.py':1.762,
            'python:src/nand2linux/tools/tests/test_n2l_quartus.py':.181,
            'python:src/nand2linux/tools/tests/test_vendor_inputs.py':.141,
            'python:src/nand2linux/tools/tests/test_n2l_workbench_child_wire.py':.079,
        }
        self.assertEqual({r['id']:r['total_s'] for r in campaign},expected)
        self.assertEqual(len(campaign),4)
        rows={r['id']:r for r in self.committed_snapshot()['rows']}
        for r in campaign:
            self.assertEqual(r['revision'],'0799fff9a302aeefd7cbdfe32251cdd54146acb9')
            self.assertEqual(r['result'],'PASS')
            self.assertIsNotNone(r['observed_at'])
            self.assertEqual(r['cache'],'unknown')
            self.assertIsNone(r['build_s']);self.assertIsNone(r['execution_s'])
            self.assertGreater(r['metrics']['tests'],0)
            self.assertEqual(r['metrics']['skipped'],0)
            self.assertGreater(r['metrics']['supervised_elapsed_s'],r['total_s'])
            self.assertLessEqual(r['metrics']['unittest_reported_body_s'],r['total_s'])
            self.assertEqual(rows[r['id']]['observations'][-1]['run_id'],r['run_id'])

    def test_retained_critical_path_outcomes_and_historical_ids(self):
        rows={r['id']:r for r in self.committed_snapshot()['rows']}
        expected={
            'loader-w-historical':('FAIL',29.878),
            'loader-late-r-historical':('PASS',32.276),
            'atomic-inventory-historical':('FAIL',.716),
            'ps2-bus-historical':('PASS',2.754),
        }
        for ident,(outcome,elapsed) in expected.items():
            row=rows['gate:'+ident]
            self.assertEqual(len(row['observations']),1)
            r=row['observations'][0]
            self.assertEqual((r['result'],r['total_s']),(outcome,elapsed))
            self.assertIsNone(r['observed_at'])
            self.assertEqual(r['cache'],'unknown')
            self.assertIsNone(r['build_s']);self.assertIsNone(r['execution_s'])
            self.assertIn('Whole-supervisor',r['scope'])
            self.assertEqual(len(select_rows([row],result=outcome)),1)
        inventory=rows['gate:atomic-inventory-historical']['observations'][0]
        self.assertIn('INVENTORY_ONLY_NOT_LINT_PASS',inventory['scope'])
        self.assertEqual(inventory['metrics']['warnings'],297)
        self.assertEqual(inventory['metrics']['return_code'],1)

    def test_initial_host_campaign_exact_modules_and_cost_boundaries(self):
        items=copy.deepcopy(self.committed_records)
        campaign=[r for r in items if r['run_id'].startswith('issue114-campaign01-')]
        expected={
            'python:tools/build/tests/test_layout.py':8.496,
            'python:tools/build/tests/test_timescale_driver.py':.514,
            # Modules retired by the #102 consolidation: records keep their curated historical identity.
            'gate:host-clock-backends-historical':.056,
            'gate:host-display-arithmetic-historical':.097,
            'python:src/nand2linux/tools/tests/test_n2l_workbench_wire.py':.057,
        }
        self.assertEqual({r['id']:r['total_s'] for r in campaign},expected)
        self.assertEqual(len(campaign),5)
        rows={r['id']:r for r in self.committed_snapshot()['rows']}
        for r in campaign:
            self.assertEqual(r['revision'],'4d49a25d6fe2f868f965eb7036334e75bb01eee4')
            self.assertEqual(r['result'],'PASS')
            self.assertEqual(r['cache'],'unknown')
            self.assertIsNone(r['build_s']);self.assertIsNone(r['execution_s'])
            self.assertGreater(r['metrics']['tests'],0)
            self.assertEqual(r['metrics']['skipped'],0)
            self.assertGreater(r['metrics']['supervised_elapsed_s'],r['total_s'])
            self.assertLessEqual(r['metrics']['unittest_reported_body_s'],r['total_s'])
            self.assertEqual(rows[r['id']]['observations'][-1]['run_id'],r['run_id'])

    def test_dashboard_and_launcher_module_campaign_records(self):
        items=copy.deepcopy(self.committed_records)
        campaign=[r for r in items if r['run_id'].startswith('issue137-campaign01-')]
        expected={
            "python:tools/dashboard/test_catalog.py": 8.432,
            "python:tools/dashboard/test_dashboard.py": 22.703,
            "python:tools/dashboard/test_durations.py": 0.041,
            "python:tools/dashboard/test_launcher.py": 0.081,
            "python:tools/dashboard/test_observations.py": 2.444,
            "python:tools/dashboard/test_telemetry.py": 0.203,
            "python:tools/dashboard/test_worktrees.py": 5.471,
            "python:tools/launchers/tests/test_launchers.py": 0.466,
            "python:tools/launchers/tests/test_recipes.py": 2.971,
            "python:tools/launchers/tests/test_terminal.py": 1.215
}
        self.assertEqual({r['id']:r['total_s'] for r in campaign},expected)
        self.assertEqual(len(campaign),10)
        rows={r['id']:r for r in self.committed_snapshot()['rows']}
        for r in campaign:
            self.assertEqual(r['revision'],'785a02b1aa1a7efb02213a3eb3844ff0b1a89483')
            self.assertEqual(r['result'],'PASS')
            self.assertEqual(r['cache'],'unknown')
            self.assertIsNotNone(r['observed_at'])
            self.assertIsNone(r['build_s']);self.assertIsNone(r['execution_s'])
            self.assertGreater(r['metrics']['tests'],0)
            self.assertEqual(r['metrics']['skipped'],0)
            self.assertEqual(r['metrics']['return_code'],0)
            self.assertGreater(r['metrics']['supervised_elapsed_s'],r['total_s'])
            self.assertLessEqual(r['metrics']['unittest_reported_body_s'],r['total_s'])
            self.assertIn('exit-observed poll10ms',r['tool_profile'])
            self.assertEqual(rows[r['id']]['observations'][-1]['run_id'],r['run_id'])

    def test_every_committed_observation_resolves_to_a_catalog_row(self):
        items=copy.deepcopy(self.committed_records)
        catalog=self.committed_snapshot()
        self.assertTrue(any(r['result'] == 'FAIL' for r in items))
        self.assertTrue(any(r['id'] == 'gate:linux-image' for r in items))
        for item in items:
            self.assertIsNone(item['build_s'])
            self.assertIsNone(item['execution_s'])
        self.assertIn('unknown', ' '.join(catalog['notes']))
        self.assertFalse(any('Invalid observation' in n for n in catalog['notes']))
        ids={r['id'] for r in catalog['rows']}
        self.assertEqual(sorted({r['id'] for r in items if r['id'] not in ids}),[])
        self.assertEqual([n for n in catalog['notes'] if n.startswith('Observation target absent')],[])
        retired={'gate:host-clock-backends-historical','gate:host-display-arithmetic-historical'}
        for r in items:
            if r['id'] in retired:
                self.assertIn('retired',{x['id']:x for x in catalog['rows']}[r['id']]['name'])
                self.assertIn('-s src/nand2linux/tools/tests -p test_',r['command'])

    def test_validation_and_unknown_not_zero(self):
        self.assertIsNone(validate(record(result='incomplete',total_s=None))['total_s'])
        for change in (dict(total_s=-1),dict(total_s=float('nan')),dict(total_s=True),
                       dict(build_s=13),dict(build_s=7,execution_s=7),dict(result='success'),
                       dict(cache='maybe'),dict(revision='main'),dict(evidence_sha256='bad'),
                       dict(recorded_at='2026-09-20'),dict(recorded_at='2026-09-20T00:00:00+01:00'),
                       dict(command='/home/user/private'),dict(metrics={'bad':float('inf')}),
                       dict(extra='unvalidated'),dict(scope='\x1b[2J')):
            with self.subTest(change=change),self.assertRaises(ValueError):validate(record(**change))

    def test_dedupe_conflict_and_bounds(self):
        r=record();items,changed=append([],r);self.assertTrue(changed)
        self.assertEqual(append(items,r),(items,False))
        with self.assertRaises(ValueError):append(items,record(total_s=13))
        with self.assertRaises(ValueError):normalize([r,r])
        with self.assertRaises(ValueError):normalize([record(run_id=str(i)) for i in range(33)])
        with self.assertRaises(ValueError):normalize([record(id=str(i)) for i in range(4097)])

    def test_representative_catalog_population_fits_byte_bound(self):
        rows=self.committed_snapshot()['rows']
        self.assertGreaterEqual(len(rows),326)
        records=[record(id=r['id']) for r in rows]
        self.assertEqual(len(normalize(records)),len(rows))
        self.assertLess(len((json.dumps(records,indent=2)+'\n').encode()),1024*1024)

    def test_latest_uses_parsed_utc_not_lexical_precision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'cfg').mkdir()
            registry = dict(schema_version=2, targets=dict(sample=dict(kind='cocotb', description='sample', timeout_seconds=30)))
            (root/'cfg/targets.json').write_text(json.dumps(registry))
            records=[record(id='registry:sample:test',run_id='older',recorded_at='2026-09-21T00:00:00Z',result='FAIL',total_s=2),
                     record(id='registry:sample:test',run_id='newer',recorded_at='2026-09-21T00:00:00.5+00:00',total_s=3)]
            (root/'cfg/dashboard-observations.json').write_text(json.dumps(records))
            rows=collect_catalog(root)['rows'];item=next(r for r in rows if r['id']=='registry:sample:test')
            self.assertEqual(item['observations'][-1]['run_id'],'newer')
            self.assertEqual(select_rows([item],result='FAIL'),[])
            self.assertEqual(select_rows([item],result='PASS')[0]['observations'][-1]['total_s'],3)

    def test_comparable_groups_never_mix_unknown_failure_or_sha(self):
        records=[record(),record(run_id='two',total_s=16),record(run_id='bad',result='FAIL'),
                 record(run_id='warm',cache='warm'),record(run_id='revision',revision='c'*40),
                 record(run_id='u1',cache='unknown'),record(run_id='u2',cache='unknown')]
        groups=summaries(records)
        self.assertEqual(len(groups),6)
        self.assertEqual((groups[0]['samples'],groups[0]['median'],groups[0]['minimum'],groups[0]['maximum']),(2,14,12,16))

    def test_explicit_import_plan_hash_and_idempotent_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);metadata=d/'record.json';evidence=d/'result.json';history=d/'history.json'
            meta=record();meta.pop('evidence_sha256');metadata.write_text(json.dumps(meta))
            evidence.write_text(json.dumps(dict(verdict='FAIL',timed_out=True,elapsed_s=5.25)))
            args=['--record',str(metadata),'--evidence',str(evidence),'--history',str(history),'--import-result']
            self.assertEqual(main(args),0);self.assertFalse(history.exists())
            self.assertEqual(main(args+['--write']),0)
            original=history.read_bytes();r=json.loads(original)[0]
            self.assertEqual((r['result'],r['total_s']),('TIMEOUT',5.25))
            self.assertEqual(r['evidence_sha256'],hashlib.sha256(evidence.read_bytes()).hexdigest())
            self.assertEqual(main(args+['--write']),0);self.assertEqual(history.read_bytes(),original)
            metadata.write_text(json.dumps(dict(meta,evidence_sha256='c'*64)))
            self.assertEqual(main(args+['--write']),2);self.assertEqual(history.read_bytes(),original)
            metadata.write_text(json.dumps(meta))
            evidence.write_text('{}');self.assertEqual(main(args+['--write']),2)
            self.assertEqual(history.read_bytes(),original)

    def test_schema_file_symlink_and_fifo_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);(d/'record.json').write_text(json.dumps(record()));(d/'real').write_text('{}')
            (d/'link').symlink_to(d/'real')
            self.assertEqual(main(['--record',str(d/'record.json'),'--evidence',str(d/'link')]),2)


    def test_family_search_cannot_display_another_targets_cost(self):
        r=row('x','integration','tools/test.py')
        r['observations']=[record(tool_profile='loader',result='FAIL',total_s=20),
                           record(run_id='g2',tool_profile='cache',total_s=6)]
        selected=select_rows([r],query='loader',result='FAIL')
        self.assertEqual(len(selected),1)
        self.assertEqual(selected[0]['observations'],r['observations'][:1])
        self.assertEqual(select_rows([r],query='loader',result='PASS'),[])
        self.assertEqual(len(r['observations']),2)
        self.assertEqual(select_rows([r],result='PASS')[0]['observations'][-1]['total_s'],6)


if __name__=='__main__':unittest.main()
