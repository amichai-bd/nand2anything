"""Per-PR performance history: record building and committed-history validation."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from src.nand2linux.tools import n2l_perf_history as history

HEAD = 'a' * 40
BASE = 'b' * 40
GROUPS = {'retire': 0.3, 'frontend': 0.4, 'dcache_miss': 0.1}


def summary(sha=HEAD, ipc=0.25, tier='fast', dirty=False, passed=True):
    phase = lambda cycles, instret: {
        'cycles': cycles, 'instret': instret, 'ipc': instret / cycles if instret else None,
        'cpi': cycles / instret if instret else None,
        'cpi_group_share': GROUPS, 'cpi_class_share': {'CPI_RETIRE': 0.3, 'CPI_FE_MEM': 0.4},
        'mpki': {'icache_demand_miss': 50.0, 'dcache_read_miss': 12.5}, 'icache': {}}
    instret = 1_000_000
    return {
        'identity': {'git_sha': sha, 'source_dirty': dirty, 'simulator': 'Verilator 5.052', 'seed': 221,
                     'profile': '16k', 'tier': tier, 'phase_table': 'c' * 64, 'python': '3.12',
                     'image': {'memory_sha256': 'd' * 64, 'kernel_sha256': 'e' * 64},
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
        self.assertEqual(r['commits'], {'head': HEAD, 'base': BASE, 'merge': None})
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
        for tiers in ([(summary(dirty=True), None)], [(summary(passed=False), None)],
                      [(summary(), summary(BASE, tier='standard'))],
                      [(summary(), None), (summary('c' * 40, tier='standard'), None)]):
            with self.subTest(tiers=len(tiers)), self.assertRaises(ValueError):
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
        cases = {
            'malformed': [(broken, None)],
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


if __name__ == '__main__':
    unittest.main()
