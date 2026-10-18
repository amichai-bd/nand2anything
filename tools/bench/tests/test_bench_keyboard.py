"""Fake-only keyboard lifetime and cable arbitration tests; never opens hardware."""
import asyncio
import io
import os
import subprocess
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from keyboard import Keyboard, Worker, jtag
from ownership import Ownership, Refused


class FakeTransport:
    """Wire-level common endpoint acceptance; observable PS/2 bytes are the oracle."""
    def __init__(self):
        self.word = 0x5a << 56
        self.total = 0
        self.codes = bytearray()
        self.fail = False
        self.scans = 0

    def scan(self, ir, value=0, **_kw):
        self.scans += 1
        if self.fail:
            raise jtag.TransferError('lost reply')
        if ir == 1:
            size, seq = (value >> 48) & 7, (value >> 40) & 255
            self.codes.extend((value & 0xffffffff).to_bytes(4, 'little')[:size])
            self.total += size
            self.word = (0x5a << 56) | (1 << 51) | (size << 48) | (seq << 32) | self.total
        return self.word


class Adapter:
    def __init__(self, board, _pids):
        self.board = board
        self.transport = FakeTransport()
        self.opened = self.closed = False
        self.wait = None
        self.entered = threading.Event()

    def open(self):
        self.entered.set()
        if self.wait:
            self.wait.wait(3)
        self.session = jtag.Session(self.transport)
        self.opened = True

    def send(self, codes):
        jtag.send_all(self.session, codes, deadline=time.monotonic() + 1)

    def close(self):
        self.closed = True


class KeyboardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.boards = {name: SimpleNamespace(id=name, name=name) for name in ('a', 'b')}
        registry = SimpleNamespace(boards=self.boards, board=self.boards.__getitem__)
        async def probe():
            return {name: dict(ready=True) for name in self.boards}
        presence = SimpleNamespace(probe=probe, own_pids=set())
        self.messages, self.workers = [], []
        async def send(ws, data):
            self.messages.append((ws, data))
        self.busy = None
        loader = SimpleNamespace(on_invalidate=[], view=lambda _: dict(busy=self.busy))
        self.bench = SimpleNamespace(registry=registry, presence=presence, handlers={}, loader=loader,
                                     send=send, ownership=Ownership(registry, presence))
        self.bench.ownership.attached = dict.fromkeys(self.boards, 1)
        self.pause = None
        def factory(*args):
            worker = Adapter(*args)
            worker.wait = self.pause
            self.workers.append(worker)
            return worker
        self.keyboard = Keyboard(self.bench, factory)
        self.ws = object()

    async def asyncTearDown(self):
        await self.keyboard.close()

    async def mode(self, action, board='a', ws=None):
        await self.keyboard.handle(self.bench, board, ws or self.ws, dict(type='keyboard', action=action))

    async def key(self, code, down=True, repeat=False, board='a', ws=None):
        await self.keyboard.handle(self.bench, board, ws or self.ws,
                                   dict(type='key', code=code, down=down, repeat=repeat))

    async def test_held_repeat_reverse_release_one_worker(self):
        await self.mode('start')
        await self.key('ShiftLeft')
        await self.key('ArrowLeft')
        await self.key('ArrowLeft', repeat=True)
        await self.key('ArrowLeft')  # duplicate down is not typematic
        await self.mode('release')
        self.assertEqual(self.workers[0].transport.codes, bytes.fromhex('12 e0 6b e0 6b e0 f0 6b f0 12'))
        self.assertEqual(len(self.workers), 1)
        self.assertFalse(self.workers[0].closed)
        await self.mode('stop')
        self.assertTrue(self.workers[0].closed)

    async def test_terminal_chord_and_extended_break(self):
        await self.mode('start')
        for code, down in [('ControlLeft', True), ('KeyQ', True), ('KeyQ', False), ('ControlLeft', False)]:
            await self.key(code, down)
        self.assertEqual(self.workers[0].transport.codes, bytes.fromhex('14 15 f0 15 f0 14'))
        await self.keyboard.disconnect('a', self.ws)
        self.assertFalse(self.keyboard.states)

    async def test_error_never_replayed_or_released_and_requires_start(self):
        await self.mode('start')
        await self.key('KeyA')
        worker = self.workers[0]
        worker.transport.fail = True
        await self.key('KeyB')
        scans = worker.transport.scans
        await self.key('KeyA', False)
        self.assertEqual(scans, worker.transport.scans)
        self.assertEqual(worker.transport.codes, b'\x1c')
        self.assertTrue(worker.closed)
        self.assertTrue(any('no replay' in m.get('error', '') for _, m in self.messages))
        await self.mode('start')
        self.assertEqual(len(self.workers), 2)
        self.assertEqual(self.workers[1].transport.codes, b'')

    async def test_other_socket_cannot_type_stop_or_activate(self):
        await self.mode('start')
        other = object()
        await self.mode('start', ws=other)
        await self.key('KeyA', ws=other)
        await self.mode('stop', ws=other)
        await self.keyboard.disconnect('a', other)
        self.assertFalse(self.workers[0].closed)
        self.assertEqual(self.workers[0].transport.codes, b'')
        self.assertFalse(any(m['active'] for ws, m in self.messages if ws is other))

    async def test_program_hook_closes_before_cable_and_rejects_reopen(self):
        await self.mode('start')
        await self.key('KeyA')
        self.busy = 'program'
        await self.bench.loader.on_invalidate[0]('a', 'reprogram')
        async with self.bench.ownership.cable('a'):
            self.assertTrue(self.workers[0].closed)
            await self.mode('start')
        self.assertEqual(len(self.workers), 1)
        self.assertEqual(self.workers[0].transport.codes, bytes.fromhex('1c f0 1c'))

    async def test_program_begins_during_startup(self):
        self.pause = threading.Event()
        task = asyncio.create_task(self.mode('start'))
        while not self.workers or not self.workers[0].entered.is_set():
            await asyncio.sleep(.001)
        self.busy = 'program'
        self.pause.set()
        await task
        self.assertTrue(self.workers[0].closed)
        self.assertFalse(any(m['active'] for _, m in self.messages))

    async def test_cancelled_start_joins_worker_then_releases_cable(self):
        self.pause = threading.Event()
        task = asyncio.create_task(self.mode('start'))
        while not self.workers or not self.workers[0].entered.is_set():
            await asyncio.sleep(.001)
        task.cancel()
        await asyncio.sleep(.01)
        self.assertTrue(self.bench.ownership._cable['a'].locked())
        self.assertFalse(task.done())
        self.pause.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(self.workers[0].closed)
        self.assertFalse(self.bench.ownership._cable['a'].locked())

    async def test_detach_and_other_board_independence(self):
        await self.mode('start')
        await self.mode('start', board='b')
        await self.key('KeyA')
        await asyncio.wait_for(self.bench.ownership.detach('a'), 1)
        self.assertTrue(self.workers[0].closed)
        self.assertFalse(self.workers[1].closed)
        self.assertEqual(self.workers[0].transport.codes, bytes.fromhex('1c f0 1c'))
        await self.keyboard.disconnect('a', self.ws)  # idempotent

    async def test_cancelled_foreign_socket_cannot_stop_controller(self):
        await self.mode('start')
        async with self.keyboard.locks['a']:
            task = asyncio.create_task(self.mode('stop', ws=object()))
            await asyncio.sleep(.01)
            task.cancel()
            task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(self.workers[0].closed)
        self.assertIn('a', self.keyboard.states)

    async def test_detach_refuses_start_after_session_snapshot(self):
        await self.mode('start')
        async with self.bench.ownership._uart['a']:
            task = asyncio.create_task(self.bench.ownership.detach('a'))
            while not self.workers[0].closed:
                await asyncio.sleep(.001)
            await self.mode('start')
            self.assertEqual(len(self.workers), 1)
        await asyncio.wait_for(task, 1)

    async def test_start_waiting_for_cable_rechecks_program_busy(self):
        async with self.bench.ownership.cable('a'):
            task = asyncio.create_task(self.mode('start'))
            await asyncio.sleep(.01)
            self.busy = 'program'
        await task
        self.assertFalse(any(w.opened for w in self.workers))
        self.assertFalse(self.keyboard.states)

    async def test_bad_input_releases_healthy_held_keys(self):
        await self.mode('start')
        await self.key('KeyA')
        await self.key('Unidentified')
        self.assertEqual(self.workers[0].transport.codes, bytes.fromhex('1c f0 1c'))
        self.assertTrue(self.workers[0].closed)

    async def test_unconfirmed_cleanup_retains_cable_and_detach_closer(self):
        await self.mode('start')
        worker = self.workers[0]
        def fail():
            raise RuntimeError('cleanup unconfirmed')
        worker.close = fail
        with self.assertRaises(Refused):
            await self.bench.ownership.detach('a')
        self.assertTrue(self.bench.ownership._cable['a'].locked())
        self.assertTrue(self.bench.ownership._sessions['a'])
        worker.close = lambda: None
        await asyncio.wait_for(self.bench.ownership.detach('a'), 1)
        self.assertNotIn('a', self.bench.ownership.attached)

    async def test_real_worker_startup_abort_retains_process_and_cable(self):
        self.keyboard.factory = Worker
        self.boards['a'].jtag_device = 'fake exact device'
        self.boards['a'].cable = 'USB-Blaster [fake]'
        process = Mock(pid=424242, stdin=io.StringIO(), stdout=io.StringIO('N2A ERROR handshake\n'))
        process.wait.side_effect = subprocess.TimeoutExpired('fake', 1)
        with patch.object(jtag.subprocess, 'Popen', return_value=process) as spawn, \
             patch.object(jtag.os, 'killpg') as kill:
            with self.assertRaisesRegex(Refused, 'cleanup'):
                await self.mode('start')
            state = self.keyboard.states['a']
            self.assertIs(state['worker'].transport.process, process)
            self.assertIn(process.pid, self.bench.presence.own_pids)
            self.assertTrue(self.bench.ownership._cable['a'].locked())
            self.assertEqual(len(self.bench.ownership._sessions['a']), 1)
            self.assertFalse(any(m['active'] for _, m in self.messages))
            for operation in (self.mode('start'), self.keyboard.invalidate('a', 'reprogram'),
                              self.bench.ownership.detach('a')):
                with self.assertRaisesRegex(Refused, 'cleanup'):
                    await operation
            with self.assertRaises(asyncio.TimeoutError):
                async with asyncio.timeout(.02):
                    async with self.bench.ownership.cable('a'):
                        self.fail('programmer bypassed retained cable')
            self.assertEqual(spawn.call_count, 1)
            kill.assert_called_once()
            self.assertIn('a', self.bench.ownership.attached)
            # Dispose only fake fixture resources; no successful cleanup is asserted.
            self.keyboard.states.pop('a')
            state['unregister']()
            await state['cable'].__aexit__(None, None, None)

    async def test_real_worker_prespawn_failure_releases_cable(self):
        self.keyboard.factory = Worker
        self.boards['a'].jtag_device = 'fake exact device'
        self.boards['a'].cable = 'USB-Blaster [fake]'
        with patch.object(jtag.subprocess, 'Popen', side_effect=FileNotFoundError('fake executable')) as spawn:
            await self.mode('start')
            spawn.assert_called_once()
        self.assertFalse(self.keyboard.states)
        self.assertFalse(self.bench.presence.own_pids)
        self.assertFalse(self.bench.ownership._sessions['a'])
        self.assertFalse(self.bench.ownership._cable['a'].locked())
        self.assertFalse(any(m['active'] for _, m in self.messages))

    async def test_session_tokens_isolate_stale_keys_stops_and_errors(self):
        async def send(session, **data):
            await self.keyboard.handle(self.bench, 'a', self.ws, dict(session=session, **data))
        await send('old', type='keyboard', action='start')
        await send('old', type='keyboard', action='stop')
        await send('new', type='keyboard', action='start')
        for data in (dict(type='key', code='KeyA', down=True),
                     dict(type='keyboard', action='stop'), dict(type='keyboard', action='start')):
            await send('old', **data)
            self.assertEqual(self.messages[-1][1]['session'], 'old')
            self.assertFalse(self.messages[-1][1]['active'])
            self.assertIn('a', self.keyboard.states)
            self.assertFalse(self.workers[-1].closed)
        async with self.keyboard.locks['a']:
            task = asyncio.create_task(send('old', type='keyboard', action='stop'))
            await asyncio.sleep(.01)
            task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(self.workers[-1].closed)
        await send('new', type='key', code='KeyA', down=True)
        self.assertEqual(self.workers[-1].transport.codes, b'\x1c')
        await self.keyboard.invalidate('a', 'reprogram')
        self.assertEqual(self.messages[-1][1]['session'], 'new')
        self.assertFalse(self.messages[-1][1]['active'])

    def test_browser_lifecycle(self):
        root = Path(__file__).resolve().parents[3]
        result = subprocess.run([os.environ.get('BENCH_NODE', 'node'),
                                 'tools/bench/tests/fixtures/keyboard_gui.cjs'], cwd=root,
                                text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('keyboard lifecycle: 8 scenarios PASS', result.stdout)



if __name__ == '__main__':
    unittest.main()
