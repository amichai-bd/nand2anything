"""Live measured Copy progress without history; no device or transport."""
import unittest
from types import SimpleNamespace

from ..n2l_copy_progress import copy_progress
from ..n2l_workbench_remote import RemoteOperations


class CopyProgressTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.remote = RemoteOperations(SimpleNamespace(), None, None, clock=lambda: self.now)
        self.state = dict(stage='upload-wait', index=0, files=[dict(size=1000)])

    def sample(self, at, sent, acknowledged):
        self.now = at
        self.remote._progress(1000, sent, acknowledged, 'Uploading')
        return copy_progress(self.state, self.remote.transfer)

    def test_no_history_measuring_then_live_acknowledged_rate_and_eta(self):
        initial = self.sample(0, 900, 0)
        self.assertEqual((initial['current'], initial['total']), (0, 1000))
        self.assertIn('0% · 0/1000 B · Measuring', initial['message'])
        self.assertIsNone(initial['eta_seconds'])
        live = self.sample(2, 900, 200)
        self.assertEqual(live['payload'], dict(current=200, total=1000, sent=900, staged=None, percent=20))
        self.assertEqual((live['rate_bps'], live['eta_seconds']), (100, 8))
        self.assertIn('20% · 200/1000 B · 100 B/s · ETA 8.0s', live['message'])
        stale = copy_progress(self.state, self.remote.transfer, now=8)
        self.assertEqual(stale['current'], 200)
        self.assertIsNone(stale['eta_seconds'])

    def test_recent_rate_tracks_slowdown_and_zero_delivery(self):
        for at, count in ((0, 0), (2, 200), (4, 400), (6, 600)):
            self.sample(at, count, count)
        slow = self.sample(12, 700, 650)
        self.assertAlmostEqual(slow['rate_bps'], 50 / 6)
        self.assertAlmostEqual(slow['eta_seconds'], 350 / (50 / 6))
        stalled = self.sample(18, 700, 650)
        self.assertIsNone(stalled['rate_bps'])
        self.assertIsNone(stalled['eta_seconds'])
        self.assertIn('Measuring', stalled['message'])

    def test_full_payload_and_replace_readback_remain_unfinished(self):
        self.sample(0, 0, 0)
        done = self.sample(2, 1000, 1000)
        self.assertEqual(done['phase'], 'verifying')
        self.assertIsNone(done['total'])
        self.assertNotIn('100%', done['message'])
        for stage in ('replace-inspect-wait', 'replace-hash-wait', 'replace-run-wait',
                      'replace-verify-stat-wait', 'replace-verify-read-wait'):
            self.state['stage'] = stage
            # Current backend download is verification, not a new copy payload.
            progress = copy_progress(self.state, dict(verb='Downloading', total=1000,
                                                      sent=0, acknowledged=0))
            self.assertEqual(progress['payload']['current'], 1000)
            self.assertIn('1000/1000 B transferred', progress['message'])
            self.assertIsNone(progress['current'])
            self.assertIsNone(progress['eta_seconds'])

    def test_empty_file_new_file_and_nearly_complete(self):
        near = self.sample(1, 1000, 999)
        self.assertIn('99%', near['message'])
        self.state['files'].append(dict(size=0))
        self.state['index'] = 1
        empty = copy_progress(self.state)
        self.assertEqual(empty['phase'], 'verifying')
        self.assertEqual(empty['payload']['current'], 0)
        self.assertIsNone(empty['total'])
        self.state['files'].append(dict(size=500))
        self.state['index'] = 2
        fresh = copy_progress(self.state)
        self.assertEqual((fresh['current'], fresh['total']), (0, 500))
        self.assertIsNone(fresh['rate_bps'])

    def test_download_uses_received_payload_and_cancel_has_no_eta(self):
        self.state['stage'] = 'guest-snapshot-wait'
        t = dict(verb='Downloading', total=1000, sent=750, acknowledged=500,
                 recent_rate_bps=50, recent_eta_seconds=10)
        progress = copy_progress(self.state, t)
        self.assertEqual((progress['current'], progress['eta_seconds']), (500, 10))
        self.state['stage'] = 'cancelling'
        cancelled = copy_progress(self.state, t)
        self.assertEqual(cancelled['phase'], 'cancelling')
        self.assertIsNone(cancelled['eta_seconds'])


class StagingTelemetryTests(unittest.TestCase):
    def test_header_padding_and_short_final_burst_do_not_count_as_payload(self):
        from .. import n2l_mailbox_transport as transport, n2l_mailbox_wire as wire
        from .. import n2l_workbench_wire as files
        from .test_n2l_mailbox_host import Memory
        class BurstMemory(Memory):
            def write(self, address, data, *, accepted=None):
                super().write(address, data)
                if accepted:
                    for end in range(256, len(data) + 256, 256):
                        accepted(min(end, len(data)))
        memory = BurstMemory()
        memory.reply = lambda data: wire.Record(3, int.from_bytes(data[8:12], 'little'), 123, 8,
                                               bytes(4) + b'\0\0', True).encode()
        mailbox = transport.Mailbox(memory, SimpleNamespace(update=lambda **kw: None), nonce=8)
        mailbox.epoch = 123
        for size in (1, 151, 152, 257, 33632, 65400):
            with self.subTest(bytes=size):
                accepted = []
                frame = files.Request(files.Operation.CHUNK, data=b'x' * size).frame(8, 1, 1, block=True)
                self.assertEqual(mailbox.exchange([frame], accepted=accepted.append), [])
                # Independent fixed wire contract:64 record +4 batch +24 envelope +13 request.
                expected = [min(end, size + 105) - 105 for end in range(256, size + 105 + 256, 256)]
                self.assertEqual(accepted, expected)
                self.assertEqual(accepted[-1], size)
                self.assertLessEqual(len(accepted), 256)

    def test_failed_burst_has_no_accepted_bytes_or_later_replay(self):
        from .. import n2l_mailbox_transport as transport
        bridge = transport.BridgeMemory.__new__(transport.BridgeMemory)
        bridge.session = SimpleNamespace(_check_stop=lambda: None, _guest_write_guard=lambda: None)
        writes = []
        def write(address, data):
            writes.append((address, data))
            if len(writes) == 2:
                raise OSError('unproven burst reply')
        bridge.exchange = SimpleNamespace(write_burst=write)
        accepted = []
        with self.assertRaisesRegex(OSError, 'unproven'):
            bridge.write(transport.WINDOW, b'x' * 700, accepted=accepted.append)
        self.assertEqual(accepted, [256])
        self.assertEqual(len(writes), 2)

    def test_source_timestamps_and_staged_rate_remain_distinct_from_guest_ack(self):
        remote = RemoteOperations(SimpleNamespace(), None, None, clock=lambda: 100)
        remote.file_pending = object()
        state = dict(stage='upload-wait', index=0, files=[dict(size=1000)])
        for observed, staged in ((0, 0), (2, 400)):
            remote.progress(dict(total=1000, sent=0, acknowledged=0, staged=staged,
                                 operation='CHUNK', cancelled=False, observed_at=observed))
        shown = copy_progress(state, remote.transfer, now=2)
        self.assertEqual((shown['current'], shown['basis']), (400, 'staged'))
        self.assertEqual((shown['rate_bps'], shown['eta_seconds']), (200, 3))
        self.assertEqual((shown['payload']['current'], shown['payload']['sent']), (0, 0))
        self.assertIn('Sending 1/1: 40%', shown['message'])
        self.assertIn('400/1000 B sent', shown['message'])
        self.assertIn('send ETA 3.0s', shown['message'])
        self.assertNotIn('guest ack', shown['message'])
        self.assertNotIn('staged', shown['message'])
        remote.progress(dict(total=1000, sent=0, acknowledged=0, staged=1000,
                             operation='CHUNK', cancelled=False, observed_at=5))
        waiting = copy_progress(state, remote.transfer, now=5)
        self.assertEqual(waiting['phase'], 'awaiting acknowledgement')
        self.assertEqual(waiting['message'], 'Waiting for FPGA confirmation 1/1: 1000/1000 B sent')
        self.assertIsNone(waiting['current'])
        self.assertIsNone(waiting['eta_seconds'])
        self.assertNotIn('100%', waiting['message'])

    def test_non_upload_telemetry_rejected_before_memory_mutation(self):
        from .. import n2l_mailbox_transport as transport, n2l_workbench_wire as files
        from .test_n2l_mailbox_host import Memory
        memory = Memory()
        mailbox = transport.Mailbox(memory, SimpleNamespace(update=lambda **kw: None), nonce=8)
        mailbox.epoch = 123
        frame = files.Request(files.Operation.SEAL).frame(8, 1, 1, block=True)
        with self.assertRaisesRegex(ValueError, 'upload CHUNK'):
            mailbox.exchange([frame], accepted=lambda count: None)
        self.assertEqual(memory.writes, [])

    def test_cancelled_and_failed_handback_never_claims_verification(self):
        from ..n2l_console_jobs import JobTracker
        for state, result in (('cancelling', None), ('running', {'bytes': 128})):
            app = SimpleNamespace(_guided={'stage': 'closing Files'}, _copy=None,
                                  workbench=SimpleNamespace(remote=None, saved_pending=False))
            job = dict(action='build.copy-to-fpga', state=state, result=result,
                       error={'code': 'cancelled' if state == 'cancelling' else 'operation_failed'},
                       _workflows={'_guided'}, _handles={})
            tracker = JobTracker.__new__(JobTracker)
            tracker.control = SimpleNamespace(app=app)
            tracker.update_progress(job)
            self.assertNotIn('verified', job['progress']['message'])
            self.assertIsNone(job['progress']['current'])
            self.assertIsNone(job['progress']['total'])
