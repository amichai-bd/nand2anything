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
