"""Deterministic trace-driven I/D cache and memory-channel model.

The model replays a :mod:`cache_trace` stream through a parametrized
instruction cache and data cache that share one memory channel with one
transaction in flight. It counts read misses, write misses, writebacks and
prefetch/write-buffer activity, and estimates the clocks the CPU stalls for
memory. CPU time advances by the trace's stall-free time gaps plus the
modeled stalls, so prefetch timeliness and write-buffer drains interact with
the access pattern.

Policy summary (all blocking, one CPU access at a time):

* Write-allocate caches are write-back: a miss writes back a dirty victim and
  then refills, serially, as one demand transaction.
* No-allocate caches send store misses to a coalescing line write buffer that
  drains in idle channel time; a full buffer stalls the store, and a read
  miss to a buffered line first drains the buffer through that entry.
* Next-line prefetch fetches the following line(s) after a demand miss into
  a small FIFO prefetch buffer, optionally only within one aligned page. A
  later miss that finds its line there installs it without a memory read,
  waiting only for a prefetch still in flight.
* Uncached ranges bypass both caches at no cost.

Address-range attribution uses an explicit region list (name, address
range, optional PC ranges); the first matching region wins.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
import math
from typing import Iterable, Sequence

try:  # Imported as a package module or as a script sibling.
    from .cache_trace import OP_FETCH, OP_MARKER, OP_READ, OP_WRITE, Record
except ImportError:  # pragma: no cover - script use
    from cache_trace import OP_FETCH, OP_MARKER, OP_READ, OP_WRITE, Record  # type: ignore

REPLACEMENTS = ("lru", "plru")


def _log2(value: int, what: str) -> int:
    if value <= 0 or value & (value - 1):
        raise ValueError(f"{what} must be a positive power of two, got {value}")
    return value.bit_length() - 1


@dataclass(frozen=True)
class CacheConfig:
    """One cache's geometry and policies.

    ``size`` need not be a power of two (for example three 8 KiB ways), but
    the set count and line size must be.
    """

    size: int
    ways: int
    line: int
    replacement: str = "lru"
    write_allocate: bool = True
    write_buffer: int = 0          # entries; required when write_allocate is False
    prefetch_degree: int = 0       # next lines fetched after a demand miss
    prefetch_buffer: int = 0       # prefetch buffer entries (lines)
    prefetch_page: int = 0         # bytes; 0 allows crossing any boundary

    @property
    def sets(self) -> int:
        return self.size // (self.ways * self.line)

    def validate(self) -> None:
        _log2(self.line, "line size")
        if self.line < 4:
            raise ValueError("line size must be at least 4 bytes")
        if self.ways < 1 or self.size % (self.ways * self.line):
            raise ValueError(f"size {self.size} is not ways x line x sets")
        _log2(self.sets, "set count")
        if self.replacement not in REPLACEMENTS:
            raise ValueError(f"replacement must be one of {REPLACEMENTS}")
        if self.replacement == "plru" and self.ways > 1:
            _log2(self.ways, "PLRU ways")
        if not self.write_allocate and self.write_buffer < 1:
            raise ValueError("a no-allocate cache needs at least one write-buffer entry")
        if self.prefetch_degree and self.prefetch_buffer < 1:
            raise ValueError("prefetch needs at least one prefetch-buffer entry")
        if self.prefetch_page:
            _log2(self.prefetch_page, "prefetch page")

    @classmethod
    def from_dict(cls, data: dict) -> "CacheConfig":
        config = cls(**data)
        config.validate()
        return config


@dataclass(frozen=True)
class MemoryConfig:
    """Line-transaction costs in clocks on the shared memory channel.

    A transaction of ``n`` bytes costs ``base + per_16b * (n / 16 - 1)``, so
    the base values are the cost of one 16-byte line. ``*_overhead`` is the
    fixed cache sequencing a blocking miss adds around its transactions; it
    stalls the CPU but does not occupy the channel.
    """

    read_base: float
    write_base: float
    read_per_16b: float = 0.0
    write_per_16b: float = 0.0
    dmiss_overhead: float = 0.0
    imiss_overhead: float = 0.0
    prefetch_hit_overhead: float = 1.0

    def read_cost(self, line: int) -> float:
        return self.read_base + self.read_per_16b * (line / 16 - 1)

    def write_cost(self, line: int) -> float:
        return self.write_base + self.write_per_16b * (line / 16 - 1)

    @classmethod
    def from_dict(cls, data: dict) -> "MemoryConfig":
        return cls(**data)


@dataclass(frozen=True)
class Region:
    """A named address range, optionally restricted to accesses from PCs."""

    name: str
    start: int
    end: int                                   # exclusive
    pc_ranges: tuple[tuple[int, int], ...] = ()  # exclusive ends; empty = any PC

    def matches(self, address: int, pc: int) -> bool:
        if not self.start <= address < self.end:
            return False
        return not self.pc_ranges or any(lo <= pc < hi for lo, hi in self.pc_ranges)

    @classmethod
    def from_dict(cls, data: dict) -> "Region":
        return cls(data["name"], int(data["start"]), int(data["end"]),
                   tuple((int(lo), int(hi)) for lo, hi in data.get("pc_ranges", ())))


class SetAssociative:
    """Tag store with LRU or tree-PLRU replacement and dirty bits.

    Lines are identified by their line number (address >> log2(line)). An
    invalid way is always filled before a valid line is replaced.
    """

    def __init__(self, config: CacheConfig):
        config.validate()
        self.ways = config.ways
        self.set_mask = config.sets - 1
        self.plru = config.replacement == "plru" and config.ways > 1
        if self.plru:
            self.tags: list[list[int | None]] = [[None] * config.ways for _ in range(config.sets)]
            self.bits = [0] * config.sets
            self.levels = _log2(config.ways, "ways")
        else:
            self.order: list[list[int]] = [[] for _ in range(config.sets)]  # MRU last
        self.dirty: set[int] = set()

    # Tree PLRU: node k has children 2k+1 and 2k+2; a set bit points right,
    # toward the half to victimize next.
    def _touch(self, index: int, way: int) -> None:
        bits, node = self.bits[index], 0
        for level in range(self.levels - 1, -1, -1):
            right = (way >> level) & 1
            bits = (bits & ~(1 << node)) | ((0 if right else 1) << node)
            node = 2 * node + 1 + right
        self.bits[index] = bits

    def _victim(self, index: int) -> int:
        bits, node, way = self.bits[index], 0, 0
        for _ in range(self.levels):
            right = (bits >> node) & 1
            way = (way << 1) | right
            node = 2 * node + 1 + right
        return way

    def contains(self, line: int) -> bool:
        index = line & self.set_mask
        return line in (self.tags[index] if self.plru else self.order[index])

    def lookup(self, line: int) -> bool:
        """Return whether the line hits, updating replacement state on a hit."""
        index = line & self.set_mask
        if self.plru:
            ways = self.tags[index]
            if line in ways:
                self._touch(index, ways.index(line))
                return True
            return False
        order = self.order[index]
        if line in order:
            if order[-1] != line:
                order.remove(line)
                order.append(line)
            return True
        return False

    def install(self, line: int, dirty: bool) -> tuple[int | None, bool]:
        """Insert a missing line; return the evicted line and its dirtiness."""
        index = line & self.set_mask
        victim: int | None = None
        if self.plru:
            ways = self.tags[index]
            way = ways.index(None) if None in ways else self._victim(index)
            victim = ways[way]
            ways[way] = line
            self._touch(index, way)
        else:
            order = self.order[index]
            if len(order) >= self.ways:
                victim = order.pop(0)
            order.append(line)
        victim_dirty = False
        if victim is not None and victim in self.dirty:
            self.dirty.discard(victim)
            victim_dirty = True
        if dirty:
            self.dirty.add(line)
        return victim, victim_dirty


@dataclass
class WindowStats:
    """Counters for one marker-delimited window of the replay."""

    label: int = -1
    label_tag: int = -1
    base_time: float = 0.0       # sum of stall-free trace gaps
    reads: int = 0
    writes: int = 0
    read_misses: int = 0
    write_misses: int = 0
    writebacks: int = 0
    prefetch_issued: int = 0
    prefetch_useful: int = 0
    prefetch_wait: float = 0.0
    write_buffer_enqueued: int = 0
    write_buffer_coalesced: int = 0
    write_buffer_drained: int = 0
    write_buffer_stall: float = 0.0
    uncached: int = 0
    d_stall: float = 0.0
    fetches: int = 0
    fetch_misses: int = 0
    i_stall: float = 0.0
    channel_busy: float = 0.0
    regions: dict = field(default_factory=dict)

    @property
    def misses(self) -> int:
        return self.read_misses + self.write_misses

    @property
    def time(self) -> float:
        return self.base_time + self.d_stall + self.i_stall

    def region(self, name: str) -> dict:
        entry = self.regions.get(name)
        if entry is None:
            entry = self.regions[name] = {"read_misses": 0, "write_misses": 0,
                                          "writebacks": 0, "d_stall": 0.0}
        return entry

    def as_dict(self) -> dict:
        out = {k: v for k, v in self.__dict__.items() if k != "regions"}
        out.update(misses=self.misses, time=self.time,
                   regions={k: dict(v) for k, v in sorted(self.regions.items())})
        return out


class System:
    """An optional I-cache and a D-cache behind one memory channel."""

    def __init__(self, dcache: CacheConfig, memory: MemoryConfig,
                 icache: CacheConfig | None = None, regions: Sequence[Region] = (),
                 uncached: Sequence[tuple[int, int]] = ()):
        self.dconfig, self.iconfig, self.memory = dcache, icache, memory
        self.d = SetAssociative(dcache)
        self.i = SetAssociative(icache) if icache else None
        self.dshift = _log2(dcache.line, "line")
        self.ishift = _log2(icache.line, "line") if icache else 0
        self.regions = tuple(regions)
        self.uncached = tuple(uncached)
        self.read_cost = memory.read_cost(dcache.line)
        self.write_cost = memory.write_cost(dcache.line)
        self.iread_cost = memory.read_cost(icache.line) if icache else 0.0
        self.prefetch: OrderedDict[int, float] = OrderedDict()   # line -> ready time
        # line -> enqueue time, oldest first; an entry cannot drain earlier.
        self.write_buffer: OrderedDict[int, float] = OrderedDict()
        self.page_lines = (dcache.prefetch_page >> self.dshift) if dcache.prefetch_page else 0
        self.now = 0.0
        self.channel_free = 0.0
        self.windows: list[WindowStats] = [WindowStats()]

    # ------------------------------------------------------------------
    def classify(self, address: int, pc: int) -> str:
        for region in self.regions:
            if region.matches(address, pc):
                return region.name
        return "other"

    def _channel(self, start: float, cost: float, stats: WindowStats) -> float:
        """Occupy the channel from ``start`` for ``cost``; return the end."""
        end = start + cost
        self.channel_free = end
        stats.channel_busy += cost
        return end

    def _drain_idle(self, until: float, stats: WindowStats) -> None:
        """Drain buffered writes that can start before ``until``.

        Each write starts when the channel is free and not before its entry
        was enqueued, so draining is causal across gaps and windows.
        """
        while self.write_buffer:
            enqueued = next(iter(self.write_buffer.values()))
            start = max(self.channel_free, enqueued)
            if start >= until:
                break
            self.write_buffer.popitem(last=False)
            self._channel(start, self.write_cost, stats)
            stats.write_buffer_drained += 1

    def _drain_through(self, line: int | None, stats: WindowStats) -> None:
        """Drain the oldest entries now, through ``line`` (or just one)."""
        while self.write_buffer:
            oldest, enqueued = self.write_buffer.popitem(last=False)
            self._channel(max(self.now, self.channel_free, enqueued), self.write_cost, stats)
            stats.write_buffer_drained += 1
            if line is None or oldest == line:
                break

    def _issue_prefetch(self, line: int, stats: WindowStats) -> None:
        config = self.dconfig
        for step in range(1, config.prefetch_degree + 1):
            target = line + step
            if self.page_lines and target // self.page_lines != line // self.page_lines:
                break
            if (self.d.contains(target) or target in self.prefetch
                    or target in self.write_buffer):
                continue
            if len(self.prefetch) >= config.prefetch_buffer:
                self.prefetch.popitem(last=False)
            ready = self._channel(max(self.now, self.channel_free), self.read_cost, stats)
            self.prefetch[target] = ready
            stats.prefetch_issued += 1

    def _data(self, address: int, pc: int, write: bool, stats: WindowStats) -> None:
        line = address >> self.dshift
        if write:
            stats.writes += 1
        else:
            stats.reads += 1
        if self.d.lookup(line):
            if write:
                self.d.dirty.add(line)
            return
        config = self.dconfig
        entry = stats.region(self.classify(address, pc) if self.regions else "other")
        if write:
            stats.write_misses += 1
            entry["write_misses"] += 1
        else:
            stats.read_misses += 1
            entry["read_misses"] += 1
        start_now = self.now
        self._drain_idle(self.now, stats)
        if write and not config.write_allocate and line not in self.prefetch:
            if line in self.write_buffer:
                stats.write_buffer_coalesced += 1
            else:
                if len(self.write_buffer) >= config.write_buffer:
                    before = self.now
                    self._drain_through(None, stats)
                    self.now = max(self.now, self.channel_free)
                    stats.write_buffer_stall += self.now - before
                self.write_buffer[line] = self.now
                stats.write_buffer_enqueued += 1
        else:
            if line in self.write_buffer:
                self._drain_through(line, stats)
                self.now = max(self.now, self.channel_free)
            victim, victim_dirty = self.d.install(line, write)
            writeback_end = self.now
            if victim_dirty:
                stats.writebacks += 1
                name = self.classify(victim << self.dshift, 0) if self.regions else "other"
                stats.region(name)["writebacks"] += 1
                writeback_end = self._channel(max(self.now, self.channel_free),
                                              self.write_cost, stats)
            ready = self.prefetch.pop(line, None)
            if ready is not None:
                stats.prefetch_useful += 1
                stats.prefetch_wait += max(0.0, ready - self.now)
                self.now = max(writeback_end, ready) + self.memory.prefetch_hit_overhead
            else:
                self.now = self._channel(max(writeback_end, self.channel_free),
                                         self.read_cost, stats) + self.memory.dmiss_overhead
            if config.prefetch_degree:
                self._issue_prefetch(line, stats)
        stall = self.now - start_now
        stats.d_stall += stall
        entry["d_stall"] += stall

    def _fetch(self, address: int, stats: WindowStats) -> None:
        stats.fetches += 1
        line = address >> self.ishift
        if self.i.lookup(line):  # type: ignore[union-attr]
            return
        stats.fetch_misses += 1
        start_now = self.now
        self._drain_idle(self.now, stats)
        self.i.install(line, False)  # type: ignore[union-attr]
        self.now = self._channel(max(self.now, self.channel_free), self.iread_cost,
                                 stats) + self.memory.imiss_overhead
        stats.i_stall += self.now - start_now

    # ------------------------------------------------------------------
    def replay(self, records: Iterable[Record]) -> list[WindowStats]:
        """Replay records; return one stats window per marker plus the tail."""
        stats = self.windows[-1]
        previous: int | None = None
        uncached = self.uncached
        for time, address, pc, op, _size, tag in records:
            if previous is not None:
                gap = (time - previous) & 0xFFFFFFFF
                if gap > 0x7FFFFFFF:  # time went backwards: no gap
                    gap = 0
                self.now += gap
                stats.base_time += gap
            previous = time
            if op == OP_MARKER:
                stats.label, stats.label_tag = address, tag
                stats = WindowStats()
                self.windows.append(stats)
                continue
            if uncached and any(lo <= address < hi for lo, hi in uncached):
                stats.uncached += 1
                continue
            if op == OP_FETCH:
                if self.i is not None:
                    self._fetch(address, stats)
            elif op == OP_READ or op == OP_WRITE:
                self._data(address, pc, op == OP_WRITE, stats)
            else:
                raise ValueError(f"invalid op {op}")
        return self.windows


# ----------------------------------------------------------------------
# Intel M9K cost estimate.

M9K_SHAPES = ((8192, 1), (4096, 2), (2048, 4), (1024, 9), (512, 18), (256, 36))


def m9k_blocks(width: int, depth: int) -> int:
    """Fewest simple-dual-port M9K blocks holding ``depth`` x ``width`` bits."""
    if width <= 0 or depth <= 0:
        return 0
    return min(math.ceil(width / w) * math.ceil(depth / d) for d, w in M9K_SHAPES)


def cache_m9k(config: CacheConfig, address_bits: int = 26, writable: bool = True,
              packed_tags: bool = False) -> dict:
    """M9K estimate: one data RAM and one tag RAM per way (read in parallel).

    Tags carry valid (and dirty when writable). ``packed_tags`` places the tag
    beside the data in the same RAM row, as a read-only cache can. Replacement
    state is reported in bits; it lives in registers.
    """
    config.validate()
    tag = address_bits - _log2(config.sets, "sets") - _log2(config.line, "line")
    tag_bits = tag + 1 + (1 if writable else 0)
    line_bits = config.line * 8
    if packed_tags:
        data = config.ways * m9k_blocks(line_bits + tag_bits, config.sets)
        tags = 0
    else:
        data = config.ways * m9k_blocks(line_bits, config.sets)
        tags = config.ways * m9k_blocks(tag_bits, config.sets)
    if config.ways == 1:
        replacement_bits = 0
    elif config.replacement == "plru" or config.ways == 2:
        replacement_bits = config.sets * (config.ways - 1)
    else:
        replacement_bits = config.sets * math.ceil(math.log2(math.factorial(config.ways)))
    return {"data": data, "tags": tags, "total": data + tags, "tag_bits": tag_bits,
            "replacement_bits": replacement_bits}
