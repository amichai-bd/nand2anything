"""Admission and production transaction tests using independently encoded fake endpoint IO."""
import asyncio
import copy
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from catalog import Catalog
from loader import Loader, worker
from ownership import Refused
import registry
import serial_transport
from tools.bench.tests.test_uart_mem import FakeEndpoint


class Fixture:
    def setup(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.registry = registry.load(directory=self.tmp / 'config')
        self.catalog = Catalog(self.registry, self.tmp)
        self.image = b'synthetic SOF bytes'
        sha = hashlib.sha256(self.image).hexdigest()
        self.directory = self.tmp / 'images/n2d/de2-115' / sha
        self.directory.mkdir(parents=True)
        (self.directory / 'test.sof').write_bytes(self.image)
        flow = self.registry.projects['n2d']['boards']['de2-115']['synthesis']
        self.receipt = dict(schema_version=1, project='n2d', board='de2-115', device='EP4CE115F29C7',
                            image='test.sof', image_sha256=sha, commit='a' * 40,
                            gate=dict(verdict='pass', exit_status=0, checks=[]),
                            flow=flow['argv'], job='fake-test-job', built=1)
        self.write_receipt()
        self.program_dir = self.tmp / 'programs/n2d/demo'
        self.program_dir.mkdir(parents=True)
        self.data = bytes(range(256)) * 32
        (self.program_dir / 'program.bin').write_bytes(self.data)
        self.manifest = dict(schema_version=1, entry=0, segments=[dict(path='program.bin', address=0,
                             byte_length=len(self.data), sha256=hashlib.sha256(self.data).hexdigest())])
        self.write_manifest()

    def write_receipt(self):
        (self.directory / 'receipt.json').write_text(json.dumps(self.receipt))

    def write_manifest(self):
        (self.program_dir / 'manifest.json').write_text(json.dumps(self.manifest))


class Admission(Fixture, unittest.TestCase):
    def setUp(self):
        self.setup()

    def test_receipt_binding_and_rejection(self):
        original = self.catalog.images('de2-115')[0]
        self.assertFalse(original.reasons)
        for field, value in [('device', 'wrong'), ('board', 'de10-lite'), ('commit', 'main'),
                             ('image_sha256', '0' * 64), ('flow', ['unregistered.py']), ('job', '')]:
            before = copy.deepcopy(self.receipt)
            self.receipt[field] = value
            self.write_receipt()
            with self.subTest(field=field):
                self.assertTrue(self.catalog.images('de2-115')[0].reasons)
                with self.assertRaises(Refused):
                    self.catalog.resolve('de2-115', 'program', original.id)
            self.receipt = before
        for gate in [dict(verdict='fail', exit_status=0, checks=[]),
                     dict(verdict='pass', exit_status=False, checks=[]),
                     dict(verdict='pass', exit_status=0, checks=[{'undeclared': True}])]:
            self.receipt['gate'] = gate
            self.write_receipt()
            self.assertTrue(self.catalog.images('de2-115')[0].reasons)

    def test_snapshot_is_immutable_and_missing_receipt_visible(self):
        item = self.catalog.resolve('de2-115', 'program', self.catalog.images('de2-115')[0].id)
        (self.directory / 'test.sof').write_bytes(b'changed')
        self.assertEqual(item.content['image'], self.image)
        (self.directory / 'receipt.json').unlink()
        row = self.catalog.images('de2-115')[0]
        self.assertTrue(row.reasons)
        self.assertNotEqual(row.id, item.id)

    def test_program_entry_overlap_hash_and_map(self):
        original = self.catalog.programs('de2-115')[0]
        self.assertFalse(original.reasons)
        cases = []
        bad = copy.deepcopy(self.manifest); bad['entry'] = 4; cases.append(bad)
        bad = copy.deepcopy(self.manifest); bad['segments'] *= 2; cases.append(bad)
        bad = copy.deepcopy(self.manifest); bad['segments'][0]['address'] = 0x10020000; cases.append(bad)
        bad = copy.deepcopy(self.manifest); bad['segments'][0]['sha256'] = '0' * 64; cases.append(bad)
        bad = copy.deepcopy(self.manifest); bad['segments'][0]['path'] = '../escape'; cases.append(bad)
        for manifest in cases:
            self.manifest = manifest; self.write_manifest()
            self.assertTrue(self.catalog.programs('de2-115')[0].reasons)

    def test_config_map_matches_rtl_contract(self):
        root = HERE.parents[1]
        package = (root / 'src/nand2doom/rtl/other/n2d_pkg.sv').read_text()
        constants = {name: int(value.replace('_', ''), 16) for name, value in
                     re.findall(r"localparam logic \[31:0\] (N2D_MEM_\w+)\s*=\s*32'h([0-9a-fA-F_]+)", package)}
        values = re.search(r'N2D_MEM_WINDOWS = \{(.*?)\};', package, re.S).group(1)
        words = []
        for word in values.split(','):
            word = word.strip()
            words.append(constants[word] if word in constants else int(word.split("'h")[1].replace('_', ''), 16))
        windows = [dict(attributes=words[i], size=words[i+1], base=words[i+2]) for i in range(0,len(words),3)][::-1]
        for board in ['de2-115', 'de10-lite']:
            endpoint = self.registry.projects['n2d']['boards'][board]['endpoint']
            self.assertEqual(endpoint['project_id'], constants['N2D_MEM_PROJECT_ID'])
            self.assertEqual(endpoint['windows'], windows)
            debug = (root/'src/nand2doom/rtl/other/n2d_uart_debug.sv').read_text()
            entry = re.search(r"\.ENTRY_ADDR\(32'h([0-9a-fA-F_]+)\)",debug).group(1)
            self.assertEqual(endpoint['entry'], int(entry.replace('_',''),16))
            baud_name = 'N2D_UART_LOAD_BAUD' if board == 'de2-115' else 'N2D_UART_BAUD'
            baud = re.search(baud_name+r'\s*=\s*([0-9_]+)',package).group(1)
            self.assertEqual(endpoint['baud'],int(baud.replace('_','')))
        self.assertNotIn('endpoint', self.registry.projects['n2l']['boards']['de2-115'])

    def test_symlink_rejected(self):
        image = self.directory / 'test.sof'
        image.unlink(); image.symlink_to(self.program_dir / 'program.bin')
        self.assertTrue(self.catalog.images('de2-115')[0].reasons)


class Transactions(Fixture, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.setup()
        from ownership import Ownership
        self.events = []
        self.endpoint = FakeEndpoint(windows=((0, 0x4000000, 3), (0x10020000, 64000, 6),
                                              (0x10030000, 1024, 6)), max_length=4096)
        self.endpoint.close = lambda: self.events.append('close')
        self.presence = SimpleNamespace(own_pids=set())
        async def probe():
            return {'de2-115': {'ready': True}, 'de10-lite': {'ready': True}}
        self.presence.probe = probe
        self.ownership = Ownership(self.registry, self.presence)
        async def send(ws, data):
            self.events.append(data)
        self.bench = SimpleNamespace(registry=self.registry, ownership=self.ownership,
                                     presence=self.presence, sockets={'de2-115': {}, 'de10-lite': {}},
                                     ended=lambda s: False, send=send)
        async def programmer(board, data, output, own_pids):
            self.events.append(('program', board.id, board.cable, data))
        self.loader = Loader(self.bench, self.catalog, lambda port, baud: self.endpoint, programmer)
        self.bench.view = lambda b: dict(type='board', loader=self.loader.view(b))
        await self.ownership.attach('de2-115')
        item = self.catalog.images('de2-115')[0]
        await self.loader.execute('de2-115', 'program', item)
        self.program = self.catalog.programs('de2-115')[0]

    async def test_private_failure_diagnostics_and_drop(self):
        from diagnostics import FailureStore
        from registry import ROOT
        directory = Path(tempfile.mkdtemp(dir=ROOT / 'workdir'))
        self.addCleanup(shutil.rmtree, directory)
        self.loader.diagnostics = FailureStore(directory)
        client = await self.loader._client('de2-115')
        client.timeout = .01
        original = self.endpoint.write
        raw = b'PRIVATE-RX-MARKER'
        def broken(data):
            original(data)
            if data[2] == 0x11:
                self.endpoint.out = bytearray(raw)
        self.endpoint.write = broken
        with self.assertRaisesRegex(Refused, 'response timeout'):
            await self.loader.execute('de2-115', 'load', self.program)
        record = json.loads((directory / 'failure-0.json').read_text())
        self.assertEqual(record['context'], dict(segment='program.bin', block_address=0, phase='readback'))
        self.assertEqual(record['command']['command'], 0x11)
        self.assertEqual(record['command']['address'], 0)
        self.assertEqual(record['command']['length'], 1024)
        self.assertEqual(record['last_success']['command'], 0x10)
        self.assertEqual(bytes.fromhex(record['raw_rx_tail_hex']), raw)
        self.assertIsNone(client.diagnostics)
        self.assertNotIn('de2-115', self.loader._clients)
        self.assertEqual(self.loader.view('de2-115')['cpu'], 'held')
        self.assertNotIn(raw.decode(), json.dumps(self.loader.view('de2-115')) + repr(self.events))
        self.assertNotIn(raw.hex(), json.dumps(self.loader.view('de2-115')) + repr(self.events))
        self.assertNotIn(3, [c for c, _, _ in self.endpoint.log])
        with self.assertRaises(Refused):
            await self.loader.session('de2-115').__aenter__()
        self.assertEqual((directory / 'failure-0.json').stat().st_mode & 0o777, 0o600)
        for _ in range(12):
            self.loader.diagnostics.save(record)
        self.assertEqual(len(list(directory.iterdir())), 8)
        self.assertTrue(all(p.stat().st_size <= 16384 for p in directory.iterdir()))
        # Existing evidence and symlink destinations are never overwritten.
        target = directory / 'failure-0.json'
        before = target.read_bytes()
        self.loader.diagnostics.save(dict(other=True))
        self.assertEqual(target.read_bytes(), before)
        directory.chmod(0o755)
        with self.assertRaises(ValueError):
            FailureStore(directory)

    async def test_load_sizes_hold_verify_entry_release(self):
        await self.loader.execute('de2-115', 'load', self.program)
        commands = [c for c, _, _ in self.endpoint.log]
        self.assertEqual(commands.count(2), 1)
        self.assertEqual(commands.count(3), 1)
        self.assertEqual(commands[-2:], [4, 3])
        reads = [n for c, _, n in self.endpoint.log if c == 0x11]
        writes = [n for c, _, n in self.endpoint.log if c == 0x10]
        self.assertEqual(reads, [1024] * 8)
        self.assertEqual(writes, [4096] * 2)
        self.assertFalse(self.endpoint.hold)
        self.assertEqual(self.loader.view('de2-115')['cpu'], 'running')
        self.assertEqual(bytes(self.endpoint.memory[i] for i in range(len(self.data))), self.data)

    async def test_verify_failure_held_no_retry(self):
        self.endpoint.corrupt.add(5)
        with self.assertRaisesRegex(Refused, 'program.bin'):
            await self.loader.execute('de2-115', 'load', self.program)
        self.assertTrue(self.endpoint.hold)
        self.assertNotIn(3, [c for c, _, _ in self.endpoint.log])
        self.assertEqual(self.loader.view('de2-115')['cpu'], 'held')
        self.assertIsNone(self.loader.project('de2-115'))
        previous = len(self.endpoint.log)
        with self.assertRaises(Refused):
            async with self.loader.session('de2-115'):
                pass
        self.assertEqual(previous, len(self.endpoint.log))

    async def test_later_segment_failure_and_partial_word_preservation(self):
        self.program.content['segments'][0]['data'] = self.data[:-1]
        self.endpoint.memory[len(self.data)-1] = 0x55
        self.program.content['segments'].append(dict(name='later.bin', address=16384, data=b'abcd'))
        self.endpoint.corrupt.add(16385)
        with self.assertRaisesRegex(Refused, 'later.bin'):
            await self.loader.execute('de2-115', 'load', self.program)
        self.assertEqual(self.endpoint.memory[len(self.data)-1], 0x55)
        self.assertTrue(self.endpoint.hold)
        commands = [c for c, _, _ in self.endpoint.log]
        self.assertEqual(commands.count(2), 1)
        self.assertNotIn(4, commands)
        self.assertNotIn(3, commands)

    async def test_identity_mismatch_before_hold(self):
        self.endpoint.windows = ((0, 0x10000, 3),)
        with self.assertRaisesRegex(Refused, 'identity'):
            await self.loader.execute('de2-115', 'load', self.program)
        self.assertNotIn(2, [c for c, _, _ in self.endpoint.log])

    async def test_screen_lease_never_pauses_and_serializes(self):
        order = []
        async with self.loader.session('de2-115') as client:
            await worker(client.read, 0x10020000, 4)
            task = asyncio.create_task(self.loader.execute('de2-115', 'load', self.program))
            await asyncio.sleep(0)
            self.assertFalse(task.done())
            self.assertNotIn(2, [c for c, _, _ in self.endpoint.log])
        await task
        async def invalidated(board, reason):
            order.append(reason)
        self.loader.on_invalidate.append(invalidated)
        await self.ownership.detach('de2-115')
        self.assertEqual(order, ['detach'])
        self.assertIsNone(self.loader.project('de2-115'))
        self.assertIn('close', self.events)

    async def test_cancelled_open_closes_completed_handle(self):
        import threading
        started, finish = threading.Event(), threading.Event()
        def opening(port, baud):
            started.set()
            finish.wait(5)
            return self.endpoint
        self.loader.transport = opening
        async def read():
            async with self.loader.session('de2-115'):
                self.fail('cancelled acquisition must not yield')
        task = asyncio.create_task(read())
        while not started.is_set():
            await asyncio.sleep(0.001)
        task.cancel()
        finish.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertIn('close', self.events)
        async with asyncio.timeout(2):
            async with self.loader.session('de2-115') as client:
                self.assertIsNotNone(client.identity)

    async def test_failed_program_clears_old_identity(self):
        async def fail(*args):
            raise Refused('programmer', 'fake programmer exited 1')
        self.loader.programmer = fail
        with self.assertRaises(Refused):
            await self.loader.execute('de2-115', 'program', self.catalog.images('de2-115')[0])
        self.assertIsNone(self.loader.project('de2-115'))


class Transport(unittest.TestCase):
    def test_prompt_return_and_short_write(self):
        class Handle:
            in_waiting = 7
            def read(self, size): return b'x' * size
            def write(self, data): return len(data) - 1
        handle = Handle()
        transport = serial_transport.SerialTransport(handle)
        self.assertEqual(len(transport.read(4096, 1e20)), 7)
        handle.in_waiting = 0
        self.assertEqual(len(transport.read(4096, 1e20)), 1)
        with self.assertRaisesRegex(OSError, 'short'):
            transport.write(b'abcd')

class Cancellation(unittest.IsolatedAsyncioTestCase):
    async def test_worker_joins_thread_before_unlock(self):
        import threading
        started, finish = threading.Event(), threading.Event()
        def io():
            started.set()
            finish.wait(5)
        task = asyncio.create_task(worker(io))
        while not started.is_set():
            await asyncio.sleep(0.001)
        task.cancel()
        await asyncio.sleep(0)
        self.assertFalse(task.done(), 'cancel must not abandon device IO')
        finish.set()
        with self.assertRaises(asyncio.CancelledError):
            await task


if __name__ == '__main__':
    unittest.main()
