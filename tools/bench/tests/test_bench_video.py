"""Synthetic memory dumps and fake loader/camera; never opens hardware."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from contextlib import asynccontextmanager

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from decoders import decode, validate
from video import Video, acquire
from camera import Camera, Capture, STDERR_LIMIT, STARTUP_LIMIT, MAX_JPEG
from ownership import Refused

ROOT = Path(__file__).resolve().parents[3]
FORMATS = {k: v['screen'] for k, v in json.loads((ROOT / 'cfg/bench.json').read_text())['projects'].items()}


class Decoders(unittest.TestCase):
    def test_known_dump_bits_rows_and_endpoints(self):
        dump = bytearray(16384); dump[0] = 1; dump[-1] = 128
        frame = decode(FORMATS['n2t'], {'pixels': dump})
        self.assertEqual(frame.rgb[:6], b'\0\0\0\xff\xff\xff')
        self.assertEqual(frame.rgb[-3:], b'\0'*3)
        shades = bytes([0b11100100]) * 5760
        self.assertEqual(decode(FORMATS['n2m'], {'pixels': shades}).rgb[:12],
                         bytes([255]*3 + [170]*3 + [85]*3 + [0]*3))
        palette = bytearray(1024); palette[4:8] = bytes([0x23, 1, 0, 0])
        pixels = bytearray(64000); pixels[320] = 1
        rgb = decode(FORMATS['n2d'], {'pixels': pixels, 'palette': palette}).rgb
        self.assertEqual(rgb[960:963], bytes([17, 34, 51]))
        self.assertEqual(rgb[:960], bytes(960))

    def test_text_uses_downloaded_font_enable_and_irgb(self):
        chars = bytearray(b' '*2400); chars[0] = 65; chars[1] = 27; chars[-1] = 90
        font = bytearray(4096); font[65*16] = 1
        dumps = dict(characters=chars, font=font, control=bytes([1,0,0,0,0xF0,0,0,0]))
        frame = decode(FORMATS['n2l'], dumps)
        self.assertEqual((len(frame.lines), len(frame.lines[0])), (30,80))
        self.assertEqual(frame.lines[0][:2], 'A ')
        self.assertEqual(frame.lines[-1][-1], 'Z')
        self.assertEqual(frame.rgb[:6], bytes([255]*3+[0]*3))
        self.assertNotIn('frame', frame.message(3.4))
        self.assertIn('frame', frame.message(3.4, True))
        dumps['control'] = bytes(8)
        self.assertEqual(set(decode(FORMATS['n2l'], dumps).rgb), {0})

    def test_reject_short_dump_and_bad_geometry(self):
        with self.assertRaises(ValueError):
            decode(FORMATS['n2t'], {'pixels': b''})
        with self.assertRaises(ValueError):
            validate(dict(format='mono-lsb', width=2**31, height=256))

    def test_reads_bounded_no_hold(self):
        class Client:
            def __init__(self): self.calls = []
            def read(self, address, length):
                self.calls.append((address,length)); return bytes(length)
        client = Client()
        acquire(client, FORMATS['n2d'])
        self.assertEqual(sum(n for _,n in client.calls),65024)
        self.assertTrue(all(0 < n <= 1024 and n % 4 == 0 for _,n in client.calls))
        self.assertEqual(client.calls[-1], (0x10030000,1024))


class Loader:
    def __init__(self):
        self.on_invalidate = []; self.current = 'n2d'; self.calls = 0; self.closed = False
        self.entered = threading.Event(); self.release = threading.Event(); self.release.set()
        self.active = 0; self.maximum = 0; self.lock = asyncio.Lock()
    def project(self, _): return self.current
    @asynccontextmanager
    async def session(self, _):
        async with self.lock:
            self.active += 1; self.maximum = max(self.maximum,self.active)
            try: yield self
            finally: self.active -= 1; self.closed = True
    def read(self, _, length):
        self.calls += 1; self.entered.set()
        if not self.release.wait(2): raise RuntimeError('fake read timeout')
        return bytes(length)


def bench():
    messages = {}; sessions = {}; callbacks = []
    def register(_, close):
        callbacks.append(close)
        return lambda: callbacks.remove(close) if close in callbacks else None
    async def ready(_): pass
    async def send(ws, msg): messages.setdefault(ws,[]).append(msg)
    b = SimpleNamespace(registry=SimpleNamespace(boards={'b':object()},projects={
        'n2d':dict(screen=FORMATS['n2d'],boards={'b':dict(adopted=False,endpoint={'present':True})})}),
        loader=Loader(),handlers={},sockets={'b':sessions},ended=lambda s:False,send=send,
        ownership=SimpleNamespace(add_session=register,_ready=ready))
    b.messages=messages; b.callbacks=callbacks
    return b


class Streams(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.b = bench(); self.v = Video(self.b)
        self.b.sockets['b'].update(a=object(),z=object())
    async def asyncTearDown(self):
        self.b.loader.release.set(); await self.v.close()

    async def test_refresh_metadata_and_shared_subscription(self):
        await self.v.refresh(self.b,'b','a',{})
        self.assertNotIn('frame',self.b.messages['a'][-1])
        await self.v.subscribe(self.b,'b','a',dict(enabled=True))
        await self.v.subscribe(self.b,'b','z',dict(enabled=True,frames=True))
        await asyncio.sleep(.12)
        self.assertEqual(self.b.loader.maximum,1)
        self.assertTrue(any('frame' in m for m in self.b.messages['z']))
        await self.v.disconnect('b','a')
        self.assertIn('z',self.v.boards['b'].subscribers)
        await self.v.disconnect('b','z')
        self.assertIsNone(self.v.boards['b'].task)
        self.assertFalse(self.b.callbacks)

    async def test_invalidation_discards_inflight_and_cancellation_drains_io(self):
        self.b.loader.release.clear()
        task = asyncio.create_task(self.v.refresh(self.b,'b','a',{}))
        await asyncio.to_thread(self.b.loader.entered.wait,1)
        await self.v.invalidate('b','reprogram')
        task.cancel(); await asyncio.sleep(.02)
        self.assertFalse(self.b.loader.closed)
        self.b.loader.release.set()
        await asyncio.gather(task,return_exceptions=True)
        self.assertTrue(self.b.loader.closed)
        self.assertEqual([m['type'] for m in self.b.messages['a']],['screen-invalidated'])

    async def test_invalid_input_and_unadopted_never_read(self):
        await self.v.subscribe(self.b,'b','a',dict(enabled='yes'))
        self.b.loader.current = None
        await self.v.refresh(self.b,'b','a',{})
        self.assertEqual(self.b.loader.calls,0)
        self.assertEqual(self.b.messages['a'][-1]['action'],'screen')

    async def test_missing_endpoint_refused_even_with_overall_adopted_flag(self):
        pair = self.b.registry.projects['n2d']['boards']['b']
        pair.update(adopted=True)
        pair.pop('endpoint')
        await self.v.refresh(self.b,'b','a',{})
        self.assertEqual(self.b.loader.calls,0)
        self.assertEqual(self.b.messages['a'][-1]['category'],'unavailable')

    async def test_detach_clears_subscribers_and_cache(self):
        await self.v.subscribe(self.b,'b','a',dict(enabled=True))
        await asyncio.sleep(.06)
        await self.v.close_board('b')
        self.assertIsNone(self.v.boards['b'].cache)
        self.assertFalse(self.v.boards['b'].subscribers)


class VideoLifecycle(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.b = bench(); self.v = Video(self.b)
        self.b.sockets['b'].update(a=object(), z=object())
        self.original_invalidate = self.v.invalidate
        self.entered = asyncio.Event()
        self.release = threading.Event()
        self.finished = threading.Event()
        self.fail = False
        self.loop = asyncio.get_running_loop()
        original = self.b.loader.read
        def read(address, length):
            if not self.finished.is_set():
                self.loop.call_soon_threadsafe(self.entered.set)
                if not self.release.wait(5):
                    raise AssertionError('test did not release fake READ')
                self.finished.set()
                if self.fail:
                    raise OSError('fake endpoint failure')
            return original(address, length)
        self.b.loader.read = read

    async def asyncTearDown(self):
        self.release.set()
        self.v.invalidate = self.original_invalidate
        await asyncio.wait_for(self.v.close(), 2)

    async def cancel_twice(self, task):
        # Acknowledge delivery at the shield boundary, rather than sleeping and
        # hoping the first cancellation has reached the drain await.
        delivered = asyncio.Queue()
        shield = asyncio.shield
        async def observed(awaitable):
            try:
                return await shield(awaitable)
            except asyncio.CancelledError:
                if asyncio.current_task() is task:
                    delivered.put_nowait(None)
                raise
        with patch('video.asyncio.shield', observed):
            started = self.loop.create_future()
            self.loop.call_soon(started.set_result, None)
            await started
            # Begin with the next shield boundary; a pending initial shield may
            # have been created before this observer was installed.
            task.cancel()
            barrier = self.loop.create_future()
            self.loop.call_soon(barrier.set_result, None)
            await barrier
            for _ in range(2):
                task.cancel()
                notice = asyncio.create_task(delivered.get())
                done, _ = await asyncio.wait((notice, task), timeout=1,
                                             return_when=asyncio.FIRST_COMPLETED)
                if not notice.done():
                    notice.cancel()
                    await asyncio.gather(notice, return_exceptions=True)
                self.assertFalse(task.done(), 'cleanup ended before blocked READ completed')
                self.assertIn(notice, done, 'cancellation did not reach the drain boundary')
                self.assertFalse(self.b.loader.closed)
                self.assertFalse(self.finished.is_set())

    async def check_read_cancellation(self, fail):
        self.fail = fail
        reader = asyncio.create_task(self.v.refresh(self.b, 'b', 'a', {}))
        await asyncio.wait_for(self.entered.wait(), 1)
        await self.cancel_twice(reader)
        attempting, acquired = asyncio.Event(), asyncio.Event()
        async def compete():
            attempting.set()
            async with self.b.loader.session('b'):
                acquired.set()
                self.assertTrue(self.finished.is_set())
        contender = asyncio.create_task(compete())
        await asyncio.wait_for(attempting.wait(), 1)
        self.assertFalse(acquired.is_set())
        self.assertEqual(self.b.loader.active, 1)
        self.release.set()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(reader, 2)
        await asyncio.wait_for(contender, 2)
        self.assertTrue(self.b.loader.closed)
        self.assertEqual(self.b.loader.maximum, 1)
        self.assertFalse(self.b.messages.get('a'))

    async def test_repeated_cancel_keeps_lease_until_read_finishes(self):
        await self.check_read_cancellation(False)

    async def test_repeated_cancel_drains_read_exception_before_lease_release(self):
        await self.check_read_cancellation(True)

    async def test_resubscribe_during_disconnect_retains_detach_callback(self):
        await self.v.subscribe(self.b, 'b', 'a', {'enabled': True})
        await asyncio.wait_for(self.entered.wait(), 1)
        state = self.v.boards['b']; old = state.task
        removed = asyncio.Event()
        class Subscribers(dict):
            def pop(self, key, default=None):
                value = super().pop(key, default)
                removed.set()
                return value
        state.subscribers = Subscribers(state.subscribers)
        leaving = asyncio.create_task(self.v.disconnect('b', 'a'))
        await asyncio.wait_for(removed.wait(), 1)
        joining = asyncio.create_task(self.v.subscribe(self.b, 'b', 'z', {'enabled': True}))
        barrier = self.loop.create_future()
        self.loop.call_soon(barrier.set_result, None)
        await barrier
        self.assertFalse(joining.done())
        self.assertIs(state.task, old)
        self.assertEqual(len(self.b.callbacks), 1)
        published = asyncio.Event()
        send = self.b.send
        async def observe(ws, message):
            await send(ws, message)
            if ws == 'z' and message['type'] == 'screen' and not published.is_set():
                self.release.clear(); self.finished.clear(); self.entered.clear()
                self.b.loader.closed = False
                published.set()
        self.b.send = observe
        self.release.set()
        await asyncio.wait_for(leaving, 2)
        await asyncio.wait_for(joining, 2)
        self.assertTrue(old.done())
        self.assertIsNot(state.task, old)
        self.assertEqual(len(self.b.callbacks), 1)
        replacement = state.task
        await asyncio.wait_for(published.wait(), 1)
        await asyncio.wait_for(self.entered.wait(), 1)
        # The registered callback, not a direct close call, must own the new worker.
        detaching = asyncio.create_task(self.b.callbacks[0]())
        await self.cancel_twice(detaching)
        await self.v.subscribe(self.b, 'b', 'a', {'enabled': True})
        self.assertFalse(state.subscribers)
        self.assertEqual(self.b.messages['a'][-1]['category'], 'unavailable')
        self.release.set()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(detaching, 2)
        self.assertTrue(replacement.done())
        self.assertFalse(state.subscribers)
        self.assertIsNone(state.cache)
        self.assertIsNone(state.task)
        self.assertFalse(self.b.callbacks)

    async def test_read_exception_releases_lease_and_reports_error(self):
        self.fail = True
        reader = asyncio.create_task(self.v.refresh(self.b, 'b', 'a', {}))
        await asyncio.wait_for(self.entered.wait(), 1)
        self.release.set()
        await asyncio.wait_for(reader, 2)
        self.assertTrue(self.finished.is_set())
        self.assertTrue(self.b.loader.closed)
        self.assertEqual(self.b.loader.active, 0)
        self.assertEqual(self.b.messages['a'][-1]['category'], 'read-failed')

    async def test_detach_notification_exception_still_drains_worker(self):
        await self.v.subscribe(self.b, 'b', 'a', {'enabled': True})
        await asyncio.wait_for(self.entered.wait(), 1)
        state = self.v.boards['b']; worker = state.task
        invalidated = asyncio.Event()
        invalidate = self.v.invalidate
        async def broken(board, reason):
            await invalidate(board, reason)
            invalidated.set()
            raise RuntimeError('fake notification failure')
        self.v.invalidate = broken
        closing = asyncio.create_task(self.b.callbacks[0]())
        await asyncio.wait_for(invalidated.wait(), 1)
        self.assertFalse(closing.done())
        self.assertFalse(self.b.loader.closed)
        self.assertEqual(len(self.b.callbacks), 1)
        self.release.set()
        try:
            with self.assertRaisesRegex(RuntimeError, 'fake notification failure'):
                await asyncio.wait_for(closing, 2)
        finally:
            self.v.invalidate = invalidate
        self.assertTrue(worker.done())
        self.assertFalse(self.b.callbacks)
        self.assertIsNone(state.task)
        self.assertEqual(state.closing, 0)

    async def test_repeated_disconnect_and_shutdown_join_blocked_worker(self):
        await self.v.subscribe(self.b, 'b', 'a', {'enabled': True})
        await asyncio.wait_for(self.entered.wait(), 1)
        state = self.v.boards['b']; worker = state.task
        leaving = asyncio.create_task(self.v.disconnect('b', 'a'))
        await self.cancel_twice(leaving)
        closing = asyncio.create_task(self.v.close())
        await self.cancel_twice(closing)
        again = asyncio.create_task(self.v.disconnect('b', 'a'))
        joining = asyncio.create_task(self.v.subscribe(self.b, 'b', 'z', {'enabled': True}))
        self.assertEqual(len(self.b.callbacks), 1)
        self.release.set()
        for task in (leaving, closing):
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)
        await asyncio.wait_for(asyncio.gather(again, joining), 2)
        self.assertTrue(worker.done())
        self.assertIsNone(state.task)
        self.assertFalse(state.subscribers)
        self.assertFalse(self.b.callbacks)
        self.assertIsNone(state.cache)


class Cameras(unittest.IsolatedAsyncioTestCase):
    async def test_two_viewers_one_capture_last_leave_closes(self):
        b = bench(); b.registry.board = lambda _:object()
        instances = []
        class Fake:
            def __init__(self): self.closed=False; instances.append(self)
            async def open(self,_): pass
            async def read(self): return b'\xff\xd8data\xff\xd9'
            async def close(self): self.closed=True
        camera=Camera(b,Fake)
        q1=await camera.join('de2-115');q2=await camera.join('de2-115')
        await asyncio.wait_for(q1.get(),1);await asyncio.sleep(.15)
        self.assertEqual(len(instances),1);self.assertEqual(q2.qsize(),1)
        await camera.leave(q1);self.assertFalse(instances[0].closed)
        await camera.leave(q2);self.assertTrue(instances[0].closed)
        self.assertIsNone(camera.latest)

    async def test_failed_capture_released_and_other_board_refused(self):
        b=bench();b.registry.board=lambda _:object()
        closed=[]
        class Fake:
            async def open(self,_): raise RuntimeError('missing DV20')
            async def close(self): closed.append(True)
        camera=Camera(b,Fake)
        with self.assertRaises(ValueError): await camera.join('de10-lite')
        q=await camera.join('de2-115')
        self.assertIsInstance(await asyncio.wait_for(q.get(),1),RuntimeError)
        await camera.leave(q);self.assertEqual(closed,[True])


class CameraCleanup(unittest.IsolatedAsyncioTestCase):
    """Use actual temporary fds and controllable pipes; never spawn/open a device."""
    class Process:
        pid = 987654321
        returncode = None
        def __init__(self):
            self.stdout, self.stderr = asyncio.StreamReader(), asyncio.StreamReader()
            self.stdout.feed_eof()
            self.waiting, self.exited = asyncio.Event(), asyncio.Event()
            self.kills = self.waits = 0
        def kill(self): self.kills += 1
        async def wait(self):
            self.waits += 1
            self.waiting.set()
            await self.exited.wait()
            self.returncode = -9
            self.stderr.feed_eof()
            return self.returncode

    async def asyncSetUp(self):
        self.file = tempfile.TemporaryFile()
        self.fd = os.dup(self.file.fileno())
        self.process = self.Process()
        self.capture = Capture()
        self.capture.lock = self.fd
        self.capture.process = self.process
        self.capture._stderr_task = asyncio.create_task(self.capture.drain(self.process.stderr, True))
        self.b = bench()
        self.b.registry.board = lambda _: object()
        self.b.presence = SimpleNamespace(own_pids=set())
        async def opened(_): pass
        self.capture.open = opened
        self.camera = Camera(self.b, lambda: self.capture)

    async def asyncTearDown(self):
        self.process.exited.set()
        await self.camera.close()
        await self.capture.close()
        self.file.close()

    def assert_released(self):
        with self.assertRaises(OSError): os.fstat(self.fd)
        self.assertIsNone(self.capture.lock)
        self.assertFalse(self.b.presence.own_pids)
        self.assertEqual((self.process.kills, self.process.waits), (1, 1))

    async def test_error_is_published_only_after_reap_unlock_and_stderr_drain(self):
        self.process.stderr.feed_data(b'x' * (STDERR_LIMIT * 4) + b'unsupported frame rate')
        queue = await self.camera.join('de2-115')
        await asyncio.wait_for(self.process.waiting.wait(), 1)
        self.assertTrue(queue.empty())
        os.fstat(self.fd)  # lock still retained until confirmed exit
        self.assertIn(self.process.pid, self.b.presence.own_pids)
        self.process.exited.set()
        error = await asyncio.wait_for(queue.get(), 1)
        self.assertIn('ended before JPEG start', str(error))
        self.assertIn('unsupported frame rate', str(error))
        self.assertEqual(len(self.capture.stderr_tail), STDERR_LIMIT)
        await self.camera.leave(queue)  # the HTTP refusal path
        self.assert_released()

    async def test_repeated_cancel_of_last_leave_joins_cleanup_and_clears_owned_pid(self):
        queue = await self.camera.join('de2-115')
        await asyncio.wait_for(self.process.waiting.wait(), 1)
        leaving = asyncio.create_task(self.camera.leave(queue))
        for _ in range(3):
            await asyncio.sleep(0)
            leaving.cancel()
        await asyncio.sleep(0)
        self.assertFalse(leaving.done())
        os.fstat(self.fd)
        self.process.exited.set()
        with self.assertRaises(asyncio.CancelledError): await leaving
        self.assert_released()
        self.assertIsNone(self.camera.unregister)

    async def test_close_is_idempotent_and_signals_only_owned_process_without_unlink(self):
        foreign = self.Process()
        with patch('camera.os.kill', side_effect=AssertionError('foreign signal')), \
                patch('camera.os.unlink', side_effect=AssertionError('lock unlink')):
            first = asyncio.create_task(self.capture.close())
            await asyncio.wait_for(self.process.waiting.wait(), 1)
            second = asyncio.create_task(self.capture.close())
            for _ in range(3):
                first.cancel()
                await asyncio.sleep(0)
            self.assertFalse(first.done())
            os.fstat(self.fd)
            self.process.exited.set()
            with self.assertRaises(asyncio.CancelledError): await first
            await second
            await self.capture.close()
            self.assertEqual(foreign.kills, 0)
        self.assert_released()

    async def test_cancelled_spawn_is_joined_reaped_and_uses_supported_capture_rate(self):
        # Replace the setup capture with one whose subprocess creation is delayed.
        self.process.exited.set()
        await self.capture.close()
        self.fd = os.dup(self.file.fileno())
        self.capture = Capture()
        self.process = self.Process()
        spawned, release = asyncio.Event(), asyncio.Event()
        calls = []
        async def spawn(*args, **kwargs):
            calls.append((args, kwargs)); spawned.set()
            await release.wait()
            return self.process
        with patch('camera.registered_camera', return_value='/synthetic-device'), \
                patch('camera.device_lock', return_value=self.fd), \
                patch('camera.ProcScan') as scan, \
                patch('camera.asyncio.create_subprocess_exec', side_effect=spawn):
            scan.return_value.holders.return_value = []
            opening = asyncio.create_task(self.capture.open(object()))
            await asyncio.wait_for(spawned.wait(), 1)
            for _ in range(3):
                opening.cancel()
                await asyncio.sleep(0)
            self.assertFalse(opening.done())
            release.set()
            await asyncio.wait_for(self.process.waiting.wait(), 1)
            os.fstat(self.fd)
            self.process.exited.set()
            with self.assertRaises(asyncio.CancelledError): await opening
        args, kwargs = calls[0]
        self.assertEqual(args[args.index('-framerate') + 1], '30')
        self.assertEqual(kwargs['stderr'], asyncio.subprocess.PIPE)
        self.assert_released()


class CameraFraming(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def jpeg():
        """Synthetic baseline 1x1 gray JPEG: zero DC coefficient and AC EOB."""
        def segment(marker, payload):
            return bytes([255, marker]) + (len(payload) + 2).to_bytes(2, 'big') + payload
        counts = b'\x01' + bytes(15)
        return (b'\xff\xd8' + segment(0xe1, b'metadata\xff\xd9\xff\xd8') +
                segment(0xdb, b'\0' + bytes([1]) * 64) +
                segment(0xc0, bytes([8, 0, 1, 0, 1, 1, 1, 0x11, 0])) +
                segment(0xc4, b'\0' + counts + b'\0' + b'\x10' + counts + b'\0') +
                segment(0xda, bytes([1, 1, 0, 0, 63, 0])) + b'\x3f\xff\xd9')

    def capture(self, chunks):
        class Stream:
            async def read(self, _): return chunks.pop(0) if chunks else b''
        capture = Capture()
        capture.process = SimpleNamespace(stdout=Stream())
        return capture

    async def test_startup_partial_frame_and_split_soi_then_two_complete_frames(self):
        frame = self.jpeg()
        prefix = b'partial\xff\x00scan\xff\xd9'
        capture = self.capture([prefix + b'\xff', frame[1:-1], frame[-1:] + frame])
        self.assertEqual(await capture.read(), frame)
        self.assertEqual(capture.startup_discarded, len(prefix))
        self.assertEqual(await capture.read(), frame)
        self.assertEqual(capture.buffer, b'')

    async def test_discard_bound_and_no_start_marker(self):
        frame = self.jpeg()
        capture = self.capture([b'x' * STARTUP_LIMIT, frame])
        self.assertEqual(await capture.read(), frame)
        for chunks in ([b'x' * STARTUP_LIMIT, b'x', frame],
                       [b'x' * 16384] * (STARTUP_LIMIT // 16384 + 1)):
            with self.subTest(chunks=len(chunks)):
                with self.assertRaisesRegex(ValueError, 'discard bound'):
                    await self.capture(chunks).read()
        with self.assertRaisesRegex(ValueError, 'before JPEG start'):
            await self.capture([b'partial frame without SOI']).read()

    async def test_startup_wait_is_time_bounded(self):
        class Silent:
            async def read(self, _): await asyncio.Event().wait()
        capture = Capture(); capture.process = SimpleNamespace(stdout=Silent())
        with self.assertRaises(TimeoutError): await capture.read()

    async def test_truncated_and_malformed_frames_fail_without_resync(self):
        frame = self.jpeg()
        for data in (frame[:-2], frame[:7]):
            with self.subTest(length=len(data)):
                with self.assertRaisesRegex(ValueError, 'truncated'):
                    await self.capture([data]).read()
        for data in (b'\xff\xd8garbage\xff\xd9', b'\xff\xd8\xff\xe1\x00\x01',
                     b'\xff\xd8\xff\xd9'):
            with self.subTest(data=data):
                with self.assertRaises(ValueError): await self.capture([data]).read()
        capture = self.capture([frame + b'junk' + frame])
        self.assertEqual(await capture.read(), frame)
        with self.assertRaisesRegex(ValueError, 'malformed JPEG start'): await capture.read()

    async def test_complete_oversize_and_unterminated_oversize_both_fail(self):
        frame = self.jpeg()
        for suffix in (b'\xff\xd9', b''):
            with self.subTest(complete=bool(suffix)):
                data = frame[:-2] + b'a' * (MAX_JPEG - len(frame) + 3) + suffix
                chunks = [data[i:i + 16384] for i in range(0, len(data), 16384)]
                with self.assertRaisesRegex(ValueError, 'frame exceeds bound'):
                    await self.capture(chunks).read()



class RaceCoverage(unittest.IsolatedAsyncioTestCase):
    async def test_generation_invalidation_suppresses_finished_old_frame(self):
        b=bench(); b.sockets['b']['a']=object(); v=Video(b)
        frame=await v.read('b'); generation=v.boards['b'].generation
        await v.invalidate('b','load')
        await v.publish('b',frame,[('a',False)],generation)
        self.assertEqual([m['type'] for m in b.messages['a']],['screen-invalidated'])
        await v.close()

    async def test_slow_viewer_does_not_queue_frames(self):
        b=bench(); b.sockets['b']['a']=object(); v=Video(b)
        async def blocked(*_): await asyncio.Event().wait()
        b.send=blocked; v.boards['b'].subscribers['a']=False
        await v.send('b','a',{})
        self.assertFalse(v.boards['b'].subscribers)
        b.sockets['b'].clear(); await v.close()

    async def test_error_never_retries_poisoned_endpoint(self):
        b=bench(); b.sockets['b']['a']=object(); v=Video(b)
        def fail(*_): b.loader.calls+=1; raise RuntimeError('poisoned')
        b.loader.read=fail
        await v.subscribe(b,'b','a',dict(enabled=True))
        await asyncio.sleep(.2)
        self.assertEqual(b.loader.calls,1)
        self.assertEqual(b.messages['a'][-1]['category'],'read-failed')
        await v.close()


class FormatOwnership(unittest.TestCase):
    def test_n2d_live_window_addresses_match_rtl(self):
        rtl=(ROOT/'src/nand2doom/rtl/other/n2d_pkg.sv').read_text()
        self.assertIn("N2D_MEM_SCREEN_BASE    = 32'h1002_0000",rtl)
        self.assertIn("N2D_MEM_PALETTE_BASE   = 32'h1003_0000",rtl)
        self.assertEqual(FORMATS['n2d']['windows']['pixels']['address'],0x10020000)
        self.assertEqual(FORMATS['n2d']['windows']['palette']['address'],0x10030000)
        self.assertFalse(FORMATS['n2t'].get('windows'))
        self.assertFalse(FORMATS['n2m'].get('windows'))


class CameraIdentity(unittest.TestCase):
    def test_shared_device_lock_refuses_second_holder(self):
        import tempfile
        import os
        from camera import device_lock
        with tempfile.NamedTemporaryFile() as device:
            fd=device_lock(device.name)
            try:
                with self.assertRaises(BlockingIOError): device_lock(device.name)
            finally: os.close(fd)
            fd=device_lock(device.name);os.close(fd)

    def test_registered_room_camera_is_refused(self):
        from camera import registered_camera
        from unittest.mock import patch
        board=SimpleNamespace(id='de2-115',has_camera=True,camera='/dev/v4l/by-id/test-camera')
        with patch.object(Path,'resolve',return_value=Path('/dev/video99')), \
                patch.object(Path,'read_text',return_value='USB Camera'):
            with self.assertRaisesRegex(ValueError,'not the DV20'): registered_camera(board)

if __name__ == '__main__': unittest.main()
