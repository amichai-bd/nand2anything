"""One readback worker per board, shared by GUI and TUI subscribers.

The loader owns the UART, identity and poisoned-session policy. Cancellation
never releases that session while a synchronous read is still using it.
Subscribers have no frame queues: a slow socket is closed within one second.
"""
import asyncio
import time
from dataclasses import dataclass, field

from decoders import decode, validate
from ownership import Refused


@dataclass
class Screen:
    subscribers: dict = field(default_factory=dict)
    task: object = None
    generation: int = 0
    cache: object = None
    fps: float = 0
    last: float = 0
    unregister: object = None
    read_lock: object = field(default_factory=asyncio.Lock)
    publish_lock: object = field(default_factory=asyncio.Lock)


async def threaded(function, *args):
    task = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        # Serial commands have the transport's timeout. Do not close/reuse the
        # descriptor under a worker thread that cancellation cannot stop.
        await task
        raise


def acquire(client, format):
    dumps = {}
    for name, window in format['windows'].items():
        address, length = window['address'], window['length']
        # The physically qualified host READ policy, independent of WRITE size.
        dumps[name] = b''.join(client.read(address + offset, min(1024, length - offset))
                              for offset in range(0, length, 1024))
    return decode(format, dumps)


class Video:
    def __init__(self, bench, clock=time.monotonic):
        self.bench, self.clock = bench, clock
        self.boards = {bid: Screen() for bid in bench.registry.boards}
        bench.handlers.update({'screen-subscribe': self.subscribe, 'screen-refresh': self.refresh})
        loader = getattr(bench, 'loader', None)
        if loader is not None:
            loader.on_invalidate.append(self.invalidate)

    async def send(self, board_id, ws, message):
        session = self.bench.sockets[board_id].get(ws)
        if session is None or self.bench.ended(session):
            return
        try:
            await asyncio.wait_for(self.bench.send(ws, message), 1)
        except (TimeoutError, ConnectionError, RuntimeError):
            self.boards[board_id].subscribers.pop(ws, None)
            # Abort a slow transport rather than waiting for its close handshake.
            transport = getattr(getattr(ws, '_req', None), 'transport', None)
            if transport is not None:
                transport.abort()

    async def error(self, board_id, ws, category, detail):
        await self.send(board_id, ws, dict(type='error', action='screen', category=category, error=detail))

    async def invalidate(self, board_id, reason):
        state = self.boards[board_id]
        state.generation += 1
        state.cache = None
        state.last = state.fps = 0
        if reason == 'detach':
            state.subscribers.clear()
        # Never wait for read_lock, the loader session, or the worker here:
        # the loader may invoke this callback while it owns the UART.
        async with state.publish_lock:
            await asyncio.gather(*(self.send(board_id, ws, dict(type='screen-invalidated', reason=reason))
                                   for ws in list(self.bench.sockets[board_id])))

    async def publish(self, board_id, frame, recipients, generation):
        state = self.boards[board_id]
        async with state.publish_lock:
            if generation != state.generation:
                return
            await asyncio.gather(*(self.send(board_id, ws, frame.message(state.fps, images))
                                   for ws, images in recipients))

    def format(self, board_id):
        loader = getattr(self.bench, 'loader', None)
        project = loader.project(board_id) if loader is not None else None
        entry = self.bench.registry.projects.get(project, {})
        pair = entry.get('boards', {}).get(board_id, {})
        format = entry.get('screen', {})
        if not pair.get('endpoint') or not format.get('windows'):
            raise Refused('unavailable', 'screen not adopted or no admitted image programmed')
        validate(format)
        return format

    async def read(self, board_id):
        state = self.boards[board_id]
        async with state.read_lock:
            generation = state.generation
            format = self.format(board_id)
            async with self.bench.loader.session(board_id) as client:
                # Invalidation may have occurred while waiting for the session.
                if generation != state.generation:
                    return None
                frame = await threaded(acquire, client, format)
            if generation != state.generation:
                return None
            now = self.clock()
            state.fps = 1 / (now - state.last) if state.last and now > state.last else 0
            state.last, state.cache = now, frame
            return frame

    async def close_board(self, board_id):
        await self.invalidate(board_id, 'detach')
        state = self.boards[board_id]
        task, state.task = state.task, None
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if state.unregister:
            state.unregister()
            state.unregister = None

    async def subscribe(self, _bench, board_id, ws, data):
        if type(data.get('enabled')) is not bool or type(data.get('frames', False)) is not bool:
            await self.error(board_id, ws, 'unavailable', 'enabled and frames must be boolean')
            return
        if not data['enabled']:
            await self.disconnect(board_id, ws)
            return
        state = self.boards[board_id]
        try:
            if state.unregister is None:
                state.unregister = self.bench.ownership.add_session(board_id, lambda: self.close_board(board_id))
        except Refused as exc:
            await self.error(board_id, ws, 'unavailable', str(exc))
            return
        state.subscribers[ws] = data.get('frames', False)
        if state.cache:
            await self.publish(board_id, state.cache, [(ws, state.subscribers[ws])], state.generation)
        if state.task is None or state.task.done():
            state.task = asyncio.create_task(self.run(board_id))

    async def refresh(self, _bench, board_id, ws, data):
        if type(data.get('frames', False)) is not bool:
            await self.error(board_id, ws, 'unavailable', 'frames must be boolean')
            return
        state = self.boards[board_id]
        if state.read_lock.locked():
            await self.error(board_id, ws, 'busy', 'screen read already in progress')
            return
        try:
            frame = await self.read(board_id)
            if frame is not None:
                await self.publish(board_id, frame, [(ws, data.get('frames', False))], state.generation)
        except (Refused, ValueError, OSError, RuntimeError) as exc:
            await self.error(board_id, ws, 'unavailable' if isinstance(exc, Refused) else 'read-failed', str(exc))

    async def run(self, board_id):
        state = self.boards[board_id]
        while state.subscribers:
            try:
                frame = await self.read(board_id)
                if frame is not None:
                    await self.publish(board_id, frame, list(state.subscribers.items()), state.generation)
            except (Refused, ValueError, OSError, RuntimeError) as exc:
                state.cache = None
                await asyncio.gather(*(self.error(board_id, ws,
                    'unavailable' if isinstance(exc, Refused) else 'read-failed', str(exc))
                    for ws in list(state.subscribers)))
                if not isinstance(exc, Refused):
                    generation = state.generation
                    while state.subscribers and generation == state.generation:
                        await asyncio.sleep(0.1)
                else:
                    await asyncio.sleep(1)
            await asyncio.sleep(0.05)

    async def disconnect(self, board_id, ws):
        state = self.boards[board_id]
        state.subscribers.pop(ws, None)
        if not state.subscribers:
            task, state.task = state.task, None
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            if state.unregister:
                state.unregister()
                state.unregister = None

    async def close(self):
        for board_id in self.boards:
            await self.close_board(board_id)
