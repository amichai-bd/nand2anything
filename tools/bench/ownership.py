"""Per-board ownership: explicit attach and detach, one user per cable and per UART.

Attach succeeds only when every resource of the board is present, free and
showing the registered IDCODE; otherwise nothing changes. Each physical step
then runs inside `cable()` or `uart()`, which serialize per board and re-check
presence and the IDCODE first. The two boards never share a lock. The daemon
never kills a process it did not start.
"""
import asyncio
import time
from contextlib import asynccontextmanager

from presence import refusal


class Refused(Exception):
    """A refused action: `category` is an action-log result suffix, `reason` is shown to the owner."""

    def __init__(self, category, reason):
        super().__init__(reason)
        self.category = category
        self.reason = reason


class Ownership:
    def __init__(self, registry, presence, clock=time.time):
        self.registry = registry
        self.presence = presence
        self.clock = clock
        self.attached = {}                       # board id -> attach time
        self.detaching = set()                  # refuse new sessions after detach begins
        self.hooks = []                          # device holders added by later sub-issues
        self._sessions = {bid: [] for bid in registry.boards}
        self._attach = {bid: asyncio.Lock() for bid in registry.boards}
        self._cable = {bid: asyncio.Lock() for bid in registry.boards}
        self._uart = {bid: asyncio.Lock() for bid in registry.boards}

    def subject(self, board_id):
        """The confirmation text for attaching: the board and every device it takes."""
        board = self.registry.board(board_id)
        devices = [f'cable {board.cable or "unregistered"}', f'UART {board.uart or "unregistered"}']
        if board.has_camera:
            devices.append(f'camera {board.camera or "unregistered"}')
        return f'Attach {board.name} ({board.device}, IDCODE {board.idcode}): ' + ', '.join(devices)

    async def _ready(self, board_id):
        status = (await self.presence.probe())[board_id]
        blocked = refusal(status)
        if blocked:
            raise Refused(*blocked)
        return status

    async def attach(self, board_id):
        board = self.registry.board(board_id)
        async with self._attach[board_id]:
            if board_id in self.attached:
                raise Refused('state', f'{board.name} is already attached')
            status = await self._ready(board_id)
            taken = []
            try:
                for hook in self.hooks:
                    await hook.acquire(board)
                    taken.append(hook)
            except BaseException:
                for hook in reversed(taken):   # no side effects survive a failed attach
                    await hook.release(board)
                raise
            self.attached[board_id] = self.clock()
            return status

    async def detach(self, board_id):
        board = self.registry.board(board_id)
        async with self._attach[board_id]:
            if board_id not in self.attached:
                raise Refused('state', f'{board.name} is not attached')
            self.detaching.add(board_id)
            try:
                for close in reversed(tuple(self._sessions[board_id])):
                    await close()
                    if close in self._sessions[board_id]:
                        self._sessions[board_id].remove(close)
                # Wait for any physical step still inside its lock before releasing devices.
                async with self._cable[board_id], self._uart[board_id]:
                    for hook in reversed(self.hooks):
                        await hook.release(board)
                    del self.attached[board_id]
            finally:
                self.detaching.discard(board_id)

    def add_session(self, board_id, close):
        """Register an async `close()` that detach calls; returns a function that unregisters it."""
        if board_id not in self.attached or board_id in self.detaching:
            raise Refused('state', 'attach the board first; detach may be in progress')
        self._sessions[board_id].append(close)

        def remove():
            if close in self._sessions[board_id]:
                self._sessions[board_id].remove(close)
        return remove

    @asynccontextmanager
    async def _exclusive(self, board_id, lock):
        self.registry.board(board_id)
        if board_id not in self.attached:
            raise Refused('state', 'attach the board first')
        async with lock[board_id]:
            if board_id not in self.attached:   # detached while waiting
                raise Refused('state', 'board was detached')
            yield await self._ready(board_id)   # re-check presence and IDCODE before every physical step

    def cable(self, board_id):
        """Exclusive use of the board's USB-Blaster: programming, or one keyboard session."""
        return self._exclusive(board_id, self._cable)

    def uart(self, board_id):
        """Exclusive use of the board's UART memory endpoint: loading, or screen readback."""
        return self._exclusive(board_id, self._uart)
