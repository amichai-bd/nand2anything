"""Catalog actions and the sole production UART session owner for loading/readback."""
import asyncio
from contextlib import asynccontextmanager
import copy
import os
from pathlib import Path
import tempfile

from catalog import Catalog, digest
from diagnostics import FailureStore, Trace
from ownership import Refused
from presence import refusal
from registry import ROOT
from serial_transport import open_transport
import uart_mem as um


async def worker(function, *args):
    """A cancelled coroutine must not release a device while its IO thread is still using it."""
    task = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


async def program_image(board, data, output, own_pids):
    """Program captured bytes on exactly the registered cable; retain bounded output."""
    directory = ROOT / 'workdir/bench/programming'
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as temporary:
        path = Path(temporary) / 'image.sof'
        path.write_bytes(data)
        path.chmod(0o400)
        executable = os.environ.get('QUARTUS_PGM') or 'quartus_pgm'
        task = asyncio.create_task(asyncio.create_subprocess_exec(
            executable, '-c', board.cable, '-m', 'jtag', '-o', f'p;{path}',
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT))
        process = None
        try:
            process = await asyncio.shield(task)
            own_pids.add(process.pid)
            while block := await process.stdout.read(4096):
                await output(block.decode(errors='replace'))
            code = await process.wait()
            if code:
                raise Refused('programmer', f'quartus_pgm exited {code}')
        finally:
            if process is None:
                process = await task
            if process.returncode is None:
                process.kill()
                await process.wait()
            own_pids.discard(process.pid)


class Loader:
    def __init__(self, bench, catalog=None, transport=open_transport, programmer=program_image, diagnostics_dir=None):
        self.bench = bench
        self.catalog = catalog or Catalog(bench.registry)
        self.transport = transport
        self.programmer = programmer
        self.on_invalidate = []
        self.diagnostics = FailureStore(diagnostics_dir) if diagnostics_dir is not None else None
        self._locks = {b: asyncio.Lock() for b in bench.registry.boards}
        self._clients = {}
        self._failed = set()
        self._state = {b: dict(project=None, image=None, program=None, busy=None,
                              cpu='unknown', progress=None, error=None)
                       for b in bench.registry.boards}
        bench.ownership.hooks.append(self)

    def view(self, board):
        return copy.deepcopy(self._state[board])

    def project(self, board):
        return self._state[board]['project']

    async def acquire(self, board):
        pass  # handles are opened only by an explicitly requested operation

    async def release(self, board):
        await self.invalidate(board.id, 'detach')
        self._failed.discard(board.id)

    async def push(self, board):
        for ws, session in list(self.bench.sockets[board].items()):
            if not self.bench.ended(session):
                await self.bench.send(ws, self.bench.view(board))

    async def invalidate(self, board, reason):
        if reason != 'load':
            client = self._clients.pop(board, None)
            if client:
                await worker(client.transport.close)
            self._state[board].update(project=None, image=None, program=None, cpu='unknown')
        else:
            self._state[board]['program'] = None
        for callback in tuple(self.on_invalidate):
            await callback(board, reason)

    def _pair(self, board):
        project = self.project(board)
        pair = self.bench.registry.projects.get(project, {}).get('boards', {}).get(board, {})
        if not pair.get('endpoint'):
            raise Refused('state', 'program an admitted image with an adopted UART endpoint first')
        return pair['endpoint']

    @staticmethod
    def _identity(client, endpoint):
        identity = client.identify()
        observed = [(w.base, w.size, w.attributes) for w in identity.windows]
        expected = [(w['base'], w['size'], w['attributes']) for w in endpoint['windows']]
        if (identity.project_id != endpoint['project_id'] or observed != expected
                or identity.entry != endpoint['entry'] or identity.entry_any != endpoint['entry_any']
                or identity.live_gap_cycles != endpoint['live_gap_cycles'] or identity.max_length < 4):
            client.poisoned = True
            raise Refused('identity', 'endpoint identity/windows/entry differ from registered image contract')
        return identity

    async def _client(self, board):
        endpoint = self._pair(board)
        if board in self._failed:
            raise Refused('state', 'endpoint failed; explicit reprogram or detach is required')
        if board not in self._clients:
            opening = asyncio.create_task(asyncio.to_thread(
                self.transport, self.bench.registry.board(board).uart, endpoint['baud']))
            try:
                transport = await asyncio.shield(opening)
            except asyncio.CancelledError:
                transport = await opening
                await worker(transport.close)
                raise
            self._clients[board] = um.Client(transport, timeout=2.0)
        client = self._clients[board]
        await worker(self._identity, client, endpoint)
        return client

    @asynccontextmanager
    async def session(self, board):
        """Readback lease. Caller uses to_thread for sync IO; no nested UART acquisition.

        A consumer must finish its IO thread before leaving even on cancellation.
        The lease never holds, releases, writes, or changes the entry state.
        """
        async with self._locks[board], self.bench.ownership.uart(board):
            try:
                yield await self._client(board)
            except (um.EndpointError, OSError, Refused):
                self._failed.add(board)
                await self.invalidate(board, 'endpoint')
                await self.push(board)
                raise

    def _available(self, board, action, item):
        if board not in self.bench.ownership.attached:
            raise Refused('state', 'attach the board first')
        status = getattr(self.bench, 'snapshot', {}).get(board)
        if status and not status['ready']:
            raise Refused(*refusal(status))
        if self._state[board]['busy']:
            raise Refused('busy', 'a board action is already running')
        if action == 'load' and (self.project(board) != item.project or board in self._failed):
            raise Refused('state', 'program a matching admitted image before loading')

    async def listing(self, board):
        images, programs = await worker(lambda: (self.catalog.images(board), self.catalog.programs(board)))
        for action, items in [('program', images), ('load', programs)]:
            for item in items:
                try:
                    self._available(board, action, item)
                except Refused as exc:
                    item.reasons.append(dict(category=exc.category, reason=exc.reason))
        return dict(board=board, images=[i.view() for i in images], programs=[i.view() for i in programs])

    async def prepare(self, board, action, data):
        key = 'image' if action == 'program' else 'program'
        item = await worker(self.catalog.resolve, board, action, data.get(key))
        self._available(board, action, item)
        device = self.bench.registry.board(board)
        subject = (f'{action} {device.name} ({device.device}, IDCODE {device.idcode}) '
                   f'project {item.project}; {key} {item.id}; {item.label}')
        if action == 'program':
            subject += f'; image SHA-256 {digest(item.content["image"])}; cable {device.cable}'
            provenance = item.content.get('provenance')
            if provenance:
                subject += (f'; {provenance["kind"]} original source {provenance["source"]}'
                            f'; retained proof SHA-256 {provenance["proof_sha256"]}'
                            f'; tool {provenance["tool"]}')
                if provenance.get('limitations'):
                    subject += '; ' + '; '.join(provenance['limitations'])
        else:
            subject += f'; programmed image {self._state[board]["image"]}; entry 0x{item.content["entry"]:08x}'
        return subject, item

    async def _progress(self, board, action, phase, current=None, total=None, segment=None):
        self._state[board]['progress'] = dict(action=action, phase=phase, current=current,
                                            total=total, segment=segment)
        await self.push(board)

    async def execute(self, board, action, item):
        self._available(board, action, item)
        state = self._state[board]
        state.update(busy=action, error=None, progress=None)
        await self.push(board)
        try:
            async with self._locks[board]:
                if action == 'program':
                    # UART exclusion covers programming too, so old readback cannot cross generations.
                    await self.invalidate(board, 'reprogram')
                    async with self.bench.ownership.cable(board), self.bench.ownership.uart(board):
                        await self._progress(board, action, 'programming')
                        async def output(text):
                            for ws, session in list(self.bench.sockets[board].items()):
                                if not self.bench.ended(session):
                                    await self.bench.send(ws, dict(type='program-log', board=board, text=text))
                        async with asyncio.timeout(300):
                            await self.programmer(self.bench.registry.board(board), item.content['image'],
                                                  output, self.bench.presence.own_pids)
                        state.update(project=item.project, image=item.id, program=None, cpu='unknown')
                        self._failed.discard(board)
                else:
                    async with self.bench.ownership.uart(board):
                        await self.invalidate(board, 'load')
                        client = await self._client(board)
                        try:
                            await self._load(board, client, item)
                        except (Refused, um.EndpointError, OSError):
                            if client.diagnostics is not None:
                                self.diagnostics.save(client.diagnostics.record(board))
                            raise
                        finally:
                            client.diagnostics = None
                        state['program'] = item.id
                await self._progress(board, action, 'complete')
        except (Refused, um.EndpointError, OSError, ImportError) as exc:
            category = exc.category if isinstance(exc, Refused) else 'endpoint' if action == 'load' else 'programmer'
            state['error'] = dict(category=category, error=str(exc))
            if action == 'load':
                cpu = 'held' if state['cpu'] == 'held' else 'unknown'
                self._failed.add(board)
                await self.invalidate(board, 'endpoint')
                state['cpu'] = cpu
            raise Refused(category, str(exc)) from exc
        except asyncio.CancelledError:
            state.update(cpu='unknown', error=dict(category='state', error='action interrupted; inspect board'))
            self._failed.add(board)
            await self.invalidate(board, 'endpoint')
            raise
        finally:
            state['busy'] = None
            await self.push(board)

    async def _load(self, board, client, item):
        state = self._state[board]
        total = sum(len(s['data']) for s in item.content['segments'])
        await self._progress(board, 'load', 'hold', 0, total)
        state['cpu'] = 'unknown'
        await worker(client.hold)
        state['cpu'] = 'held'
        if self.diagnostics is not None:
            client.diagnostics = Trace()
        done = 0
        for segment in item.content['segments']:
            address, data, name = segment['address'], segment['data'], segment['name']
            await self._progress(board, 'load', 'write-verify', done, total, name)
            try:
                if client.diagnostics is not None:
                    client.diagnostics.context = dict(segment=name[:128], block_address=address, phase='tail-read')
                tail = len(data) % 4
                if tail:
                    old = await worker(client.read, address + len(data) - tail, 4)
                    data += old[tail:]
                # Bounded blocks keep measured progress useful without buffering a whole response.
                for offset in range(0, len(data), 4096):
                    block = data[offset:offset + 4096]
                    if client.diagnostics is not None:
                        client.diagnostics.context.update(block_address=address + offset, phase='write')
                    await worker(client.write, address + offset, block)
                    if client.diagnostics is not None:
                        client.diagnostics.context['phase'] = 'readback'
                    observed = await worker(client.read, address + offset, len(block))
                    if observed != block:
                        client.poisoned = True
                        raise Refused('verify', f'segment {name}: readback differs')
                    current = done + min(offset + len(block), len(segment['data']))
                    if offset % (256 * 1024) == 0:
                        await self._progress(board, 'load', 'write-verify', current, total, name)
            except (um.EndpointError, OSError) as exc:
                raise Refused('endpoint', f'segment {name}: {exc}') from exc
            done += len(segment['data'])
            await self._progress(board, 'load', 'verified', done, total, name)
        client.diagnostics = None  # no capture of released CPU/project output
        await self._progress(board, 'load', 'entry', done, total)
        await worker(client.entry, item.content['entry'])
        # A lost RELEASE acknowledgement cannot prove the CPU stayed held.
        state['cpu'] = 'unknown'
        await worker(client.release)
        state['cpu'] = 'running'
