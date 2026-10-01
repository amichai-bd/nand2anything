"""Timing records in the existing event sink and the offline analyzer; fake clock only."""
import collections
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.nand2linux.tools import n2l_live as w
from src.nand2linux.tools import n2l_timing_report as report
from src.nand2linux.tools import n2l_workbench as host
from src.nand2linux.tools import n2l_workbench_channel as channel
from src.nand2linux.tools import n2l_workbench_wire as f
from src.nand2linux.tools.tests import test_n2l_workbench_throughput as model


def rows(session):
    return [dict(data, kind=kind) for kind, data in session.events]


class TimingRecordTests(model.ModelFixture, unittest.TestCase):
    def keyed_upload(self, window=4, keys=(), guest_seconds=model.GUEST_SECONDS, hold_until=None):
        """Burst upload with single-byte key probes injected at given times (child modeled as running)."""
        s, controls, workbench, ui, pump, device = self.compose(window=window, guest_seconds=guest_seconds)
        if hold_until is not None:
            ui.actions.append((hold_until, lambda: None))  # keep the modeled user present until every ACK returned
        data, result = self.artifact(4096)
        workbench.remote.upload(result, '/host/hello', 0o700)
        original_guest = device.guest
        ack_latency = collections.deque()  # FIFO: INPUT records leave the host in enqueue order

        def guest(frame):
            if frame is not None and frame.kind == w.INPUT:
                latency = ack_latency.popleft() if ack_latency else 0.005
                device.arrive(w.Frame(w.INPUT_ACK, model.OWNER, frame.seq, total=2, data=len(frame.data).to_bytes(2, 'big'), version=2),
                              s.now+latency)
                return
            original_guest(frame)
        device.guest = guest
        pump.controls.active = True  # input authorized as with a running reserved child

        def inject(payload, latency):
            def action():
                pump.controls.active = True
                pump.controls.put(payload)
                ack_latency.append(latency)
            return action
        for at, payload, latency in keys:
            ui.actions.append((at, inject(payload, latency)))
        pump.controls.active = True
        pump.input_enabled = True
        pump.run()
        return s, controls, workbench, ui, pump, device

    def test_records_written_once_per_occurrence_with_identity(self):
        # keys spaced beyond one 128-byte paced write so probes never merge into one record
        s, controls, workbench, ui, pump, device = self.keyed_upload(keys=[(1.0+i*0.6, b'k', 0.010) for i in range(5)])
        got = rows(s)
        kinds = [r['kind'] for r in got]
        self.assertEqual(kinds.count('input-enqueued'), 5)
        self.assertEqual(kinds.count('input-sent'), 5)
        self.assertEqual(kinds.count('input-acked'), 5)
        requests = [r for r in got if r['kind'] == 'file-request-sent']
        self.assertEqual(len(requests), len(device.requests))
        self.assertEqual(kinds.count('file-event-received'), len(device.requests))
        acks = sum(1 for row in device.frames if row[0] is not None and row[0].kind == w.FILE_EVENT_ACK)
        self.assertEqual(kinds.count('file-receipt-sent'), acks)
        for r in got:
            if r['kind'].startswith(('input-', 'file-')):
                self.assertEqual(r['owner'], f'{model.OWNER:016x}')
        chunk = [r for r in requests if r['op'] == 'CHUNK'][0]
        self.assertEqual(chunk['bytes'], 85)  # parsed payload bytes, not the 128-byte frame
        self.assertGreater(device.reads, 3*len(got))  # far more polls than records

    def test_analyzer_p95_matches_injected_latencies(self):
        latencies = [0.010]*15 + [0.020]*4 + [0.300]  # nearest-rank p95 of 20 probes = 19th value 0.020; max 0.300
        keys = [(1.0+i*0.6, b'k', lat) for i, lat in enumerate(latencies)]
        s, controls, workbench, ui, pump, device = self.keyed_upload(keys=keys)
        out = report.analyze(rows(s))
        self.assertEqual(out['status'], 'ok', out)
        entry = out['owners'][f'{model.OWNER:016x}']
        probe = entry['input']['fixed_size_probe']['overall']
        self.assertEqual(probe['count'], 20)
        # sample = ACK receipt time - enqueue time: injected latency plus the host write of the record
        self.assertGreaterEqual(probe['max'], 0.300)
        self.assertLess(probe['max'], 0.300+0.5)
        self.assertGreaterEqual(probe['p95'], 0.020)
        self.assertLess(probe['p95'], 0.300)
        self.assertGreaterEqual(probe['p50'], 0.010)
        self.assertLess(probe['p50'], 0.020+0.5)
        weighted = entry['input']['byte_weighted']['overall']
        self.assertEqual(weighted['count'], 20)
        under = entry['input']['byte_weighted']['under_transfer']
        self.assertIsNotNone(under)
        files = entry['files']
        upload = [job for job in files.values() if job.get('operation_throughput', {}).get('direction') == 'upload'][0]
        payload, seconds, chunks = model.chunk_interval(device)
        self.assertEqual(upload['operation_throughput']['payload_bytes'], 4096)
        self.assertAlmostEqual(upload['operation_throughput']['bytes_per_second'], payload/seconds, delta=payload/seconds*0.05)
        self.assertEqual(upload['whole_job']['terminal_state'], 7)
        self.assertGreater(upload['whole_job']['seconds'], upload['operation_throughput']['seconds'])

    def test_merged_and_split_enqueues_bind_every_byte_once(self):
        keys = [(1.0, b'ab', 0.010), (1.001, b'cd', 0.010), (2.0, b'x'*40, 0.010)]
        s, controls, workbench, ui, pump, device = self.keyed_upload(keys=keys)
        out = report.analyze(rows(s))
        self.assertEqual(out['status'], 'ok', out)
        inp = out['owners'][f'{model.OWNER:016x}']['input']
        self.assertEqual(inp['enqueued_bytes'], 44)
        self.assertEqual(inp['sent_bytes'], 44)
        self.assertEqual(inp['byte_weighted']['overall']['count'], 44)
        self.assertEqual(inp['fixed_size_probe']['overall']['status'], 'insufficient probes')
        sent = [r for r in rows(s) if r['kind'] == 'input-sent']
        self.assertTrue(any(r['bytes'] == 32 for r in sent))  # the 40-byte enqueue was split at the 32-byte record bound

    @staticmethod
    def allow_input(device, s):
        original = device.guest
        def guest(frame):
            if frame is not None and frame.kind == w.INPUT:
                return  # the test answers INPUT itself
            original(frame)
        device.guest = guest

    def test_duplicate_ack_and_identity_mismatch_produce_no_sample(self):
        s, controls, workbench, ui, pump, device = self.compose(window=4)
        self.allow_input(device, s)
        pump.controls.active = True
        pump.input_enabled = True
        pump.controls.bind_recorder(s.clock, pump.timing)
        pump.controls.put(b'k')
        pump.keys.enqueue(pump.controls.take(4096))
        key = pump.keys.next(); pump.send(key); pump.key_times[key.seq] = s.now
        pump.timing('input-sent', reservation=key.base, seq=key.seq, bytes=1, queue_offset_start=0, queue_offset_end=1,
                    started=s.now, returned=s.now)
        good = w.Frame(w.INPUT_ACK, model.OWNER, key.seq, total=2, data=b'\0\1', version=2)
        wrong = w.Frame(w.INPUT_ACK, model.OWNER, key.seq+7, total=2, data=b'\0\1', version=2)
        with self.assertRaises(Exception):
            pump.receive(wrong)  # identity mismatch faults the Pump; no record
        self.assertEqual([r['kind'] for r in rows(s) if r['kind'] == 'input-acked'], [])
        s2, controls2, workbench2, ui2, pump2, device2 = self.compose(window=4)
        self.allow_input(device2, s2)
        pump2.controls.active = True; pump2.input_enabled = True
        pump2.controls.bind_recorder(s2.clock, pump2.timing)
        pump2.controls.put(b'k'); pump2.keys.enqueue(pump2.controls.take(4096))
        key2 = pump2.keys.next(); pump2.send(key2); pump2.key_times[key2.seq] = s2.now
        pump2.timing('input-sent', reservation=key2.base, seq=key2.seq, bytes=1, queue_offset_start=0, queue_offset_end=1,
                     started=s2.now, returned=s2.now)
        pump2.receive(w.Frame(w.INPUT_ACK, model.OWNER, key2.seq, total=2, data=b'\0\1', version=2))
        with self.assertRaises(Exception):
            pump2.receive(w.Frame(w.INPUT_ACK, model.OWNER, key2.seq, total=2, data=b'\0\1', version=2))  # duplicate faults
        self.assertEqual(len([r for r in rows(s2) if r['kind'] == 'input-acked']), 1)
        # A forged duplicate record in a log is rejected by the analyzer, not averaged in.
        forged = rows(s2)+[dict(kind='input-acked', owner=f'{model.OWNER:016x}', reservation=key2.base, seq=key2.seq, t=s2.now+1)]
        out = report.analyze(forged)
        self.assertEqual(out['status'], 'rejected')
        self.assertIn('duplicate input-acked', out['mandatory_rejections'][0])

    def test_clock_cases_equal_timestamps_large_gaps_and_wall_irrelevance(self):
        keys = [(1.0, b'k', 0.0), (2.0, b'k', 1.5)]  # ACK at the same instant; a 1.5 s gap is just a sample (Pump's own 2 s bound untouched)
        s, controls, workbench, ui, pump, device = self.keyed_upload(keys=keys, guest_seconds=0.02)
        out = report.analyze(rows(s))
        inp = out['owners'][f'{model.OWNER:016x}']['input']
        self.assertEqual(inp['status'], 'ok', out)
        self.assertGreaterEqual(inp['byte_weighted']['overall']['max'], 1.5)
        self.assertGreaterEqual(inp['byte_weighted']['overall']['p50'], 0.0)
        shifted = [dict(r, wall=r['t']-1e6) for r in rows(s)]  # wall-clock fields are ignored
        self.assertEqual(report.analyze(shifted)['owners'][f'{model.OWNER:016x}']['input']['byte_weighted'], inp['byte_weighted'])
        backwards = [dict(r, t=r['t']-10 if r['kind'] == 'input-acked' else r['t']) for r in rows(s)]
        self.assertEqual(report.analyze(backwards)['status'], 'rejected')

    def test_unsent_bytes_need_discard_evidence_and_unknown_is_not_throughput(self):
        s, controls, workbench, ui, pump, device = self.keyed_upload(keys=[(1.0, b'k', 0.010)])
        good = rows(s)
        self.assertEqual(report.analyze(good)['status'], 'ok')
        last = max(r['enqueue'] for r in good if r['kind'] == 'input-enqueued')
        orphan = good+[dict(kind='input-enqueued', owner=f'{model.OWNER:016x}', enqueue=last+1, queue_offset=1, bytes=3, queue_after=3, t=good[-1]['t'])]
        out = report.analyze(orphan)
        self.assertEqual(out['status'], 'rejected')
        self.assertIn('neither sent nor explicitly discarded', out['mandatory_rejections'][0])
        excused = orphan+[dict(kind='live-exit-unsent', bytes=3, data_hex='6b6b6b', t=good[-1]['t']+1)]
        self.assertEqual(report.analyze(excused)['owners'][f'{model.OWNER:016x}']['input']['discarded_bytes'], 3)
        # UNKNOWN mid-burst: the job's throughput is rejected, never counted.
        s, controls, workbench, ui, pump, device = self.compose(window=4, unknown_at=6)
        data, result = self.artifact(4096)
        workbench.remote.upload(result, '/host/hello', 0o700)
        with self.assertRaises(Exception):
            pump.run()
        out = report.analyze(rows(s))
        jobs = out['owners'][f'{model.OWNER:016x}']['files']
        self.assertTrue(all(job['operation_throughput'].get('status') == 'rejected' for job in jobs.values()))
        self.assertIn('UNKNOWN', json.dumps(jobs))

    def test_download_throughput_and_cli_report(self):
        content = bytes(range(256))*17
        with patch.object(channel, 'DEPLOYED_WINDOW', 3):
            s, controls, workbench, ui, pump, device = self.compose(window=4, files={'/host/big': content})
            workbench.remote.read('/host/big', str(self.root/'big.back'))
            pump.run()
        out = report.analyze(rows(s))
        jobs = out['owners'][f'{model.OWNER:016x}']['files']
        downloads = [j for j in jobs.values() if j['operation_throughput'].get('direction') == 'download']
        self.assertEqual(len(downloads), 1)
        self.assertEqual(downloads[0]['operation_throughput']['payload_bytes'], len(content))
        self.assertGreater(downloads[0]['operation_throughput']['bytes_per_second'], 0)
        stat_job = [j for j in jobs.values() if 'NEXT' not in j['operations'] and 'CHUNK' not in j['operations']][0]
        self.assertEqual(stat_job['operation_throughput']['status'], 'not applicable')
        session_dir = self.root/'session-0000'
        session_dir.mkdir()
        (session_dir/'events.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows(s)))
        out_dir = self.root/'report'
        self.assertEqual(report.main(['--session', str(session_dir), '--out', str(out_dir)]), 0)
        written = json.loads((out_dir/'report.json').read_text())
        self.assertEqual(written['status'], 'ok')
        with self.assertRaises(FileExistsError):
            report.main(['--session', str(session_dir), '--out', str(out_dir)])  # never reuses an output directory


if __name__ == '__main__':
    unittest.main()


class PartialClaimTests(unittest.TestCase):
    def test_fault_without_discard_evidence_is_partial_not_ok(self):
        owner = 'ab' * 8
        rows_ = [dict(kind='input-enqueued', owner=owner, enqueue=1, queue_offset=0, bytes=3, queue_after=3, t=1.0),
                 dict(kind='fault', reason='live lease uncertain', t=2.0)]
        out = report.analyze(rows_)
        inp = out['owners'][owner]['input']
        self.assertEqual(inp['status'], 'partial')
        self.assertEqual(inp['unsent_after_fault'], 3)
        self.assertEqual(out['status'], 'partial')
        self.assertEqual(out['mandatory_rejections'], [])
        # Without any fault the same log is rejected; with discard evidence it is ok.
        self.assertEqual(report.analyze(rows_[:1])['status'], 'rejected')
        ok = rows_[:1]+[dict(kind='live-exit-unsent', bytes=3, data_hex='6b6b6b', t=2.0)]
        self.assertEqual(report.analyze(ok)['owners'][owner]['input']['status'], 'ok')
        sent = rows_[:1]+[dict(kind='input-sent', owner=owner, reservation=0, seq=1, bytes=3, queue_offset_start=0,
                               queue_offset_end=3, started=1.1, returned=1.2, t=1.2), rows_[1]]
        partial = report.analyze(sent)['owners'][owner]['input']
        self.assertEqual((partial['status'], partial['unacked_after_fault']), ('partial', 3))


class AdversarialLogTests(unittest.TestCase):
    """No corrupted or partial log may produce status ok."""
    O = 'ab'*8

    def passing_rows(self):
        o = self.O
        return [dict(kind='input-enqueued', owner=o, enqueue=1, queue_offset=0, bytes=1, queue_after=1, t=1.0),
                dict(kind='input-sent', owner=o, reservation=0, seq=1, bytes=1, queue_offset_start=0, queue_offset_end=1, started=1.1, returned=1.2, t=1.2),
                dict(kind='input-acked', owner=o, reservation=0, seq=1, t=1.3),
                dict(kind='file-request-sent', owner=o, job=1, request=1, op='CHUNK', sequence=0, offset=0, bytes=85, started=2.0, returned=2.3, t=2.3),
                dict(kind='file-event-received', owner=o, job=1, request=1, generation=1, op='CHUNK', outcome=1, state=2, bytes=0, count=0, offset=85, t=2.5),
                dict(kind='file-receipt-sent', owner=o, job=1, request=1, generation=1, acked_generations=[1], started=2.6, returned=2.7, t=2.7),
                dict(kind='file-request-sent', owner=o, job=1, request=2, op='PUBLISH', sequence=0, offset=0, bytes=0, started=3.0, returned=3.1, t=3.1),
                dict(kind='file-event-received', owner=o, job=1, request=2, generation=2, op='PUBLISH', outcome=1, state=7, bytes=0, count=0, offset=0, t=3.3),
                dict(kind='file-receipt-sent', owner=o, job=1, request=2, generation=2, acked_generations=[2], started=3.4, returned=3.5, t=3.5)]

    def test_passing_log_is_ok(self):
        out = report.analyze(self.passing_rows())
        self.assertEqual((out['status'], out['mandatory_rejections']), ('ok', []))
        self.assertEqual(out['owners'][self.O]['files']['1']['operation_throughput']['payload_bytes'], 85)

    def test_orphan_ack_is_rejected(self):
        out = report.analyze([dict(kind='input-acked', t=1, owner='o', reservation=1, seq=99)])
        self.assertEqual(out['status'], 'rejected')
        self.assertIn('input-acked without matching input-sent', out['mandatory_rejections'][0])

    def test_unanswered_file_request_rejects_overall_status_and_cli(self):
        # Root's reproduction: a lone request row (missing fragment fields) must never be ok.
        out = report.analyze([dict(kind='file-request-sent', t=1, owner='o', job=1, request=1, op='CHUNK', bytes=1)])
        self.assertEqual((out['status'], out['owners']), ('rejected', {}))
        # Fully formed but unanswered: the per-job rejection propagates to the overall status.
        rows_ = [dict(kind='file-request-sent', t=1, owner='o', job=1, request=1, op='CHUNK', sequence=0, offset=0, bytes=1, started=0.5, returned=0.9)]
        out = report.analyze(rows_)
        self.assertEqual(out['status'], 'rejected')
        self.assertTrue(any('job 1' in r and 'unanswered' in r for r in out['mandatory_rejections']), out)
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp)/'session-0000'; session.mkdir()
            (session/'events.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows_))
            self.assertEqual(report.main(['--session', str(session), '--out', str(Path(tmp)/'out')]), 1)
            self.assertEqual(json.loads((Path(tmp)/'out/report.json').read_text())['status'], 'rejected')

    def test_non_finite_and_malformed_fields_are_rejected(self):
        good = self.passing_rows()
        with tempfile.TemporaryDirectory() as tmp:
            for text in ('{"kind":"input-acked","owner":"o","reservation":0,"seq":1,"t":NaN}\n',
                         '{"kind":"input-acked","owner":"o","reservation":0,"seq":1,"t":Infinity}\n',
                         '{"kind":"input-acked","owner":"o","reservation":0,"seq":1,"t":"1.0"}\n'):
                path = Path(tmp)/'events.jsonl'; path.write_text(text)
                with self.assertRaises(report.Rejected):
                    report.load(path)
        for bad in (dict(good[0], bytes=-1), dict(good[0], bytes='1'), dict(good[1], seq=0), dict(good[1], started=float('inf')),
                    dict(good[1], started=5.0), dict(good[3], bytes=-85), dict(good[5], acked_generations=[]), dict(good[4], generation=-1),
                    dict(good[0], t=-1.0), dict(good[0], t=float('nan')), dict(good[4], outcome=9), dict(good[3], op='EXEC')):
            out = report.analyze([bad])
            self.assertEqual(out['status'], 'rejected', repr(bad))
            self.assertEqual(out['owners'], {})

    def test_reviewer_siblings_negative_ids_orphan_receipt_float_bytes_partial_and_no_traceback(self):
        good = self.passing_rows()
        for bad in (dict(good[3], job=-1), dict(good[3], request=-1), dict(good[3], bytes=1.0), dict(good[3], bytes=-5),
                    dict(good[4], generation=0), dict(good[5], acked_generations=[])):
            out = report.analyze([bad])
            self.assertEqual((out['status'], out['owners']), ('rejected', {}), repr(bad))
        # orphan receipt (well-formed, but no request/event for it): rejection, never an exception
        orphan = [dict(kind='file-receipt-sent', owner='o', job=5, request=9, generation=1, acked_generations=[1], started=1.0, returned=1.1, t=1.2)]
        out = report.analyze(orphan)
        self.assertEqual(out['status'], 'rejected')
        self.assertIn('receipt for unseen generation', out['mandatory_rejections'][0])
        # unanswered request WITH a recorded fault -> partial (reported, never success)
        with_fault = [dict(good[3]), dict(kind='fault', reason='live lease uncertain', t=9.0)]
        out = report.analyze(with_fault)
        self.assertEqual((out['status'], out['mandatory_rejections']), ('partial', []))
        job = out['owners'][self.O]['files']['1']
        self.assertEqual((job['whole_job']['status'], job['operation_throughput']['status']), ('partial', 'partial'))
        # main() reports any analyzer error as rejected with nonzero exit, never a traceback
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp)/'session-0000'; session.mkdir()
            (session/'events.jsonl').write_text(json.dumps(good[0])+'\n')
            original = report.analyze
            report.analyze = lambda rows_: (_ for _ in ()).throw(RuntimeError('boom'))
            try:
                self.assertEqual(report.main(['--session', str(session), '--out', str(Path(tmp)/'out')]), 1)
            finally:
                report.analyze = original
            written = json.loads((Path(tmp)/'out/report.json').read_text())
            self.assertEqual(written['status'], 'rejected')
            self.assertIn('RuntimeError: boom', written['mandatory_rejections'][0])

    def test_duplicate_kind_with_conflicting_fields_is_rejected(self):
        good = self.passing_rows()
        conflicting = good+[dict(good[2], t=1.4)]  # second ACK for the same seq with a different time
        self.assertEqual(report.analyze(conflicting)['status'], 'rejected')
        conflicting = good+[dict(good[3], bytes=1)]  # same file request id reported twice with a different size
        self.assertEqual(report.analyze(conflicting)['status'], 'rejected')
        conflicting = good+[dict(good[4], bytes=7)]  # same generation twice
        self.assertEqual(report.analyze(conflicting)['status'], 'rejected')

    def test_random_single_field_corruption_never_yields_ok(self):
        """Every field the report reads is cross-checked: any single corruption is caught."""
        import random
        rng = random.Random(108)
        good = self.passing_rows()
        outcomes = collections.Counter()
        trials = 0
        while trials < 500:
            rows_ = [dict(r) for r in good]
            row = rng.choice(rows_)
            field = rng.choice([k for k in row if k != 'kind'])
            value = row[field]
            if type(value) in (int, float) and type(value) is not bool:
                is_time = field in ('t', 'started', 'returned')
                choices = ['nan', 'str', 'neg', 'drop', 'back'] if is_time else ['nan', 'str', 'neg', 'drop', 'shift', 'huge']
            elif type(value) is str:
                choices = ['drop', 'empty', 'other']
            else:
                choices = ['drop', 'empty', 'grow']
            mutation = rng.choice(choices)
            if mutation == 'drop':
                del row[field]
            elif mutation == 'nan':
                row[field] = float('nan')
            elif mutation == 'str':
                row[field] = str(value)
            elif mutation == 'neg':
                row[field] = -abs(value)-1
            elif mutation == 'back':
                row[field] = value-10
            elif mutation == 'shift':
                row[field] = value+rng.choice([-1, 1, 3])
            elif mutation == 'huge':
                row[field] = 10**9
            elif mutation == 'empty':
                row[field] = [] if type(value) is list else ''
            elif mutation == 'other':
                row[field] = 'XX'+value
            else:
                row[field] = value+[value[-1]+1]
            if row == good[rows_.index(row)]:
                continue  # a no-op mutation proves nothing
            trials += 1
            try:
                out = report.analyze(rows_)
            except Exception as exc:  # pragma: no cover - the assertion below reports it
                self.fail(f'trial {trials}: analyzer raised {exc!r} for {mutation} on {field} of {row["kind"]}')
            status = out['status']
            outcomes[status] += 1
            self.assertNotEqual(status, 'ok', f'trial {trials}: {mutation} on {field} of {row["kind"]} -> {rows_}')
            if status == 'rejected':
                self.assertTrue(out['mandatory_rejections'], 'rejected without a reason')
        self.assertGreater(outcomes['rejected'], 400, outcomes)


class OutsideVersusUnderTransferTests(model.ModelFixture, unittest.TestCase):
    def test_outside_and_under_p95_and_a3_delta(self):
        # 20 probes at 50 ms while the 4096-byte upload runs, 20 probes at 10 ms long after it published.
        under = [(1.0+i*0.6, b'k', 0.050) for i in range(20)]
        outside = [(80.0+i*0.6, b'k', 0.010) for i in range(20)]
        with patch.object(channel, 'DEPLOYED_WINDOW', 3):
            s, controls, workbench, ui, pump, device = TimingRecordTests.keyed_upload(self, keys=under+outside, hold_until=100.0)
        out = report.analyze(rows(s))
        self.assertEqual(out['status'], 'ok', out)
        inp = out['owners'][f'{model.OWNER:016x}']['input']
        probe = inp['fixed_size_probe']
        self.assertEqual((probe['under_transfer']['count'], probe['outside_transfer']['count']), (20, 20))
        self.assertGreaterEqual(probe['under_transfer']['p95'], 0.050)
        self.assertLess(probe['under_transfer']['p95'], 0.050+0.5)
        self.assertGreaterEqual(probe['outside_transfer']['p95'], 0.010)
        self.assertLess(probe['outside_transfer']['p95'], 0.010+0.2)
        a3 = inp['a3']['fixed_size_probe']
        self.assertEqual(a3['status'], 'ok')
        # Lease writes and paced-frame gaps change scheduler phase. Injected
        # ACK delay alone is not the end-to-end p95 difference; calculate the
        # independent oracle from actual enqueue/receipt observations instead.
        enqueues = [r for r in rows(s) if r['kind'] == 'input-enqueued']
        receipts = [r for r in rows(s) if r['kind'] == 'input-acked']
        self.assertEqual(len(enqueues), 40)
        self.assertEqual(len(receipts), 40)
        samples = [ack['t']-enq['t'] for enq, ack in zip(enqueues, receipts)]
        expected_under = sorted(samples[:20])[18]
        expected_outside = sorted(samples[20:])[18]
        self.assertAlmostEqual(probe['under_transfer']['p95'], expected_under)
        self.assertAlmostEqual(probe['outside_transfer']['p95'], expected_outside)
        self.assertAlmostEqual(a3['under_transfer_minus_outside_p95_ms'],
                               (expected_under-expected_outside)*1000)
        self.assertLess(a3['under_transfer_minus_outside_p95_ms'], 100.0)
        self.assertIs(a3['within_100ms'], True)
        # byte-weighted side: 20 bytes each is below MIN_BYTES -> insufficient, never ok
        self.assertEqual(inp['byte_weighted']['under_transfer']['status'], 'insufficient bytes')
        self.assertEqual(inp['a3']['byte_weighted']['status'], 'insufficient')

    def synthetic(self, samples, window=(10.0, 20.0)):
        o = 'cd'*8
        rows_ = [dict(kind='file-request-sent', owner=o, job=1, request=1, op='CHUNK', sequence=0, offset=0, bytes=85, started=window[0]-0.2, returned=window[0], t=window[0]),
                 dict(kind='file-event-received', owner=o, job=1, request=1, generation=1, op='CHUNK', outcome=1, state=2, bytes=0, count=0, offset=85, t=window[0]+1),
                 dict(kind='file-receipt-sent', owner=o, job=1, request=1, generation=1, acked_generations=[1], started=window[1]-0.1, returned=window[1], t=window[1]),
                 dict(kind='file-request-sent', owner=o, job=1, request=2, op='PUBLISH', sequence=0, offset=0, bytes=0, started=window[1]+0.1, returned=window[1]+0.2, t=window[1]+0.2),
                 dict(kind='file-event-received', owner=o, job=1, request=2, generation=2, op='PUBLISH', outcome=1, state=7, bytes=0, count=0, offset=0, t=window[1]+0.3),
                 dict(kind='file-receipt-sent', owner=o, job=1, request=2, generation=2, acked_generations=[2], started=window[1]+0.4, returned=window[1]+0.5, t=window[1]+0.5)]
        offset = 0
        for n, (enq, ack) in enumerate(samples, 1):
            rows_ += [dict(kind='input-enqueued', owner=o, enqueue=n, queue_offset=offset, bytes=1, queue_after=1, t=enq),
                      dict(kind='input-sent', owner=o, reservation=0, seq=n, bytes=1, queue_offset_start=offset, queue_offset_end=offset+1, started=enq, returned=enq, t=enq),
                      dict(kind='input-acked', owner=o, reservation=0, seq=n, t=ack)]
            offset += 1
        return o, sorted(rows_, key=lambda r: r['t'])

    def test_straddling_sample_counts_as_under_not_outside(self):
        o, rows_ = self.synthetic([(9.5, 10.5), (5.0, 6.0), (25.0, 26.0), (19.9, 20.6)])
        inp = report.analyze(rows_)['owners'][o]['input']
        self.assertEqual(inp['fixed_size_probe']['under_transfer']['count'], 2)   # both straddlers
        self.assertEqual(inp['fixed_size_probe']['outside_transfer']['count'], 2)
        self.assertEqual(inp['a3']['fixed_size_probe']['status'], 'insufficient')  # fewer than 20 probes per side

    def test_zero_outside_samples_is_insufficient_not_ok(self):
        o, rows_ = self.synthetic([(10.0+0.1*i, 10.05+0.1*i) for i in range(25)])
        inp = report.analyze(rows_)['owners'][o]['input']
        self.assertEqual(inp['fixed_size_probe']['under_transfer']['count'], 25)
        self.assertEqual(inp['fixed_size_probe']['outside_transfer'], {'status': 'insufficient probes', 'count': 0})
        self.assertEqual(inp['a3']['fixed_size_probe'], dict(status='insufficient', under_transfer_minus_outside_p95_ms=None, within_100ms=None))
        self.assertEqual(inp['a3']['byte_weighted']['status'], 'insufficient')
