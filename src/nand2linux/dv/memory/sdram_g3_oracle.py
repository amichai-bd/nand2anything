"""Independent transaction memory and public SDRAM command scoreboard.

25MHz simulation profile only: CL2/BL8, 5000 power-up, refresh160/195.
No DUT state/counter or model storage is used to form expectations.
"""
from collections import deque
from dataclasses import dataclass

NOP, READ, WRITE, ACT, PRECHARGE, REFRESH, MODE = 7, 5, 4, 3, 2, 1, 0
POWERUP, INTERVAL, DEADLINE = 5000, 160, 195
MAX_CYCLES = 20_000


@dataclass(frozen=True)
class Operation:
    address: int
    write: bool = False
    data: int = 0
    mask: int = 0xffff

    def __post_init__(self):
        if not 0 <= self.address < 2**26 or self.address % 16:
            raise ValueError('aligned26-bit byte offset required')
        if not 0 <= self.data < 2**128 or not 0 <= self.mask < 2**16:
            raise ValueError('128-bit data/16-bit byte mask required')


def pattern(tag):
    # Eight distinct halfwords; byte positions and transaction tag both vary.
    return int.from_bytes(bytes((tag * 37 + i * 19 + (i // 2) * 7) & 255
                                for i in range(16)), 'little')


def geometry(address):
    return address // 2**24, (address % 2**24) // 2048, (address % 2048) // 2


def addresses():
    return [bank * 2**24 + offset for bank in range(4)
            for offset in (0, 0x7f0, 0x800, 0xfffff0)]


class Oracle:
    def __init__(self):
        self.memory = {}
        self.pin_queue = deque()
        self.read_queue = deque()
        self.accepted = self.accepted_reads = self.accepted_writes = 0
        self.responses = self.columns = self.write_columns = self.read_columns = 0
        self.active = None
        self.beat = None
        self.column_seen = False
        self.init_commands = []
        self.mode_cycle = None
        self.last_refresh = None
        self.periodic_refreshes = []

    def accept(self, operation):
        assert self.mode_cycle is not None, 'accepted before MODE initialization'
        self.accepted += 1
        self.pin_queue.append(operation)
        if operation.write:
            self.accepted_writes += 1
            for i in range(16):
                if operation.mask >> i & 1:
                    self.memory[operation.address + i] = (operation.data >> (8 * i)) & 255
        else:
            self.accepted_reads += 1
            wanted = bytes(self.memory[operation.address + i] for i in range(16))
            self.read_queue.append(int.from_bytes(wanted, 'little'))

    def response(self, data):
        assert self.read_queue, 'extra response or response for a write'
        wanted = self.read_queue.popleft()
        assert data == wanted, ('read data', hex(data), hex(wanted))
        self.responses += 1

    def _write_beat(self, data, low_mask, high_mask):
        assert self.active is not None and self.active.write
        i = self.beat
        want = (self.active.data >> (16 * i)) & 0xffff
        masks = (1 - ((self.active.mask >> (2 * i)) & 1),
                 1 - ((self.active.mask >> (2 * i + 1)) & 1))
        assert (low_mask, high_mask) == masks, ('DQM beat', i, (low_mask, high_mask), masks)
        # Even masked data is deterministic for this controller's captured line.
        assert data == want, ('write data beat', i, hex(data), hex(want))
        self.beat = None if i == 7 else i + 1

    def pins(self, cycle, command, address=0, bank=0, data=0, low_mask=0, high_mask=0):
        assert 0 < cycle <= MAX_CYCLES
        assert command in (NOP, READ, WRITE, ACT, PRECHARGE, REFRESH, MODE), command
        if self.mode_cycle is None:
            if command != NOP:
                sequence = [PRECHARGE] + [REFRESH] * 8 + [MODE]
                assert len(self.init_commands) < len(sequence)
                assert command == sequence[len(self.init_commands)], ('init order', self.init_commands, command)
                if not self.init_commands:
                    assert cycle == POWERUP, ('first PRECHARGE cycle', cycle, POWERUP)
                    assert address & 0x400, 'initial PRECHARGE must close all banks'
                if command == REFRESH:
                    self.last_refresh = cycle
                if command == MODE:
                    assert (address, bank) == (0x023, 0), ('MODE', address, bank)
                    self.mode_cycle = cycle
                self.init_commands.append(command)
            return
        assert self.last_refresh is not None
        assert cycle - self.last_refresh <= DEADLINE, ('public pin refresh deadline', cycle, self.last_refresh)
        if self.beat is not None:
            assert command == NOP, ('write burst interrupted', command, self.beat)
            self._write_beat(data, low_mask, high_mask)
        if command == REFRESH:
            assert self.active is None and self.beat is None, 'refresh during open burst'
            if self.periodic_refreshes:
                assert cycle - self.last_refresh >= INTERVAL, 'unexpected early periodic refresh'
            self.periodic_refreshes.append(cycle)
            self.last_refresh = cycle
        elif command == ACT:
            assert self.active is None and self.pin_queue, 'unowned or overlapping ACT'
            self.active = self.pin_queue.popleft()
            b, row, _ = geometry(self.active.address)
            assert (bank, address) == (b, row), ('ACT geometry', bank, address, b, row)
            self.column_seen = False
        elif command in (READ, WRITE):
            assert self.active is not None and not self.column_seen, 'unowned/duplicate column'
            b, _, column = geometry(self.active.address)
            assert (bank, address) == (b, column), ('column geometry', bank, address, b, column)
            assert command == (WRITE if self.active.write else READ), 'captured operation changed'
            self.column_seen = True
            self.columns += 1
            if command == WRITE:
                self.write_columns += 1
                self.beat = 0
                self._write_beat(data, low_mask, high_mask)
            else:
                self.read_columns += 1
        elif command == PRECHARGE:
            assert self.active is not None and self.column_seen and self.beat is None, 'early/unowned precharge'
            assert address & 0x400, 'operation PRECHARGE must close all banks'
            self.active = None
        elif command == MODE:
            raise AssertionError('unexpected second MODE')

    def finish(self):
        assert self.init_commands == [PRECHARGE] + [REFRESH] * 8 + [MODE]
        assert self.active is None and self.beat is None
        assert not self.pin_queue and not self.read_queue
        assert self.columns == self.accepted
        assert self.responses == self.read_columns == self.accepted_reads
        assert self.write_columns == self.accepted_writes
        assert len(self.periodic_refreshes) >= 3
