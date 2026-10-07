"""Per-PR performance history: record building and committed-history validation."""
import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from src.nand2linux.tools import n2l_perf_history as history
from src.nand2linux.tools import n2l_perf_report as report

HEAD = 'a' * 40
BASE = 'b' * 40
GROUPS = {'retire': 0.3, 'frontend': 0.4, 'dcache_miss': 0.1}


def summary(sha=HEAD, ipc=0.25, tier='fast', dirty=False, passed=True, image='d' * 64, profile='16k'):
    phase = lambda cycles, instret: {
        'cycles': cycles, 'instret': instret, 'ipc': instret / cycles if instret else None,
        'cpi': cycles / instret if instret else None,
        'cpi_group_share': GROUPS, 'cpi_class_share': {'CPI_RETIRE': 0.3, 'CPI_FE_MEM': 0.4},
        'mpki': {'icache_demand_miss': 50.0, 'dcache_read_miss': 12.5}, 'icache': {}}
    instret = 1_000_000
    return {
        'schema': report.SUMMARY_SCHEMA,
        'identity': {'git_sha': sha, 'source_dirty': dirty, 'simulator': 'Verilator 5.052', 'seed': 221,
                     'profile': profile, 'tier': tier, 'phase_table': 'c' * 64, 'python': '3.12',
                     'windows': 'snapshots', 'image': {'memory_sha256': image, 'kernel_sha256': 'e' * 64},
                     'workload': {'name': 'shell', 'sha256': 'f' * 64}},
        'run': {'host_wall_seconds': 374.0, 'passed': passed, 'tier': tier},
        'phases': {'firmware': phase(1, 0),
                   'shell': phase(int(instret / ipc), instret),
                   'user_init': phase(int(instret / ipc), instret)},
        'total': phase(int(2 * instret / ipc), 2 * instret),
        'weighted_total': {'ipc': ipc, 'cpi': 1 / ipc, 'cpi_group_share': GROUPS},
    }


def record(pr=240, date='2026-10-07', tiers=None, head=HEAD):
    tiers = tiers or [(summary(head, 0.2649), summary(BASE, 0.2297))]
    return history.build_record(pr=pr, title='n2l: SDRAM cleanup', tldr='SDRAM latency 18 -> 14 cycles.',
                                date=date, tiers=tiers, host='wsl2')


class RecordTests(unittest.TestCase):
    def test_record_is_schema_valid_small_and_copies_values(self):
        r = record(tiers=[(summary(HEAD, 0.2649), summary(BASE, 0.2297)),
                          (summary(HEAD, 0.2831, 'standard'), summary(BASE, 0.2452, 'standard'))])
        self.assertEqual(history.schema_errors(r), [])
        self.assertLess(len(history.dumps(r).encode()), history.MAX_BYTES)
        self.assertEqual(history.record_name(r), '2026-10-07-pr0240.json')
        self.assertEqual(r['commits'], {'measured': HEAD, 'base': BASE, 'merge': None})
        fast = r['tiers'][0]
        self.assertEqual(fast['head']['metrics']['weighted']['ipc'], 0.2649)
        self.assertAlmostEqual(fast['delta']['weighted_ipc_relative'], 0.2649 / 0.2297 - 1, places=3)
        self.assertNotIn('firmware', fast['head']['metrics']['phases'])  # no retired work in the window
        self.assertEqual(fast['head']['metrics']['total']['mpki']['dcache_read_miss'], 12.5)

    def test_record_without_base(self):
        r = record(tiers=[(summary(), None)])
        self.assertEqual(history.schema_errors(r), [])
        self.assertIsNone(r['commits']['base'])
        self.assertIsNone(r['tiers'][0]['delta'])

    def test_record_refuses_dirty_failed_or_disagreeing_runs(self):
        cases = {
            'dirty': [(summary(dirty=True), None)],
            'failed': [(summary(passed=False), None)],
            'base other tier': [(summary(), summary(BASE, tier='standard'))],
            'two heads': [(summary(), None), (summary('c' * 40, tier='standard'), None)],
            'standard only': [(summary(tier='standard'), None)],
            'two fast': [(summary(), None), (summary(), None)],
            'base other image': [(summary(), summary(BASE, image='9' * 64))],
            'base other profile': [(summary(), summary(BASE, profile='4k'))],
        }
        for label, tiers in cases.items():
            with self.subTest(label), self.assertRaises(ValueError):
                record(tiers=tiers)


class ValidateTests(unittest.TestCase):
    def write(self, directory, rec, name=None):
        path = Path(directory) / (name or history.record_name(rec))
        path.write_text(history.dumps(rec))
        return path

    def test_valid_history_passes(self):
        with tempfile.TemporaryDirectory() as d:
            self.write(d, record(240, '2026-10-07'))
            self.write(d, record(241, '2026-10-08', head='c' * 40))
            self.assertEqual(history.validate_history(d), [])

    def test_malformed_duplicate_and_misnamed_records_fail(self):
        good = record(240, '2026-10-07')
        broken = copy.deepcopy(good)
        broken['tiers'][0]['head']['identity']['source_dirty'] = True
        del broken['perf_tldr']
        standard_only = copy.deepcopy(good)
        standard_only['tiers'][0]['tier'] = standard_only['tiers'][0]['head']['identity']['tier'] = 'standard'
        two_fast = copy.deepcopy(good)
        two_fast['tiers'].append(copy.deepcopy(two_fast['tiers'][0]))
        other_run = copy.deepcopy(good)
        other_run['tiers'][0]['head']['identity']['git_sha'] = 'c' * 40
        no_image = copy.deepcopy(good)
        no_image['tiers'][0]['head']['identity']['image'] = {}
        cases = {
            'malformed': [(broken, None)],
            'standard only': [(standard_only, None)],
            'duplicate fast': [(two_fast, None)],
            'run is not the measured commit': [(other_run, None)],
            'missing image hash': [(no_image, None)],
            'not json': [('{', '2026-10-07-pr0240.json')],
            'duplicate pr': [(good, None), (record(240, '2026-10-08', head='c' * 40), None)],
            'duplicate head': [(good, None), (record(241, '2026-10-08'), None)],
            'bad name': [(good, '2026-10-07-pr240.json')],
            'name mismatch': [(good, '2026-10-06-pr0240.json')],
        }
        for label, files in cases.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as d:
                for rec, name in files:
                    if isinstance(rec, str):
                        (Path(d) / name).write_text(rec)
                    else:
                        self.write(d, rec, name)
                self.assertNotEqual(history.validate_history(d), [], label)

    def test_oversized_record_fails(self):
        with tempfile.TemporaryDirectory() as d:
            rec = record()
            rec['pr']['title'] = 'x' * history.MAX_BYTES
            self.write(d, rec)
            self.assertTrue(any('exceeds' in p for p in history.validate_history(d)))

    def test_committed_history_is_valid(self):
        self.assertEqual(history.validate_history(), [])


FIT_SUMMARY = """Fitter Status : Successful - Wed Oct  7 07:45:38 2026
Quartus Prime Version : 25.1std.0 Build 1129 10/21/2025 SC Lite Edition
Revision Name : n2l_de2_115
Total logic elements : 57,293 / 114,480 ( 50 % )
    Dedicated logic registers : 24,478 / 114,480 ( 21 % )
Total registers : 24478
Total memory bits : 1,526,784 / 3,981,312 ( 38 % )
"""
STA_SUMMARY = """------------------------------------------------------------
Timing Analyzer Summary
------------------------------------------------------------

Type  : Slow 1200mV 85C Model Setup 'u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[0]'
Slack : 4.652
TNS   : 0.000

Type  : Slow 1200mV 85C Model Setup 'sdram_clk'
Slack : 6.415
TNS   : 0.000

Type  : Slow 1200mV 85C Model Hold 'u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[0]'
Slack : 0.291
TNS   : 0.000

Type  : Slow 1200mV 0C Model Setup 'u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[0]'
Slack : 7.255
TNS   : 0.000

Type  : Fast 1200mV 0C Model Setup 'u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[0]'
Slack : 9.102
TNS   : 0.000
"""
FIT_RPT = "; M9Ks                                        ; 312 / 432 ( 72 % )         ;\n"
STA_RPT = """+-----------------+
; Slow 1200mV 85C Model Fmax Summary                                     ;
+------------+-----------------+----------------------------------------------------+------+
; Fmax       ; Restricted Fmax ; Clock Name                                         ; Note ;
+------------+-----------------+----------------------------------------------------+------+
; 28.47 MHz  ; 28.47 MHz       ; u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[0] ;      ;
; 101.5 MHz  ; 101.5 MHz       ; u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[2] ;      ;
+------------+-----------------+----------------------------------------------------+------+

; Slow 1200mV 0C Model Fmax Summary ;
; 31.00 MHz  ; 31.00 MHz       ; u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[0] ;      ;
"""
FIT = 'f' * 40


def quartus_dir(directory, reports=True):
    out = Path(directory)
    (out / 'n2l_de2_115.fit.summary').write_text(FIT_SUMMARY)
    (out / 'n2l_de2_115.sta.summary').write_text(STA_SUMMARY)
    if reports:
        (out / 'n2l_de2_115.fit.rpt').write_text(FIT_RPT)
        (out / 'n2l_de2_115.sta.rpt').write_text(STA_RPT)
    return out


class HardwareTests(unittest.TestCase):
    def test_parse_quartus_reports(self):
        with tempfile.TemporaryDirectory() as d:
            q = history.parse_quartus(quartus_dir(d), FIT, new_warnings=0)
        self.assertEqual((q['le'], q['regs'], q['m9k'], q['memory_bits']), (57293, 24478, 312, 1526784))
        self.assertEqual(q['slack_ns'], {'slow_1200mv_85c': 4.652, 'slow_1200mv_0c': 7.255,
                                         'fast_1200mv_0c': 9.102})  # setup only, minimum over clocks
        self.assertEqual(q['fmax_mhz'], 28.47)  # system clock, Slow 85C table
        self.assertTrue(q['version'].startswith('25.1std.0'))

    def test_parse_quartus_summaries_only_and_failed_fit(self):
        with tempfile.TemporaryDirectory() as d:
            q = history.parse_quartus(quartus_dir(d, reports=False), FIT)
            self.assertEqual((q['m9k'], q['fmax_mhz'], q['le']), (None, None, 57293))
            (Path(d) / 'n2l_de2_115.fit.summary').write_text(FIT_SUMMARY.replace('Successful', 'Failed'))
            with self.assertRaises(ValueError):
                history.parse_quartus(d, FIT)

    def test_missing_version_and_slow85_table_are_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            out = quartus_dir(d)
            (out / 'n2l_de2_115.fit.summary').write_text(
                '\n'.join(line for line in FIT_SUMMARY.splitlines() if not line.startswith('Quartus Prime Version')))
            (out / 'n2l_de2_115.sta.rpt').write_text(STA_RPT.split('\n\n', 1)[1])
            q = history.parse_quartus(out, FIT)
            self.assertIsNone(q['version'])
            self.assertIsNone(q['fmax_mhz'])
            (out / 'n2l_de2_115.fit.summary').write_text('')
            with self.assertRaises(ValueError):
                history.parse_quartus(out, FIT)

    def board(self):
        return history.board_section('e' * 40, sof_sha256='1' * 64, load_s=114.3, boot_s=41.5, donut_fps=2.24,
                                     donut_ipc_milli=466)

    def test_v1_record_upgrades_with_hardware_and_stays_valid(self):
        with tempfile.TemporaryDirectory() as d:
            q = history.parse_quartus(quartus_dir(d), FIT)
        v1 = dict(record(), schema_version=1)
        self.assertEqual(history.schema_errors(v1) + history.record_problems(v1), [])
        v2 = history.with_hardware(v1, quartus=q, board=self.board())
        self.assertEqual(v2['schema_version'], 2)
        self.assertEqual(history.schema_errors(v2) + history.record_problems(v2), [])
        self.assertEqual(v2['commits']['measured'], HEAD)  # hardware has its own measured commit
        self.assertEqual(list(v2)[-2:], ['quartus', 'board'])

    def test_record_without_tiers_is_measured_at_its_hardware(self):
        r = history.build_record(pr=224, title='n2l DE2-115', tldr='board only.', date='2026-10-06', tiers=[],
                                 host='omarchy', board=self.board())
        self.assertEqual(history.schema_errors(r) + history.record_problems(r), [])
        self.assertEqual(r['commits']['measured'], 'e' * 40)
        with self.assertRaises(ValueError):
            history.build_record(pr=224, title='t', tldr='x.', date='2026-10-06', tiers=[], host='h')

    def test_hardware_negative_cases(self):
        good = history.with_hardware(record(), board=self.board())
        def mutate(change):
            rec = copy.deepcopy(good)
            change(rec)
            return history.schema_errors(rec) + history.record_problems(rec)
        cases = {
            'v1 with board': lambda r: r.update(schema_version=1),
            'no tiers and no hardware': lambda r: (r.update(tiers=[]), r.pop('board')),
            'no tiers, measured elsewhere': lambda r: r.update(tiers=[]),
            'short board sha': lambda r: r['board'].update(measured='e' * 7),
            'fractional donut ipc': lambda r: r['board'].update(donut_ipc_milli=0.466),
            'unknown board key': lambda r: r['board'].update(donut_ipc=0.466),
            'bad sof hash': lambda r: r['board'].update(sof_sha256='xyz'),
            'unknown corner': lambda r: r.update(quartus=dict(
                measured=FIT, board='de2_115', version='25.1', le=1, regs=1, m9k=None, memory_bits=None,
                slack_ns={'slow_85c': 1.0}, fmax_mhz=None, new_warnings=None)),
            'missing quartus field': lambda r: r.update(quartus={'measured': FIT, 'board': 'de2_115'}),
        }
        for label, change in cases.items():
            with self.subTest(label):
                self.assertNotEqual(mutate(change), [], label)

    def test_history_rows_and_rendering(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as q:
            ValidateTests.write(None, d, record(240, '2026-10-07'))
            hw = history.with_hardware(record(241, '2026-10-08', head='c' * 40),
                                       quartus=history.parse_quartus(quartus_dir(q), FIT), board=self.board())
            ValidateTests.write(None, d, hw)
            rows = history.history_rows(d)
            self.assertEqual([r['pr'] for r in rows], [240, 241])
            self.assertEqual((rows[1]['fast_ipc'], rows[1]['fast_base_ipc'], rows[1]['std_ipc']),
                             (0.2649, 0.2297, None))
            self.assertEqual((rows[1]['donut_fps'], rows[1]['donut_ipc'], rows[1]['le'],
                              rows[1]['slack_slow85_ns'], rows[1]['fmax_mhz']), (2.24, 0.466, 57293, 4.652, 28.47))
            self.assertIsNone(rows[0]['le'])
            markdown = history.render_history(rows).splitlines()
            self.assertEqual(len(markdown), 4)
            self.assertTrue(markdown[2].startswith('| 240 | 2026-10-07 | 0.2297 | 0.2649 | - |'))
            csv_lines = history.render_history(rows, 'csv').splitlines()
            self.assertEqual(csv_lines[0].split(','), list(history.HISTORY_COLUMNS))
            self.assertTrue(csv_lines[2].startswith('241,2026-10-08,0.2297,0.2649,,2.24,0.466,114.3,41.5,57293,312,4.652'))


class MeasuredSourceTests(unittest.TestCase):
    """The record names the last commit without it; only history files follow."""
    def git(self, repo, *args):
        return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args], cwd=repo,
                              check=True, capture_output=True, text=True).stdout.strip()

    def test_record_commit_after_measured_source(self):
        with tempfile.TemporaryDirectory() as repo:
            self.git(repo, 'init', '-q')
            (Path(repo) / 'rtl.sv').write_text('module a; endmodule\n')
            self.git(repo, 'add', '-A')
            self.git(repo, 'commit', '-qm', 'code')
            measured = self.git(repo, 'rev-parse', 'HEAD')
            rec = record(head=measured)
            path = Path(repo) / 'wiki/perf-history/n2l/records' / history.record_name(rec)
            path.parent.mkdir(parents=True)
            path.write_text(history.dumps(rec))
            self.git(repo, 'add', '-A')
            self.git(repo, 'commit', '-qm', 'record')
            self.assertEqual(history.measured_source_problems(rec, cwd=repo), [])
            # A later code change needs a new measurement
            (Path(repo) / 'rtl.sv').write_text('module b; endmodule\n')
            self.git(repo, 'commit', '-qam', 'more code')
            self.assertTrue(history.measured_source_problems(rec, cwd=repo))
            # A commit that is not an ancestor is refused
            self.assertTrue(history.measured_source_problems(record(head='f' * 40), cwd=repo))

    def test_retroactive_record_validates_against_its_own_merge(self):
        with tempfile.TemporaryDirectory() as repo:
            self.git(repo, 'init', '-q', '-b', 'main')
            (Path(repo) / 'rtl.sv').write_text('module a; endmodule\n')
            self.git(repo, 'add', '-A')
            self.git(repo, 'commit', '-qm', 'base')
            self.git(repo, 'checkout', '-qb', 'feature')
            (Path(repo) / 'rtl.sv').write_text('module b; endmodule\n')
            self.git(repo, 'commit', '-qam', 'work')
            measured = self.git(repo, 'rev-parse', 'HEAD')
            self.git(repo, 'checkout', '-q', 'main')
            self.git(repo, 'merge', '-q', '--squash', 'feature')
            self.git(repo, 'commit', '-qm', 'n2l: feature (#253)')
            merge = self.git(repo, 'rev-parse', 'HEAD')
            retro = history.build_record(pr=253, title='t', tldr='x', date='2026-10-06', host='wsl2',
                                         tiers=[(summary(measured), None)], merge=merge, provenance='retroactive')
            self.assertEqual(history.schema_errors(retro), [])
            self.assertEqual(history.retroactive_problems(retro, 'main', cwd=repo), [])
            # The same measurement as a live record fails: its head is not on main
            live = dict(retro, provenance='pr')
            self.assertTrue(history.measured_source_problems(live, 'main', cwd=repo))
            # Another PR's merge, a missing merge, or an unknown head are refused
            self.assertTrue(history.retroactive_problems(dict(retro, pr=dict(retro['pr'], number=254)), 'main', cwd=repo))
            self.assertTrue(history.retroactive_problems(
                dict(retro, commits=dict(retro['commits'], measured='f' * 40)), 'main', cwd=repo))
            no_merge = dict(retro, commits=dict(retro['commits'], merge=None))
            self.assertTrue(history.schema_errors(no_merge))


if __name__ == '__main__':
    unittest.main()
