from __future__ import annotations

from dataclasses import dataclass

LINE_BYTES = 16
SET_COUNT = 512


def read_word(memory: bytearray, address: int) -> int:
    base = address & ~3
    return sum(memory[base + lane] << (8 * lane) for lane in range(4))


def read_line(memory: bytearray, address: int) -> int:
    base = address & ~(LINE_BYTES - 1)
    return sum(memory[base + lane] << (8 * lane) for lane in range(LINE_BYTES))


def write_line(memory: bytearray, address: int, value: int) -> None:
    base = address & ~(LINE_BYTES - 1)
    for lane in range(LINE_BYTES):
        memory[base + lane] = (value >> (8 * lane)) & 0xFF


@dataclass
class Entry:
    valid: bool = False
    dirty: bool = False
    tag: int = 0
    data: int = 0


class CacheModel:
    """Obvious transaction-level oracle for one fixed two-way cache."""

    def __init__(self, memory: bytearray, *, writable: bool) -> None:
        self.memory = memory
        self.writable = writable
        self.entries = [[Entry(), Entry()] for _ in range(SET_COUNT)]
        self.victim = [0] * SET_COUNT
        self.hits = 0
        self.misses = 0
        self.line_transactions: list[tuple[bool, int, int]] = []

    @staticmethod
    def _fields(address: int) -> tuple[int, int, int]:
        return (address >> 4) & 0x1FF, address >> 13, (address >> 2) & 3

    def access(
        self,
        address: int,
        *,
        write: bool = False,
        write_data: int = 0,
        byte_enable: int = 0,
    ) -> int:
        assert 0 <= address < len(self.memory)
        assert self.writable or not write
        set_index, tag, word = self._fields(address)
        ways = self.entries[set_index]
        hit = next((way for way, entry in enumerate(ways) if entry.valid and entry.tag == tag), None)
        if hit is None:
            self.misses += 1
            hit = next((way for way, entry in enumerate(ways) if not entry.valid), self.victim[set_index])
            victim = ways[hit]
            if victim.valid and victim.dirty:
                victim_address = ((victim.tag << 9) | set_index) << 4
                self.line_transactions.append((True, victim_address, victim.data))
                write_line(self.memory, victim_address, victim.data)
            line_address = address & ~0xF
            self.line_transactions.append((False, line_address, 0))
            ways[hit] = Entry(True, False, tag, read_line(self.memory, line_address))
        else:
            self.hits += 1
        self.victim[set_index] = 1 - hit
        entry = ways[hit]
        shift = word * 32
        result = (entry.data >> shift) & 0xFFFF_FFFF
        if write:
            for lane in range(4):
                if byte_enable & (1 << lane):
                    byte_shift = shift + lane * 8
                    entry.data = (entry.data & ~(0xFF << byte_shift)) | (
                        ((write_data >> (lane * 8)) & 0xFF) << byte_shift
                    )
            entry.dirty = True
            return 0
        return result

    def maintain(self) -> None:
        for set_index, ways in enumerate(self.entries):
            for entry in ways:
                if entry.valid and entry.dirty:
                    address = ((entry.tag << 9) | set_index) << 4
                    self.line_transactions.append((True, address, entry.data))
                    write_line(self.memory, address, entry.data)
                entry.valid = False
                entry.dirty = False
        self.victim = [0] * SET_COUNT
