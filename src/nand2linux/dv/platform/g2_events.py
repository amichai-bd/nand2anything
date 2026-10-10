"""Independent public-pin BL4 completion and architectural witness checks."""
from dataclasses import dataclass, field

BASE = 0x80000000


@dataclass
class Pins:
    rows: dict = field(default_factory=dict)
    reads: list = field(default_factory=list)
    writes: list = field(default_factory=list)
    pending: dict | None = None
    index: int = 0

    def sample(self, cycle, command, bank, address, data, mask, *, selected=True,
               event_count=None):
        """One actual device edge; WRITE beat zero shares its command edge."""
        if self.pending is not None and len(self.pending['beats']) < 4:
            assert command == 7 or not selected, 'command interrupted BL4'
            self.pending['beats'].append((data, mask))
        if selected:
            if command == 3:  # ACTIVATE
                assert bank not in self.rows
                self.rows[bank] = address
            elif command in (4, 5):  # WRITE / READ
                assert bank in self.rows and address & 3 == 0
                assert self.pending is None, 'new burst before write precharge'
                offset = (bank << 24) | (self.rows[bank] << 12) | ((address & 1023) << 2)
                self.index += 1
                if command == 5:
                    self.reads.append((cycle, offset))
                else:
                    self.pending = dict(cycle=cycle, offset=offset, bank=bank,
                                        beats=[(data, mask)])
            elif command == 2:  # PRECHARGE
                if self.pending is not None:
                    assert len(self.pending['beats']) == 4, 'incomplete dirty burst'
                    assert address & 1024 or bank == self.pending['bank']
                    self.pending['precharge'] = cycle
                    self.writes.append(self.pending)
                    self.pending = None
                if address & 1024:
                    self.rows.clear()
                else:
                    self.rows.pop(bank, None)
        if event_count is not None:
            assert event_count == self.index, 'missed/duplicate public column event'


def one_retirement(records, pc):
    matches = [(cycle, r) for cycle, r in records if r['pc'] == pc]
    assert len(matches) == 1, (hex(pc), len(matches))
    assert not matches[0][1]['trap']
    return matches[0]


def read_window(reads, address, after, before, count=1):
    line = (address - BASE) & ~15
    found = [(cycle, offset) for cycle, offset in reads
             if after < cycle < before and offset == line]
    assert len(found) == count, (hex(address), after, before, found, count)
    return found


def check_write(write, memory):
    assert len(write['beats']) == 4 and write['precharge'] > write['cycle'] + 3
    for beat, (data, mask) in enumerate(write['beats']):
        assert mask == 0, 'canonical dirty cache line must write all16 bytes'
        address = BASE + write['offset'] + 4 * beat
        assert data == sum(memory[address + lane] << (8 * lane) for lane in range(4)), (address, data)


def apply_store(memory, address, size, value):
    for byte in range(size):
        memory[address + byte] = (value >> (8 * byte)) & 255


def load_value(memory, address, size, signed=False):
    value = sum(memory[address + byte] << (8 * byte) for byte in range(size))
    if signed and value & (1 << (8 * size - 1)):
        value -= 1 << (8 * size)
    return value & 0xffffffff
