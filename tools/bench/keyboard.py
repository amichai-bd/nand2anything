"""Exclusive per-board browser/TUI keyboard, using the common persistent JTAG library."""
import asyncio
import os
from pathlib import Path
import shutil
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'jtag'))
import n2a_jtag_keyboard as jtag
from ownership import Refused


ANY_SESSION = object()


class Worker:
    """Synchronous bounded IO; only Keyboard's serialized task calls this adapter."""
    def __init__(self, board, own_pids):
        self.transport = None
        self.session = None
        self.board, self.own_pids = board, own_pids

    def open(self):
        if not self.board.jtag_device:
            raise Refused('input', 'configure this board’s exact local jtag_device before keyboard use')
        executable = shutil.which('quartus_stp')
        binary = os.environ.get('QUARTUS_BIN') or (str(Path(executable).parent) if executable else '')
        jtag.open_transport(dict(jtag_cable=self.board.cable,
                                 jtag_device=self.board.jtag_device, quartus_bin=binary),
                            on_spawn=self._spawned)
        self.session = jtag.Session(self.transport)

    def _spawned(self, transport):
        self.transport = transport
        self.own_pids.add(transport.process.pid)

    def send(self, codes):
        jtag.send_all(self.session, codes, deadline=time.monotonic() + jtag.BATCH_SECONDS)

    def close(self):
        if self.transport is not None:
            result = self.transport.close()
            if result != 'closed':
                raise jtag.TransferError(f'JTAG cleanup: {result}; cable remains unavailable')
            self.own_pids.discard(self.transport.process.pid)
            self.transport = None


class Keyboard:
    def __init__(self, bench, factory=Worker):
        self.bench, self.factory = bench, factory
        self.states = {}
        self.locks = {bid: asyncio.Lock() for bid in bench.registry.boards}
        bench.handlers.update(key=self.handle, keyboard=self.handle)
        loader = getattr(bench, 'loader', None)
        if loader is not None:
            loader.on_invalidate.append(self.invalidate)

    def _programming(self, board):
        loader = getattr(self.bench, 'loader', None)
        return loader is not None and loader.view(board).get('busy') == 'program'

    async def _reply(self, ws, active, error=None, session=None):
        message = dict(type='keyboard', active=active)
        if session is not None:
            message['session'] = session
        if error is not None:
            message['error'] = str(error)
        await self.bench.send(ws, message)

    async def _stop(self, board, reason=None):
        """Caller holds the keyboard lock. Retain the cable if worker cleanup is unconfirmed."""
        state = self.states.get(board)
        if state is None:
            return
        error = reason
        try:
            if not state['failed']:
                await self._release(state)
        except Exception as exc:
            error = str(exc)
            state['failed'] = True
        try:
            await asyncio.to_thread(state['worker'].close)
        except Exception as exc:
            state['failed'] = True
            await self._reply(state['ws'], False, str(exc), state['session'])
            raise Refused('keyboard', str(exc)) from exc
        await state['cable'].__aexit__(None, None, None)
        state['unregister']()
        del self.states[board]
        await self._reply(state['ws'], False, error, state['session'])

    async def _release(self, state):
        for code in reversed(tuple(state['held'])):
            await asyncio.to_thread(state['worker'].send, jtag.browser_scancodes(code, False))
            del state['held'][code]

    async def _start(self, board, ws, session):
        if self._programming(board):
            raise Refused('busy', 'programming is in progress')
        if board in self.states:
            state = self.states[board]
            if state['ws'] is not ws or state['session'] != session or state['failed']:
                raise Refused('busy', 'keyboard is owned by another tab or requires cleanup')
            await self._reply(ws, True, session=session)
            return
        # Register before waiting for the cable: detach must see and join this startup.
        unregister = self.bench.ownership.add_session(board, lambda: self.stop(board))
        cable = self.bench.ownership.cable(board)
        entered = False
        worker = self.factory(self.bench.registry.board(board), self.bench.presence.own_pids)
        try:
            await cable.__aenter__()
            entered = True
            if self._programming(board):
                raise Refused('busy', 'programming is in progress')
            self.states[board] = dict(ws=ws, worker=worker, cable=cable, unregister=unregister,
                                      held={}, failed=False, session=session)
            await asyncio.to_thread(worker.open)
            # Programming can begin while the bounded startup runs.
            if self._programming(board):
                raise Refused('busy', 'programming is in progress')
        except Exception:
            if board in self.states:
                self.states[board]['failed'] = True
                await self._stop(board)
            else:
                if entered:
                    await cable.__aexit__(None, None, None)
                unregister()
            raise
        await self._reply(ws, True, session=session)

    async def _handle(self, board, ws, data):
        async with self.locks[board]:
            session = data.get('session')
            if 'session' in data and (not isinstance(session, str) or not 1 <= len(session) <= 64
                                      or not session.isascii() or not session.isprintable()):
                await self._reply(ws, False, 'session must be a printable ASCII string of 1–64 characters')
                return
            try:
                if data.get('type') == 'keyboard' and data.get('action') == 'start':
                    await self._start(board, ws, session)
                    return
                state = self.states.get(board)
                if state is None:
                    if data.get('type') == 'keyboard' and data.get('action') == 'stop':
                        await self._reply(ws, False, session=session)
                        return
                    raise Refused('state', 'start keyboard mode first')
                if state['ws'] is not ws:
                    raise Refused('busy', 'keyboard is controlled by another tab')
                if state['session'] != session:
                    raise Refused('state', 'stale keyboard session; start a fresh session')
                if state['failed']:
                    raise Refused('keyboard', 'keyboard cleanup required; no replay')
                if data.get('type') == 'keyboard':
                    action = data.get('action')
                    if action == 'stop':
                        await self._stop(board)
                    elif action == 'release':
                        await self._release(state)
                        await self._reply(ws, True, session=session)
                    else:
                        raise ValueError('unknown keyboard action')
                    return
                code, down, repeat = data.get('code'), data.get('down'), data.get('repeat', False)
                codes = jtag.browser_scancodes(code, down)
                if type(repeat) is not bool or (repeat and not down):
                    raise ValueError('repeat must be boolean and only accompanies key down')
                if down:
                    if repeat and code not in state['held']:
                        raise ValueError('repeat requires a held key')
                    if code in state['held'] and not repeat:
                        return
                elif code not in state['held']:
                    return
                await asyncio.to_thread(state['worker'].send, codes)
                if down:
                    state['held'][code] = None
                else:
                    del state['held'][code]
            except Exception as exc:
                state = self.states.get(board)
                if state is not None and state['ws'] is ws and state['session'] == session:
                    # No release/retry through a potentially poisoned transport.
                    if not isinstance(exc, (ValueError, Refused)):
                        state['failed'] = True
                    await self._stop(board, str(exc))
                else:
                    await self._reply(ws, False, str(exc), session)

    async def _joined(self, coroutine, board, ws=None, session=ANY_SESSION):
        # Shield the WHOLE operation, even from repeated cancellation requests.
        # The IO thread must finish before cleanup can release the cable.
        task = asyncio.create_task(coroutine)
        cancelled = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
        if cancelled:
            cleanup = asyncio.create_task(self._stop_locked(board, ws, session=session))
            while not cleanup.done():
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    pass
            cleanup.result()
            task.result()
            raise asyncio.CancelledError
        return task.result()

    async def handle(self, _bench, board, ws, data):
        await self._joined(self._handle(board, ws, data), board, ws, data.get('session'))

    async def _stop_locked(self, board, ws=None, reason=None, session=ANY_SESSION):
        async with self.locks[board]:
            state = self.states.get(board)
            if (state is not None and (ws is None or state['ws'] is ws)
                    and (session is ANY_SESSION or state['session'] == session)):
                await self._stop(board, reason)

    async def stop(self, board):
        await self._joined(self._stop_locked(board), board)

    async def invalidate(self, board, reason):
        if reason in ('reprogram', 'detach'):
            await self._joined(self._stop_locked(board, reason=reason), board)

    async def disconnect(self, board, ws):
        await self._joined(self._stop_locked(board, ws), board, ws)

    async def close(self):
        results = await asyncio.gather(*(self.stop(board) for board in self.locks), return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result
