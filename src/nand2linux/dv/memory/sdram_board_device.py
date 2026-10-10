"""Independent board-pin BL4 device; no controller state or storage backdoor.

Mode remains CL2. Delay1 means first beat after device edge n+CL-1;
delay2 is the delayed-device counterexample, not board timing.
"""
NOP, READ, WRITE, ACT, PRE, REF, MRS = 7, 5, 4, 3, 2, 1, 0
POISON = 0xdeaddead


class Device:
    def __init__(self, delay, clock_hz=12_500_000):
        assert delay in (1, 2)
        self.delay = delay
        self.powerup_cycles = clock_hz // 5000  # datasheet 200 us
        # Independent -7 datasheet bounds (ns), rounded up to this clock.
        self.trc = (60 * clock_hz + 10**9 - 1) // 10**9
        self.trp = (15 * clock_hz + 10**9 - 1) // 10**9
        self.trcd = (15 * clock_hz + 10**9 - 1) // 10**9
        self.tras = (37 * clock_hz + 10**9 - 1) // 10**9
        self.twr = (14 * clock_hz + 10**9 - 1) // 10**9
        # 8192 rows in 64 ms at this clock (97 at 12.5 MHz, 195 at 25 MHz);
        # the controller's periodic request comes 35 cycles before it, and an
        # idle controller may refresh 32 cycles earlier still (opportunistic)
        self.refresh_deadline = clock_hz * 64 // (8192 * 1000)
        self.refresh_min = 512 if clock_hz == 100_000_000 else self.refresh_deadline - 35 - 32
        self.memory = {}
        self.row = None
        self.reads = {}
        self.write = None
        self.init = []
        self.refresh = []
        self.mode = None
        self.last_pre = self.last_ref = self.last_write = self.last_read = -100
        self.act = None
        self.read_commands = self.write_commands = self.write_beats = 0

    def pins(self, cycle, command, address, bank, data, mask):
        driven = self.reads.pop(cycle, POISON)
        assert command in (NOP, READ, WRITE, ACT, PRE, REF, MRS)
        if self.mode is None and command != NOP:
            sequence = [PRE] + [REF] * 8 + [MRS]
            assert command == sequence[len(self.init)], ('init', self.init, command)
            if not self.init:
                assert cycle >= self.powerup_cycles, ('powerup minimum cycles', cycle)
            self.init.append(command)
        if self.mode is not None:
            assert cycle - self.last_ref <= self.refresh_deadline, ('refresh deadline', cycle, self.last_ref)
        if self.write is not None:
            assert command == NOP, 'interrupted write burst'
        if command == ACT:
            assert self.mode is not None and self.row is None
            assert cycle - self.last_pre >= self.trp and cycle - self.last_ref >= self.trc
            self.row = (bank, address)
            self.act = cycle
        elif command in (READ, WRITE):
            assert self.row is not None and self.row[0] == bank
            assert cycle - self.act >= self.trcd and address % 4 == 0 and address < 1024
            keys = [(bank, self.row[1], address + i) for i in range(4)]
            if command == READ:
                assert not self.reads
                for i, key in enumerate(keys):
                    assert key in self.memory, ('unwritten read', key)
                    self.reads[cycle + self.delay + i] = self.memory[key]
                self.read_commands += 1
                self.last_read = cycle
            else:
                self.write = (keys, 0)
                self.write_commands += 1
        elif command == PRE:
            # JEDEC: a PRECHARGE at READ + BL or later never truncates the
            # burst (its last beat is valid CL - 1 cycles after it); earlier
            # would. The scheduled beats keep coming.
            assert address & 0x400 and self.write is None
            assert cycle - self.last_read >= 4, ('precharge truncates read burst', cycle, self.last_read)
            assert cycle - self.last_write >= self.twr
            if self.row is not None:
                assert cycle - self.act >= self.tras, ('tRAS', cycle, self.act)
            self.row = None
            self.last_pre = cycle
        elif command == REF:
            assert self.row is None and cycle - self.last_pre >= self.trp
            assert cycle - self.last_ref >= self.trc
            if self.mode is not None:
                assert cycle - self.last_ref >= self.refresh_min, 'early periodic refresh'
                self.refresh.append(cycle)
            self.last_ref = cycle
        elif command == MRS:
            assert address == 0x22 and bank == 0 and self.row is None
            self.mode = cycle
        if self.write is not None:
            keys, i = self.write
            value = self.memory.get(keys[i], 0)
            for lane in range(4):
                if not (mask >> lane & 1):
                    value = (value & ~(255 << (lane * 8))) | (data & (255 << (lane * 8)))
            self.memory[keys[i]] = value
            self.write_beats += 1
            self.last_write = cycle
            self.write = None if i == 3 else (keys, i + 1)
        return driven


def captured(pattern, delay, capture):
    """Host-only discriminating schedule check, not RTL behavior proof."""
    beats = [(pattern >> (32 * i)) & 0xffffffff for i in range(4)]
    return sum((beats[n - delay] if 0 <= n - delay < 4 else POISON) << (32 * i)
               for i, n in enumerate(range(capture, capture + 4)))
