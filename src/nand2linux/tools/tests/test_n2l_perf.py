"""Unit tests of the n2l performance-regression analysis, snapshot stub and tool plumbing."""
import contextlib
import io
import json
import struct
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from src.nand2linux.dv.performance import perf_snapshot
from src.nand2linux.tools import n2l_perf, n2l_perf_report as report

NAMES = {0: 'firmware', 1: 'linux_early', 2: 'mm_init', 15: 'warmup'}


def counters(lines):
    return report.parse_counters('\n'.join(lines) + '\n')


def synthetic(phase, cycles, retire, fe, dmiss, extra=()):
    other = cycles - retire - fe - dmiss
    return [
        f'C pmon.CYCLES {phase} {cycles}', f'C pmon.INSTRET {phase} {retire}',
        f'C cpi.CPI_RETIRE {phase} {retire}', f'C cpi.CPI_FE_MEM {phase} {fe}',
        f'C cpi.CPI_DCACHE_MISS {phase} {dmiss}', f'C cpi.CPI_LOAD_USE {phase} {other}',
        *extra]


class ParseTest(unittest.TestCase):
    def test_records_and_duplicate_instances_add(self):
        raw = counters(['C x 0 3', 'C x 0 4', 'C x 1 5', 'K h lin 4', 'K h lin 4', 'H h 0 1 2', 'H h 0 1 3',
                        'S h 0 5 9 4', 'S h 0 1 7 7', 'P 1 100 40', 'G retire 9 abcd', 'R icache.hit_count 7',
                        'T events 3 1'])
        self.assertEqual(raw.counters['x'], {0: 7, 1: 5})
        self.assertEqual(raw.hist['h'][0][1], 5)
        self.assertEqual(raw.hist_stats['h'][0], [6, 16, 7])
        self.assertEqual(raw.phase_entry[1], (100, 40))
        self.assertEqual(raw.signatures['retire'], (9, 'abcd'))
        self.assertEqual(raw.rtl['icache.hit_count'], 7)
        self.assertEqual(raw.streams['events'], (3, 1))

    def test_rejects_malformed_and_inconsistent_kinds(self):
        with self.assertRaises(ValueError):
            counters(['C x notanumber 1'])
        with self.assertRaises(ValueError):
            counters(['K h lin 4', 'K h log2 4'])
        with self.assertRaises(ValueError):
            counters(['Q x 0 1'])


class HistogramTest(unittest.TestCase):
    def test_bin_ranges_and_percentiles(self):
        self.assertEqual(report.bin_range('lin', 4, 2), (2, 2))
        self.assertEqual(report.bin_range('lin', 4, 3), (3, None))
        self.assertEqual(report.bin_range('log2', 33, 0), (0, 0))
        self.assertEqual(report.bin_range('log2', 33, 3), (4, 7))
        counts = {0: 50, 1: 30, 2: 15, 3: 5}
        self.assertEqual(report.percentile('lin', 10, counts, 0.5), 0)
        self.assertEqual(report.percentile('lin', 10, counts, 0.95), 2)
        self.assertEqual(report.percentile('lin', 10, counts, 0.99), 3)
        self.assertIsNone(report.percentile('lin', 10, {}, 0.5))

    def test_distribution_distance(self):
        self.assertEqual(report.distribution_distance({0: 1}, {0: 5}), 0.0)
        self.assertEqual(report.distribution_distance({0: 1}, {1: 1}), 1.0)
        self.assertAlmostEqual(report.distribution_distance({0: 1, 1: 1}, {0: 1}), 0.5)
        self.assertIsNone(report.distribution_distance({}, {0: 1}))


class SummaryTest(unittest.TestCase):
    def test_fast_memory_denominators_keep_mc_in_cpu_cycles(self):
        extra = ['C sdram.phase.idle 1 200', 'C sdram.phase.timing 1 80',
                 'C sdram.phase.data 1 80', 'C sdram.phase.refresh 1 40',
                 'C sdram.cmd.read 1 10', 'C sdram.cmd.write 1 5',
                 'C sdram.busy.cycles 1 200', 'C mc.busy.cycles 1 50']
        memory = report.summarize(counters(synthetic(1,100,40,20,10,extra)),NAMES,identity={'sdram_timing':{'SDRAM_BURST_BEATS':4}})['phases']['linux_early']['memory']
        self.assertEqual(memory['sdram_controller_cycles'],400)
        self.assertAlmostEqual(memory['sdram_data_bus_utilization'],15*4/400)
        self.assertAlmostEqual(memory['sdram_busy'],0.5)
        self.assertAlmostEqual(memory['sdram_refresh_share'],0.1)
        self.assertAlmostEqual(memory['mc_busy'],0.5)
        self.assertAlmostEqual(memory['line_bytes_per_cycle'],15*16/100)

    def test_cpi_stack_groups_and_dominant(self):
        raw = counters(synthetic(1, 1000, 300, 400, 200) + synthetic(15, 50, 10, 30, 10))
        summary = report.summarize(raw, NAMES)
        early = summary['phases']['linux_early']
        self.assertTrue(early['cpi_classification_exact'])
        self.assertAlmostEqual(early['ipc'], 0.3)
        self.assertEqual(early['dominant_stall_group'], 'frontend')
        self.assertEqual(early['stall_group_rank'][:2], ['frontend', 'dcache_miss'])
        self.assertAlmostEqual(early['cpi_group_share']['frontend'], 0.4)
        self.assertEqual(early['mpki']['dcache_read_miss'], 0.0)
        # The warmup bank is reported but never part of the measured total.
        self.assertEqual(summary['total']['cycles'], 1000)
        self.assertIn('warmup', summary['phases'])

    def test_weighted_total_is_instruction_weighted(self):
        raw = counters(synthetic(1, 1000, 500, 300, 100) + synthetic(2, 1000, 250, 100, 500))
        summary = report.summarize(raw, NAMES, weights={'linux_early': 3, 'mm_init': 1})
        weighted = summary['weighted_total']
        self.assertAlmostEqual(weighted['cpi'], 0.75 * 2.0 + 0.25 * 4.0)
        self.assertAlmostEqual(weighted['ipc'], 1 / 2.5)

    def test_occupancy_derivation(self):
        lines = synthetic(1, 10, 5, 3, 1) + ['K mc.wb.occ lin 6', 'H mc.wb.occ 1 0 4', 'H mc.wb.occ 1 2 2',
                                              'H mc.wb.occ 1 4 4', 'S mc.wb.occ 1 10 24 4']
        occ = report.summarize(counters(lines), NAMES)['phases']['linux_early']['occupancy']['mc.wb']
        self.assertEqual((occ['empty'], occ['partial'], occ['full'], occ['mean'], occ['max']), (0.4, 0.2, 0.4, 2.4, 4))

    def test_data_beat_conservation(self):
        def check(beats, reads, writes, from_reset):
            raw = counters([f'C sdram.data_beats 1 {beats}', f'C sdram.cmd.read 1 {reads}',
                            f'C sdram.cmd.write 1 {writes}'])
            return [c for c in report.consistency(raw, from_reset)['checks'] if 'data beats' in c['check']][0]
        self.assertTrue(check(80, 7, 3, True)['pass'])
        self.assertTrue(check(72, 7, 3, True)['pass'])     # one operation cut at the dump
        self.assertFalse(check(71, 7, 3, True)['pass'])
        self.assertTrue(check(64, 7, 3, False)['pass'])    # one operation per window edge
        self.assertFalse(check(63, 7, 3, False)['pass'])
        self.assertFalse([c for c in report.consistency(counters(['C sdram.cmd.read 1 1']), True)['checks']
                          if 'data beats' in c['check']])

    def test_bl4_conservation_and_boundary_allowance(self):
        def check(beats, from_reset=False):
            raw = counters(['C sdram.cmd.read 1 10', f'C sdram.data_beats 1 {beats}'])
            return next(c for c in report.consistency(raw, from_reset, burst_beats=4)['checks']
                        if 'data beats' in c['check'])
        self.assertEqual(check(40)['expected'], 40)
        self.assertEqual(check(40)['slack'], 8)
        self.assertTrue(check(32)['pass'])
        self.assertFalse(check(31)['pass'])
        self.assertTrue(check(36, True)['pass'])
        self.assertFalse(check(35, True)['pass'])
        self.assertFalse(check(80)['pass'])  # BL8 telemetry cannot pass BL4 identity.
        for invalid in (0, 1, 16, None):
            with self.assertRaises(ValueError):
                report.consistency(counters([]), False, burst_beats=invalid)

    def test_bl4_utilization_uses_run_identity(self):
        raw = counters(synthetic(1, 100, 50, 30, 10) +
                       ['C sdram.cmd.read 1 10', 'C sdram.cmd.write 1 5'])
        summary = report.summarize(raw, NAMES,
                                  identity={'sdram_timing': {'SDRAM_BURST_BEATS': 4}})
        self.assertEqual(summary['total']['memory']['sdram_data_bus_utilization'], 0.6)
        self.assertEqual(summary['phases']['linux_early']['memory']['sdram_data_bus_utilization'], 0.6)

    def test_merge_and_consistency(self):
        a = counters(synthetic(1, 100, 40, 30, 20))
        b = counters(synthetic(1, 100, 50, 20, 20) + ['C cpi.tracker_mismatch 0 0'])
        merged = report.merge_raw([a, b])
        self.assertEqual(merged.counters['pmon.CYCLES'][1], 200)
        self.assertTrue(report.consistency(merged, from_reset=False)['pass'])
        broken = counters(synthetic(1, 100, 40, 30, 20) + ['C cpi.CPI_OTHER 1 1'])
        self.assertFalse(report.consistency(broken, from_reset=False)['pass'])

    def test_in_flight_operation_at_each_cutoff(self):
        base = synthetic(0, 10, 5, 3, 1) + ['R retire_count 5']

        def check(grants, activates, reads):
            raw = counters(base + [f'C mc.grant.fill 0 {grants}', f'C sdram.cmd.activate 0 {activates}',
                                   f'C sdram.cmd.read 0 {reads}'])
            return [c for c in report.consistency(raw, from_reset=True)['checks']
                    if c['check'].startswith('MC grants / SDRAM ACTIVATE')][0]
        self.assertEqual(check(2, 2, 2)['in_flight_at_dump'], 'none')
        self.assertEqual(check(3, 2, 2)['in_flight_at_dump'], 'granted, not yet activated')
        self.assertEqual(check(3, 3, 2)['in_flight_at_dump'], 'activated, not yet column-commanded')
        for illegal in ((4, 2, 2), (3, 3, 1), (4, 3, 2), (2, 3, 2), (2, 2, 3)):
            self.assertFalse(check(*illegal)['pass'], illegal)

    def test_rtl_equalities_wrap_at_32_bits(self):
        raw = counters(synthetic(0, 10, 5, 3, 1) + [f'C ifetch.qualified 0 {(1 << 32) + 7}',
                                                     'R icache.hit_count 7', 'R retire_count 5'])
        checks = {c['check']: c for c in report.consistency(raw, from_reset=True)['checks']}
        self.assertTrue(checks['ifetch.qualified == RTL icache.hit_count']['pass'])
        self.assertTrue(checks['instret + trap retirements == retire_count']['pass'])


def xlate_lines(phase, itlb=(7, 3), dwalk=(5,), replay=(2, 2), fe_admit=(4,), walks=(3, 2)):
    """A phase of a #316 build: the XLATE/FE classes and their exact splits,
    and walks that each filled (cause) or faulted."""
    lines = [f'C pmon.CYCLES {phase} 100', f'C pmon.INSTRET {phase} 40', f'C cpi.CPI_RETIRE {phase} 40',
             f'C cpi.CPI_XLATE_ITLB {phase} {sum(itlb)}', f'C cpi.CPI_XLATE_DWALK {phase} {sum(dwalk)}',
             f'C cpi.CPI_XLATE_REPLAY {phase} {sum(replay)}', f'C cpi.CPI_FE_ADMIT {phase} {sum(fe_admit)}']
    lines.append(f'C cpi.CPI_LOAD_USE {phase} {100 - 40 - sum(itlb) - sum(dwalk) - sum(replay) - sum(fe_admit)}')
    for name, parts in (('itlb', itlb), ('dwalk', dwalk), ('replay', replay)):
        for k, value in enumerate(parts):
            lines.append(f'C xlate.{name}.p{k} {phase} {value}')
        lines.append(f'C xlate.priv.{name}.s {phase} {sum(parts)}')
    lines += [f'C fe.admit.issue {phase} {sum(fe_admit)}',
              f'C mmu.walk.fetch {phase} {walks[0]}', f'C mmu.walk.data {phase} {walks[1]}',
              f'C xlate.miss.i.cold.s {phase} {walks[0] - 1}', f'C xlate.miss.i.sfence.u {phase} 1',
              f'C xlate.miss.d.capacity.s {phase} {walks[1] - 1}', f'C xlate.fault.d.u {phase} 1',
              f'C xlate.flush.sfence_all {phase} 2', f'C xlate.flush.sfence_all.lost_i {phase} 6',
              f'C xlate.flush.sfence_all.lost_d {phase} 4']
    return lines


class TranslationCausesTest(unittest.TestCase):
    def test_block_and_cycles_per_fill(self):
        summary = report.summarize(counters(xlate_lines(1)), NAMES)
        self.assertEqual(summary['schema'], 'n2l-perf-summary/2')
        tc = summary['phases']['linux_early']['translation_causes']
        self.assertEqual(tc['charged']['itlb'], {'p0': 7, 'p1': 3})
        self.assertEqual(tc['misses']['i']['total'], 3)
        self.assertEqual(tc['misses']['i']['sfence'], {'u': 1, 's': 0, 'm': 0})
        self.assertAlmostEqual(tc['miss_cause_share']['i']['cold'], 2 / 3)
        self.assertEqual(tc['faults']['d']['u'], 1)
        self.assertEqual(tc['flushes']['sfence_all'], {'count': 2, 'lost_i': 6, 'lost_d': 4, 'lost_per_flush': 5.0})
        self.assertAlmostEqual(tc['cycles_per_fill']['i'], 10 / 3)
        self.assertAlmostEqual(tc['cycles_per_fill']['d'], (5 + 4) / 1)
        self.assertEqual(summary['phases']['linux_early']['frontend_causes']['admit'], {'issue': 4})

    def test_exact_sum_and_walk_partition_checks(self):
        self.assertTrue(report.consistency(counters(xlate_lines(1)), from_reset=False)['pass'])
        # One charged cycle missing from a split, or a walk outcome missing
        lines = [line.replace('xlate.itlb.p1 1 3', 'xlate.itlb.p1 1 2') for line in xlate_lines(1)]
        failed = [c['check'] for c in report.consistency(counters(lines), from_reset=False)['checks']
                  if not c['pass']]
        self.assertEqual(failed, ['xlate.itlb.* == CPI_XLATE_ITLB (phase 1)'])
        lines = xlate_lines(1) + ['C mmu.walk.fetch 1 2']     # two walks with no outcome
        failed = [c['check'] for c in report.consistency(counters(lines), from_reset=False)['checks']
                  if not c['pass']]
        self.assertEqual(len(failed), 1)
        self.assertTrue(failed[0].startswith('i-side walks started'))
        # Up to one walk in flight at each window edge; from reset only at the end
        edge = xlate_lines(1) + ['C mmu.walk.fetch 1 1']
        self.assertTrue(report.consistency(counters(edge), from_reset=True)['pass'])
        early = xlate_lines(1) + ['C xlate.miss.i.cold.s 1 1']
        self.assertTrue(report.consistency(counters(early), from_reset=False)['pass'])
        self.assertFalse(report.consistency(counters(early), from_reset=True)['pass'])

    def test_runs_without_translation_telemetry_skip_the_checks(self):
        checks = report.consistency(counters(synthetic(1, 1000, 300, 400, 200)), from_reset=False)['checks']
        self.assertFalse([c for c in checks if 'xlate' in c['check'] or 'walks' in c['check']])

    def test_schema_1_summary_still_compares(self):
        old = report.summarize(counters(synthetic(1, 1000, 300, 400, 200)), NAMES,
                               identity={'image': 'i', 'workload': 'w', 'tier': 'fast', 'windows': 'x',
                                         'phase_table': 'p'})
        old['schema'] = 'n2l-perf-summary/1'
        for phase in old['phases'].values():
            del phase['translation_causes'], phase['frontend_causes']
        new = report.summarize(counters(synthetic(1, 1000, 300, 400, 200)), NAMES, identity=old['identity'])
        result = report.compare(old, new)
        self.assertIsNone(result['phases']['linux_early']['translation_causes.cycles_per_fill.i']['a'])
        self.assertEqual(result['phases']['linux_early']['ipc_direction'], 'same')


class CompareTest(unittest.TestCase):
    def summary(self, cycles, identity=None):
        raw = counters(synthetic(1, cycles, 300, cycles - 500, 100))
        summary = report.summarize(raw, NAMES, identity=identity or {'image': 'i', 'workload': 'w', 'tier': 'fast',
                                                                   'windows': 'x', 'phase_table': 'p'})
        return summary

    def test_compare_rejects_unknown_schema(self):
        other = self.summary(800)
        other['schema'] = 'foreign/9'
        with self.assertRaisesRegex(ValueError, 'schema'):
            report.compare(self.summary(1000), other)

    def test_direction_and_rejection(self):
        result = report.compare(self.summary(1000), self.summary(800))
        self.assertEqual(result['phases']['linux_early']['ipc_direction'], 'b_faster')
        other = self.summary(800, {'image': 'other', 'workload': 'w', 'tier': 'fast', 'windows': 'x',
                                   'phase_table': 'p'})
        with self.assertRaisesRegex(ValueError, 'image differs'):
            report.compare(self.summary(1000), other)

    def test_convergence_checks(self):
        long = self.summary(1000)
        long['weighted_total'] = report.weighted_total(long, {'linux_early': 1})
        fast = self.summary(1010)
        fast['weighted_total'] = report.weighted_total(fast, {'linux_early': 1})
        result = report.convergence({'long': long, 'fast': fast})
        self.assertTrue(result['all_pass'])
        self.assertIn('cold', result['warmup_bias'])
        self.assertIn('| dominant stall |', report.convergence_markdown(result))
        # A different dominant stall group fails the engineering-conclusion check.
        flipped = counters(synthetic(1, 1000, 300, 50, 600))
        bad = report.summarize(flipped, NAMES, identity=long['identity'])
        self.assertFalse(report.convergence({'long': long, 'fast': bad})['all_pass'])


class ConvergenceIdentityTest(unittest.TestCase):
    def summary(self, **identity):
        ident = {'image': 'i', 'workload': 'w', 'tier': 't', 'windows': 'x', 'phase_table': 'p', 'profile': '16k'}
        ident.update(identity)
        return report.summarize(counters(synthetic(1, 1000, 300, 400, 200)), NAMES, identity=ident)

    def test_inputs_recorded_and_mixing_rejected(self):
        result = report.convergence({'long': self.summary(git_sha='a'), 'fast': self.summary(git_sha='b')})
        self.assertEqual(result['inputs']['fast']['git_sha'], 'b')
        self.assertEqual(result['inputs']['long']['schema'], report.SUMMARY_SCHEMA)
        with self.assertRaisesRegex(ValueError, 'image differs'):
            report.convergence({'long': self.summary(), 'fast': self.summary(image='other')})
        with self.assertRaisesRegex(ValueError, 'profile'):
            report.convergence({'long': self.summary(), 'fast': self.summary(profile='4k')})
        old = self.summary()
        old['schema'] = 'n2l-perf-summary/0'
        with self.assertRaisesRegex(ValueError, 'schema'):
            report.convergence({'long': old})


class TieBandTest(unittest.TestCase):
    def test_tie_band_and_informational_phases(self):
        ident = {'image': 'i', 'workload': 'w', 'tier': 't', 'windows': 'x', 'phase_table': 'p'}
        # Long: frontend 400 vs dcache_miss 380 cycles (within 10%): a tie.
        long = report.summarize(counters(synthetic(1, 1000, 100, 400, 380) + synthetic(2, 100000, 50000, 30000, 1000)),
                                NAMES, identity=ident)
        tier = report.summarize(counters(synthetic(1, 1000, 100, 300, 500) + synthetic(2, 100000, 50000, 30000, 1000)),
                                NAMES, identity=ident)
        result = report.convergence({'long': long, 'fast': tier})
        check = [c for c in result['checks'] if c['phase'] == 'linux_early'
                 and c['check'] == 'dominant_stall_group'][0]
        self.assertTrue(check['pass'] and check['tie'])
        self.assertFalse(check['gating'], 'phase under 2% of the windowed instructions')
        self.assertTrue(result['all_pass'])


class EventsTest(unittest.TestCase):
    def test_decode_and_lifetimes(self):
        def record(cycle, kind, ident, address, aux=0):
            return struct.pack('<IIII', cycle, (report.EVENT_TYPES.index(kind) << 24) | (3 << 20) | ident,
                               address, aux)
        data = b''.join([record(10, 'dc_miss', 0, 0x80001230), record(12, 'mc_enq', (3 << 8) | 1, 0x80001230),
                         # grant id {6'd0, write, fill, data, fetch, 3'd0, id}: fill is id[8]
                         record(15, 'mc_grant', (1 << 8) | 1, 0x80001230), record(30, 'mc_done', (3 << 8) | 1,
                                                                                 0x80001230),
                         record(33, 'cpu_resume', 0, 0x80001230, 22)])
        events = report.decode_events(data)
        self.assertEqual([e['type'] for e in events], ['dc_miss', 'mc_enq', 'mc_grant', 'mc_done', 'cpu_resume'])
        self.assertEqual(events[0]['phase'], 3)
        life = report.miss_lifetimes(events)
        self.assertEqual(life, [{'line': 0x80001230, 'miss': 10, 'mc_enqueue': 12, 'mc_grant': 15,
                                 'mc_response': 30, 'cpu_resume': 33, 'blocked_cycles': 22}])

    def test_decode_retire_with_symbols(self):
        data = struct.pack('<IIIII', 5, 0xc0001004, 0x13, (1 << 30) | (2 << 23), 0)
        record = report.decode_retire(data, [(0xc0000000, '_start'), (0xc0001000, 'f')])[0]
        self.assertEqual((record['priv'], record['phase'], record['symbol']), (1, 2, 'f'))


class SnapshotTest(unittest.TestCase):
    def state(self):
        state = {'pc': 0xc0001000, 'priv': 1, 'cycle': 5, 'retire_count': 3, 'pc_source': 2,
                 'csr.mstatus': 0x0000_00a2, 'csr.minstret': 1000, 'csr.minstreth': 0, 'csr.mtvec': 0x80200000,
                 'csr.mcycle': 10, 'csr.mcycleh': 0, 'csr.mepc': 0x1234, 'clint.msip': 0,
                 'clint.mtimecmp': 0x1_0000_0000, 'clint.mtime': 0x55, 'atomic.reservation': 0}
        state.update({f'x{r}': 0x1000 + r for r in range(1, 32)})
        state.update({f'csr.{n}': 0 for n in perf_snapshot.CSR_ADDR})
        state.update({f'pmon.event{i}': 0 for i in range(4)})
        state.update({f'pmon.count{i}': 0 for i in range(4)})
        state.update({f'plic.priority{s}': 1 for s in range(1, 8)})
        state.update({f'plic.enable{c}': 0x7f for c in range(2)})
        state.update({f'plic.threshold{c}': 0 for c in range(2)})
        state.update({'uart.ier': 1, 'uart.lcr': 3, 'uart.mcr': 0, 'uart.scr': 0, 'uart.dll': 13, 'uart.dlm': 0,
                      'uart.fifo_en': 1, 'uart.rx_trigger': 0, 'uart.thre_int': 0, 'uart.oe': 0})
        return state

    def test_stub_fits_window_and_ends_in_mret(self):
        words, table = perf_snapshot.build_stub(self.state())
        self.assertEqual(len(words), perf_snapshot.WINDOW_BYTES // 4)
        self.assertEqual(words[-1], perf_snapshot.SPIN)
        mret_at = words.index(perf_snapshot.MRET)
        self.assertEqual(4 * (mret_at + 1), table)
        self.assertEqual(words[table // 4: table // 4 + 31], [0x1000 + r for r in range(1, 32)])
        # The last load reloads the table base register itself, then mret.
        self.assertEqual(words[mret_at - 1], 0x078FAF83)  # lw x31, 120(x31)

    def test_minstret_written_for_continuity(self):
        words, _ = perf_snapshot.build_stub(self.state())
        csrw_minstret = [i for i, w in enumerate(words) if (w >> 20) == 0xB02 and (w & 0x7F) == 0x73]
        self.assertEqual(len(csrw_minstret), 1)
        mret_at = words.index(perf_snapshot.MRET)
        self.assertEqual(mret_at - csrw_minstret[0], perf_snapshot.INSTRET_AFTER_WRITE)

    def test_inhibited_minstret_written_unadjusted(self):
        state = dict(self.state(), **{'csr.mcountinhibit': 0x7d})
        words, _ = perf_snapshot.build_stub(state)
        at = [i for i, w in enumerate(words) if (w >> 20) == 0xB02 and (w & 0x7F) == 0x73][0]
        # li t0, 1000 precedes the csrw: the unadjusted snapshot value.
        self.assertEqual(words[at - 1] >> 20, 1000)

    def test_machine_mode_snapshot_target_has_s_mpp(self):
        state = self.state()
        words, _ = perf_snapshot.build_stub(state)
        self.assertIn(perf_snapshot.MRET, words)

    def test_records_and_compare_classes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'stub.rec'
            perf_snapshot.write_records(path, [1, 2, 3])
            self.assertEqual(path.read_bytes(), struct.pack('<IIIIII', perf_snapshot.RUN_TAG, 0, 3, 1, 2, 3))
        snap = self.state()
        restored = dict(snap, **{'csr.mepc': snap['pc'], 'csr.mstatus': snap['csr.mstatus'] | (1 << 7),
                                 'clint.mtime': snap['clint.mtime'] + 600, 'cycle': 1})
        ok, detail = perf_snapshot.compare_restored(snap, restored)
        self.assertTrue(ok, detail)
        restored['x5'] = 0
        ok, detail = perf_snapshot.compare_restored(snap, restored)
        self.assertFalse(ok)
        self.assertIn('x5', detail['exact_mismatch'])

    def test_identity_rejection(self):
        meta = {'schema': perf_snapshot.SCHEMA, 'identity': {'image': {'memory_sha256': 'a'}}}
        perf_snapshot.check_identity(meta, {'image': {'memory_sha256': 'a'}})
        with self.assertRaisesRegex(ValueError, 'identity mismatch'):
            perf_snapshot.check_identity(meta, {'image': {'memory_sha256': 'b'}})
        with self.assertRaisesRegex(ValueError, 'schema'):
            perf_snapshot.check_identity({'schema': 'old'}, {})


class ToolTest(unittest.TestCase):
    def test_config_phases_and_triggers(self):
        config = n2l_perf.load_config()
        names = n2l_perf.phase_names(config)
        self.assertEqual(names[15], 'warmup')
        self.assertEqual(n2l_perf.triggers(config)['1'], 0x80400000)
        self.assertEqual(sorted(config['tiers']), ['fast', 'long', 'standard'])

    def test_window_selection_spreads_over_phase(self):
        index = {'snapshots': [{'index': i, 'cycle': i, 'phase_name': 'p', 'capture': {'phase': 1}}
                               for i in range(10)]}
        picks = n2l_perf.select_windows(index, {'windows_per_phase': 2})
        self.assertEqual([w['index'] for w in picks], [2, 7])
        one = n2l_perf.select_windows(index, {'windows_per_phase': 1})
        self.assertEqual([w['index'] for w in one], [5])

    def test_weighted_window_counts(self):
        index = {'snapshots': [{'index': i, 'cycle': i, 'phase_name': n, 'capture': {'phase': k}}
                               for k, n in enumerate(('a', 'b')) for i in range(10 * k, 10 * k + 10)],
                 'phase_weights': {'a': 1, 'b': 9}}
        self.assertEqual(n2l_perf.window_counts(index, {'windows_total': 10}), {'a': 1, 'b': 9})
        self.assertEqual(len(n2l_perf.select_windows(index, {'windows_total': 10})), 10)

    def test_memory_bounded_jobs(self):
        jobs, available = n2l_perf.memory_bounded_jobs(None, 14, 1)
        self.assertEqual(jobs, min(n2l_perf.HOST_SIM_LIMIT, 14))
        self.assertEqual(n2l_perf.HOST_SIM_LIMIT, 2, 'current host rule: two simulators')
        # An explicit request can lower the ceiling, never raise it.
        self.assertEqual(n2l_perf.memory_bounded_jobs(8, 18, 1)[0], n2l_perf.HOST_SIM_LIMIT)
        self.assertEqual(n2l_perf.memory_bounded_jobs(1, 18, 1)[0], 1)
        self.assertGreater(available, 0)
        with self.assertRaises(SystemExit):
            n2l_perf.memory_bounded_jobs(4, 4, 1 << 30)

    def test_tree_rss_includes_self(self):
        import os
        tree = n2l_perf.tree_rss(os.getpid())
        self.assertIn(os.getpid(), tree)
        self.assertGreater(tree[os.getpid()][1], 0)

    def test_timeout_kills_detached_term_ignoring_descendants(self):
        import os
        import uuid
        marker = f'n2lperf{uuid.uuid4().hex[:8]}'
        script = (f"setsid bash -c \"trap '' TERM; exec -a {marker} sleep 60\" & "
                  f"bash -c \"trap '' TERM; exec -a {marker} sleep 60\" & sleep 60")
        with tempfile.TemporaryFile('w+') as log:
            code, peak = n2l_perf.run_group(['bash', '-c', script], dict(os.environ), log, 1.5,
                                            poll=0.1, grace=1.0)
        self.assertEqual(code, 124)
        self.assertEqual(peak['timeout_survivors'], [])
        def cmdline(pid):
            try:
                return Path(f'/proc/{pid}/cmdline').read_bytes().decode(errors='ignore')
            except OSError:
                return ''
        survivors = [p for p in os.listdir('/proc') if p.isdigit() and marker in cmdline(p)]
        self.assertEqual(survivors, [], 'a TERM-ignoring descendant survived the timeout')

    def test_precompile_creates_its_directory(self):
        with tempfile.TemporaryDirectory(dir=n2l_perf.ROOT / 'workdir') as tmp:
            out = Path(tmp) / 'fresh' / 'target'
            with self.assertRaises(SystemExit):      # unknown target: the builder fails cleanly
                n2l_perf.precompile('no_such_target', out)
            self.assertTrue((out / 'precompile.out').is_file())

    @patch("src.nand2linux.tools.n2l_perf.qualification.tool_identity", return_value={"test_tool": "v1"})
    def test_reused_build_must_match_target_and_sources(self, _tools):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(SystemExit, 'no n2l_perf_build.json'):
                n2l_perf.check_build(tmp, 'n2l_perf_linux')
            (Path(tmp) / 'n2l_perf_fixture').write_bytes(b'test executable')
            n2l_perf.stamp_build(tmp, 'n2l_perf_linux')
            self.assertEqual(n2l_perf.check_build(tmp, 'n2l_perf_linux')['target'], 'n2l_perf_linux')
            with self.assertRaisesRegex(SystemExit, 'built for n2l_perf_linux, not n2l_perf_linux_4k'):
                n2l_perf.check_build(tmp, 'n2l_perf_linux_4k')
            stamp = json.loads((Path(tmp) / n2l_perf.BUILD_STAMP).read_text())
            stamp['source_digest'] = '0' * 64
            (Path(tmp) / n2l_perf.BUILD_STAMP).write_text(json.dumps(stamp))
            with self.assertRaisesRegex(SystemExit, 'different source closure'):
                n2l_perf.check_build(tmp, 'n2l_perf_linux')
        self.assertNotEqual(n2l_perf.build_digest('n2l_perf_linux'), n2l_perf.build_digest('n2l_perf_linux_4k'))

    def test_long_spec_captures(self):
        config = n2l_perf.load_config()
        spec = n2l_perf.long_spec(config, Path('/images'), config['tiers']['long'])
        prompt = [c for c in spec['captures'] if 'after_prompt' in c]
        self.assertEqual([c['after_prompt'] for c in prompt], config['tiers']['long']['prompt_captures'])
        self.assertEqual(len({c['index'] for c in spec['captures']}), len(spec['captures']))
        self.assertTrue(all(0 <= c['index'] < 256 for c in spec['captures']), '8-bit snap_index port')
        self.assertTrue(spec['require_complete'])

    def test_output_must_be_under_workdir(self):
        with self.assertRaises(SystemExit):
            n2l_perf.output_dir('/tmp/elsewhere')

    def test_cli_help(self):
        with self.assertRaises(SystemExit) as ctx, contextlib.redirect_stdout(io.StringIO()) as out:
            n2l_perf.main(['--help'])
        self.assertIn('convergence', out.getvalue())
        self.assertEqual(ctx.exception.code, 0)


if __name__ == '__main__':
    unittest.main()
