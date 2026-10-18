"""Synthetic memory dumps and fake loader/camera; never opens hardware."""
import asyncio
import json
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from contextlib import asynccontextmanager

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from decoders import decode, validate
from video import Video, acquire
from camera import Camera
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
