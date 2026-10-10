"""Unit tests for the n2l perf trace reader on synthetic events.bin records."""
import struct
import unittest

from src.nand2linux.tools import n2l_perf_report as report
from src.nand2linux.tools import n2l_perf_trace as trace

CODE = {name: code for code, name in enumerate(trace.EVENT_TYPES)}
CMD = {name: code for code, name in trace.SDRAM_COMMANDS.items()}


def record(cycle, kind, ident=0, address=0, aux=0, phase=3):
    return struct.pack('<IIII', cycle, (CODE[kind] << 24) | (phase << 20) | ident, address, aux)


def enq(cycle, owner, req, line, demand=False, speculative=False):
    aux = (int(demand) << 31) | (int(speculative) << 30)
    return record(cycle, 'mc_enq', (owner << 8) | req, line, aux)


def grant(cycle, owner, req, line):
    bit = {'write': 9, 'fill': 8, 'data': 7, 'fetch': 6}[owner]
    return record(cycle, 'mc_grant', (1 << bit) | req, line)


def done(cycle, owner, req, line):
    return record(cycle, 'mc_done', (owner << 8) | req, line)


def cmd(cycle, name, bank=0, row=0):
    return record(cycle, 'sdram_cmd', (CMD[name] << 8) | bank, row)


def read_op(start, owner, req, line, bank, row, demand=False):
    """One closed-row read as the controller issues it (capture 1, response at READ+9)."""
    code = {'fetch': 1, 'data': 2, 'fill': 3}[owner]
    return [enq(start, code, req, line, demand, not demand), grant(start + 1, owner, req, line),
            cmd(start + 2, 'act', bank, row), cmd(start + 4, 'read', bank), cmd(start + 12, 'pre'),
            done(start + 14, code, req, line)]


class TraceReader(unittest.TestCase):
    def test_recorded_bl4_lifetime_has_four_data_cycles(self):
        data = b''.join(read_op(10, 'fetch', 1, 0x80001230, 0, 0))
        bl4 = trace.lifetimes(trace.decode(data), burst_beats=4)[0]
        bl8 = trace.lifetimes(trace.decode(data), burst_beats=8)[0]
        self.assertEqual(bl4['last_data'] - bl4['first_data'], 3)
        self.assertEqual(bl8['last_data'] - bl8['first_data'], 7)

    def test_decode_fields_and_record_size(self):
        data = b''.join([enq(10, 1, 1, 0x80001230, demand=True), grant(11, 'fetch', 1, 0x80001230),
                         cmd(12, 'act', 2, 0x155), record(13, 'fetch_redirect', 0b0110, 0x80000100)])
        records = trace.decode(data + b'\x01\x02')   # a torn tail record is ignored
        self.assertEqual(len(records), 4)
        self.assertEqual((records[0]['owner'], records[0]['req'], records[0]['demand'], records[0]['speculative']),
                         ('fetch', 1, True, False))
        self.assertEqual((records[1]['owner'], records[1]['req']), ('fetch', 1))
        self.assertEqual((records[2]['command'], records[2]['bank'], records[2]['row']), ('act', 2, 0x155))
        self.assertEqual(records[3]['causes'], ['branch', 'trap'])
        self.assertEqual(records[0]['phase'], 3)

    def test_lifetimes_reads_writes_and_forward(self):
        data = b''.join(read_op(100, 'fetch', 0, 0x1000, 1, 7, demand=True))
        data += grant(120, 'write', 0, 0x2000) + cmd(121, 'act', 0, 9) + cmd(123, 'write') + cmd(133, 'pre')
        data += enq(140, 3, 2, 0x3000) + done(142, 3, 2, 0x3000)          # forwarded fill
        spans = trace.lifetimes(trace.decode(data), read_capture=1)
        fetch, write, fill = spans[0], spans[1], spans[2]
        self.assertEqual((fetch['owner'], fetch['enqueue'], fetch['grant'], fetch['act'], fetch['column'],
                          fetch['first_data'], fetch['last_data'], fetch['precharge'], fetch['done']),
                         ('fetch', 100, 101, 102, 104, 105, 112, 112, 114))
        self.assertTrue(fetch['demand'])
        self.assertEqual((fetch['bank'], fetch['row']), (1, 7))
        self.assertEqual((write['owner'], write['column'], write['first_data'], write['last_data']),
                         ('write', 123, 123, 130))
        self.assertTrue(fill['forwarded'])
        self.assertEqual(fill['done'] - fill['enqueue'], 2)

    def test_same_cycle_precharge_belongs_to_the_closing_write(self):
        # The next operation is captured in the write's PRECHARGE cycle; the
        # monitor writes that grant before the PRECHARGE pin record
        data = grant(120, 'write', 0, 0x2000) + cmd(121, 'act', 0, 9) + cmd(123, 'write')
        data += enq(125, 1, 0, 0x1000, demand=True)
        data += grant(133, 'fetch', 0, 0x1000) + cmd(133, 'pre')
        data += cmd(134, 'act', 1, 3) + cmd(136, 'read', 1) + cmd(144, 'pre') + done(146, 1, 0, 0x1000)
        write, fetch = trace.lifetimes(trace.decode(data))
        self.assertEqual((write['owner'], write['precharge']), ('write', 133))
        self.assertEqual((fetch['owner'], fetch['act'], fetch['column'], fetch['precharge'], fetch['done']),
                         ('fetch', 134, 136, 144, 146))

    def test_grant_cycle_command_never_goes_to_the_new_operation(self):
        # Review repro: the closed operation predates the stream (no closing op)
        data = enq(21, 1, 0, 0x1000, demand=True) + grant(22, 'fetch', 0, 0x1000) + cmd(22, 'pre')
        data += cmd(24, 'act', 0, 5) + cmd(26, 'read') + cmd(34, 'pre') + done(36, 1, 0, 0x1000)
        spans = trace.lifetimes(trace.decode(data))
        edge = [s for s in spans if s['owner'] == 'unattributed']
        fetch = [s for s in spans if s['owner'] == 'fetch'][0]
        self.assertEqual([(e['command'], e['cycle']) for e in edge], [('pre', 22)])
        self.assertEqual((fetch['act'], fetch['column'], fetch['precharge'], fetch['done']), (24, 26, 34, 36))

    def test_pre_window_requests_are_not_forwards(self):
        # Granted before its enqueue was traced, and a response with neither
        data = grant(10, 'fill', 2, 0x3000) + cmd(11, 'act', 0, 4) + cmd(13, 'read') + cmd(21, 'pre')
        data += done(23, 3, 2, 0x3000) + done(30, 1, 1, 0x4000)
        granted, unknown = trace.lifetimes(trace.decode(data))
        self.assertTrue(granted['pre_window'])
        self.assertEqual((granted['enqueue'], granted['grant'], granted['column'], granted['done']),
                         (None, 10, 13, 23))
        self.assertNotIn('forwarded', granted)
        self.assertTrue(unknown['pre_window'])
        self.assertNotIn('forwarded', unknown)

    def test_row_reuse_distance_and_refresh(self):
        data = b''.join([cmd(1, 'act', 0, 5), cmd(20, 'act', 0, 5), cmd(40, 'ref'), cmd(60, 'act', 0, 5),
                         cmd(80, 'act', 0, 6), cmd(100, 'act', 0, 5), cmd(120, 'act', 1, 5)])
        reuse = trace.row_reuse(trace.decode(data))
        self.assertEqual(reuse['same_row'], {0: 2})
        self.assertEqual(reuse['same_row_no_refresh'], {0: 1})
        self.assertEqual(reuse['distance'], {0: {0: 2, 1: 1}})
        self.assertEqual(reuse['first_touch'], {0: 2, 1: 1})

    def test_fence_and_redirect_summaries(self):
        data = b''.join([record(10, 'fence_i', 0, 40, 3), record(55, 'fence_i', 1, 44, 4),
                         record(60, 'fetch_redirect', 0b0010), record(61, 'fetch_redirect', 0b1000)])
        records = trace.decode(data)
        self.assertEqual(trace.fences(records), [{'start': 10, 'cycles': 45, 'lines_cleaned': 4, 'invalidations': 1}])
        self.assertEqual(trace.redirects(records), {'branch': 1, 'refetch': 1})

    def test_replay_matches_counters_and_reports_edges(self):
        data = done(5, 1, 1, 0x500)                     # enqueued before the stream opened
        data += b''.join(read_op(100, 'fetch', 0, 0x1000, 0, 1, demand=True))
        data += b''.join(read_op(200, 'fetch', 1, 0x1010, 0, 1))
        data += record(300, 'ic_hit') * 3 + record(301, 'ic_miss')
        data += enq(400, 1, 0, 0x2000, demand=True)      # still open at close
        result = trace.replay(trace.decode(data))
        self.assertEqual(result['ic_hit_rate'], 0.75)
        self.assertEqual(result['fetch_latency'], {14: 2})
        self.assertEqual(result['fetch_enqueue'], {'demand': 2, 'prefetch': 1})
        self.assertEqual((result['responses_without_enqueue'], result['open_at_close']), (1, 1))
        raw = report.parse_counters('C ic.demand_hit 3 3\nC ic.demand_miss 3 1\n'
                                    'H mc.latency.fetch 3 14 2\nH mc.latency.fetch 3 9 1\n')
        check = trace.compare_counters(result, raw)
        self.assertTrue(check['ic_exact'])
        self.assertEqual(check['latency_bin_difference'], 1)
        self.assertTrue(check['within_edges'] and not check['exact'])
        raw = report.parse_counters('C ic.demand_hit 3 3\nC ic.demand_miss 3 2\nH mc.latency.fetch 3 14 2\n')
        self.assertFalse(trace.compare_counters(result, raw)['ic_exact'])
        # A stream capped by --trace-limit is reported as truncated, not compared
        raw = report.parse_counters('C ic.demand_hit 3 3\nC ic.demand_miss 3 1\nH mc.latency.fetch 3 14 2\n'
                                    'T events 10 5\n')
        check = trace.compare_counters(result, raw)
        self.assertTrue(check['truncated'] and not check['within_edges'])
        self.assertEqual(check['records_dropped'], 5)

    def test_report_miss_lifetimes_sees_fill_grants(self):
        data = record(10, 'dc_miss', 0, 0x4000) + enq(12, 3, 1, 0x4000) + grant(13, 'fill', 1, 0x4000)
        data += done(27, 3, 1, 0x4000) + record(30, 'cpu_resume', 0, 0x4000, 20)
        life = report.miss_lifetimes(report.decode_events(data))
        self.assertEqual(life[0]['mc_grant'], 13)
        self.assertEqual(life[0]['blocked_cycles'], 20)


if __name__ == '__main__':
    unittest.main()
