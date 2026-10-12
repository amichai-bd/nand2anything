"""Contract test for the common independent-clock simple-dual-port RAM.

The oracle is the common memory HAS collision-undefined contract, not either
backend. A Python dictionary tracks the stored words by the simulation time
of each write edge. A read edge at time t_r expects the word stored by every
write edge before t_r, EXCEPT when a write to the same address has an edge
inside the overlap window (t_r - T_w, t_r + T_w) with T_w = one write clock
period: that read is masked, i.e. not compared at all. The contract promises
nothing about a colliding read (a real dual-clock primitive may return mixed
bits), so the test asserts neither old-or-new membership nor stability of
that value; the simulator's deterministic resolution is an artifact, never
evidence. After each collision the next non-colliding read of that address
must return the written word.

The window is deliberately conservative and may mask reads a device would
return correctly. To keep the gate meaningful the test counts masked and
checked reads and fails if checked reads fall below 75% of all reads or 32
absolute. This proves the portable RTL's behavior for unambiguous reads
only; no CDC, metastability or clock-ordering claim is made or implied.

One testcase per clock relationship (write clock fixed at 25 MHz):
aligned (same period and phase), half (read at 12.5 MHz), fast (read at a
34 ns period; gcd(34, 40) = 2 ns, so the read edge walks through twenty
distinct phases against the write edge), and offset (same period, read
edges 13 ns after write edges). DV_MAX_CYCLES bounds the number of read
edges issued.

Reads are sampled as raw simulator values and evaluated only after the
write history around them is complete (every write edge inside t_r + T_w
has landed), so the symmetric window is honored and a colliding value is
never converted or compared.
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time


EXPECTED_CLOCK_HZ = 25_000_000
RELATIONSHIPS = {
    # name: (read period ns, read clock start delay ns)
    "aligned": (40, 0),
    "half": (80, 0),
    "fast": (34, 0),
    "offset": (40, 13),
}
MIN_CHECKED_FRACTION = 0.75
MIN_CHECKED_ABSOLUTE = 32


def now_ns() -> int:
    return int(round(get_sim_time("ns")))


class Harness:
    def __init__(self, dut, write_period_ns: int, read_period_ns: int) -> None:
        self.dut = dut
        self.t_w = write_period_ns
        self.t_r = read_period_ns
        self.read_start = 0
        self.data_width = len(dut.write_data_i)
        self.address_width = len(dut.write_address_i)
        assert len(dut.read_address_i) == self.address_width
        assert len(dut.read_data_o) == self.data_width
        self.depth = 1 << self.address_width
        self.mask = (1 << self.data_width) - 1
        # address -> list of (write edge time ns, value), in time order
        self.history: dict[int, list[tuple[int, int]]] = {}
        # (read edge ns, address, raw value, label) awaiting evaluation
        self.pending: list[tuple[int, int, object, str]] = []
        self.results: list[tuple[bool, int | None, int | None]] = []
        self.reads = 0
        self.checked = 0
        self.masked = 0

    def pattern(self, index: int) -> int:
        value = 0
        for lane in range(0, self.data_width, 8):
            value |= ((0xC3 + 0x2B * (lane // 8) + 0x61 * index) & 0xFF) << lane
        return value & self.mask

    def near_read_edge(self, t: int) -> bool:
        """True when some read rising edge lies inside the window around t."""
        k = round((t - self.read_start) / self.t_r)
        return any(abs(self.read_start + (k + d) * self.t_r - t) < self.t_w
                   for d in (-1, 0, 1))

    async def _land_write(self, address: int, value: int, enable: bool) -> int:
        dut = self.dut
        dut.write_enable_i.value = int(enable)
        dut.write_address_i.value = address
        dut.write_data_i.value = value
        await RisingEdge(dut.write_clk_i)
        edge = now_ns()
        if enable:
            self.history.setdefault(address, []).append((edge, value))
        await FallingEdge(dut.write_clk_i)
        dut.write_enable_i.value = 0
        return edge

    async def write(self, address: int, value: int, *, enable: bool = True) -> int:
        """Present a write at a falling write edge; it lands at the next rising edge."""
        await FallingEdge(self.dut.write_clk_i)
        return await self._land_write(address, value, enable)

    async def collide_write(self, address: int, value: int) -> int:
        """Land a write at a write edge that lies inside the window of a read
        edge, so a concurrent reader of `address` sees a genuine overlap.
        The read-edge prediction is validated by every read() call."""
        for _ in range(8):
            await FallingEdge(self.dut.write_clk_i)
            if self.near_read_edge(now_ns() + self.t_w // 2):
                return await self._land_write(address, value, True)
        raise AssertionError("no write edge near a read edge within 8 write periods")

    def expected(self, address: int, t_r: int) -> tuple[bool, int]:
        """(masked, expected word) for a read edge at t_r of an initialized address.

        Only valid once every write that could fall inside (t_r - T_w,
        t_r + T_w) has been recorded; evaluate() enforces that.
        """
        writes = self.history[address]
        if any(abs(t_r - t_w) < self.t_w for t_w, _ in writes):
            return True, 0
        landed = [value for t_w, value in writes if t_w < t_r]
        assert landed, f"address {address} has no write before {t_r} ns"
        return False, landed[-1]

    async def read(self, address: int, label: str) -> int:
        """Sample one read edge; returns the pending-read index.

        The raw value object is kept, not converted: a colliding read may be
        anything and is never interpreted. evaluate() decides later.
        """
        dut = self.dut
        await FallingEdge(dut.read_clk_i)
        dut.read_address_i.value = address
        await RisingEdge(dut.read_clk_i)
        t_r = now_ns()
        assert (t_r - self.read_start) % self.t_r == 0, (
            f"read edge at {t_r} ns is off the predicted grid "
            f"(start {self.read_start} ns, period {self.t_r} ns)")
        await ReadOnly()
        self.pending.append((t_r, address, dut.read_data_o.value, label))
        self.reads += 1
        return len(self.pending) - 1

    def evaluate(self) -> list[tuple[bool, int | None, int | None]]:
        """Check every pending read whose window is fully in the past.

        Returns (masked, observed, expected) per pending read in issue
        order; masked reads carry None for both values.
        """
        now = now_ns()
        results = []
        for index, (t_r, address, raw, label) in enumerate(self.pending):
            if index < len(self.results):
                results.append(self.results[index])
                continue
            assert t_r + self.t_w <= now, (
                f"read at {t_r} ns evaluated before its window closed at {now} ns")
            masked, expected = self.expected(address, t_r)
            if masked:
                self.masked += 1
                cocotb.log.info("read %d %s address=%d at %d ns: MASKED (overlaps a write)",
                                index + 1, label, address, t_r)
                result = (True, None, None)
            else:
                observed = int(raw)
                self.checked += 1
                assert observed == expected, (
                    f"read={index + 1} {label} address={address} t={t_r} ns "
                    f"expected=0x{expected:x} observed=0x{observed:x}"
                )
                result = (False, observed, expected)
            self.results.append(result)
            results.append(result)
        return results

    async def settle(self) -> None:
        """Two write periods: every issued write is outside any later window
        and every sampled read can be evaluated."""
        await Timer(2 * self.t_w, unit="ns")
        self.evaluate()


async def run_relationship(dut, name: str) -> None:
    seed = int(os.environ["DV_SEED"])
    clock_hz = int(os.environ["DV_CLOCK_HZ"])
    max_reads = int(os.environ["DV_MAX_CYCLES"])
    assert seed >= 0, f"seed must be non-negative: {seed}"
    assert clock_hz == EXPECTED_CLOCK_HZ, (
        f"clock contract mismatch: expected={EXPECTED_CLOCK_HZ} observed={clock_hz}"
    )
    assert max_reads >= 48, f"read budget too small: {max_reads}"
    write_period_ns = 1_000_000_000 // clock_hz
    read_period_ns, read_offset_ns = RELATIONSHIPS[name]
    h = Harness(dut, write_period_ns, read_period_ns)
    cocotb.log.info(
        "sdp_ram_dc[%s] seed=%d write=%d ns read=%d ns (+%d ns) geometry=%dx%d window=+-%d ns",
        name, seed, write_period_ns, read_period_ns, read_offset_ns, h.depth,
        h.data_width, write_period_ns,
    )

    dut.write_enable_i.value = 0
    dut.write_address_i.value = 0
    dut.write_data_i.value = 0
    dut.read_address_i.value = 0
    dut.write_clk_i.value = 0
    dut.read_clk_i.value = 0
    cocotb.start_soon(Clock(dut.write_clk_i, write_period_ns, unit="ns").start())
    if read_offset_ns:
        await Timer(read_offset_ns, unit="ns")
    h.read_start = now_ns()
    cocotb.start_soon(Clock(dut.read_clk_i, read_period_ns, unit="ns").start())

    a_min, a_max, a_one, a_mid = 0, h.depth - 1, 1 % h.depth, (h.depth // 2) % h.depth
    addresses = (a_min, a_max, a_one, a_mid)

    # (a) Initialize four words, settle a full window, then read each twice
    #     on every relationship: the new word is visible and stays visible.
    for index, address in enumerate(addresses):
        await h.write(address, h.pattern(index))
    await h.settle()
    for address in addresses + addresses:
        await h.read(address, "initialized word")

    # (b) A read while a DIFFERENT address is written on any phase is
    #     unaffected; the write itself lands.
    read_task = cocotb.start_soon(h.read(a_min, "read beside distinct write"))
    await h.write(a_max, h.pattern(4))
    await read_task
    await h.settle()
    await h.read(a_max, "distinct write landed")

    # (c) A burst of writes to consecutive other addresses while one address
    #     is read on every read edge: that word is stable throughout.
    async def read_fixed(count: int) -> None:
        for _ in range(count):
            await h.read(a_one, "fixed read during burst")
    fixed = cocotb.start_soon(read_fixed(8))
    burst_addresses = [(a_mid + 2 + index) % h.depth for index in range(8)]
    burst_addresses = [a for a in burst_addresses if a not in addresses]
    for index, address in enumerate(burst_addresses):
        await h.write(address, h.pattern(8 + index))
    await fixed
    await h.settle()

    # (d) Deliberate same-address overlap: a reader consumes every read edge
    #     of a_mid while a write to a_mid is landed at a write edge inside
    #     the window of a read edge. The overlapping read(s) are masked,
    #     never converted or compared; reads after the window must show the
    #     new word.
    new_value = h.pattern(20) ^ h.mask
    first_pending = len(h.pending)
    stop = False

    async def read_until_stopped() -> None:
        while not stop:
            await h.read(a_mid, "read around same-address write")
    reader = cocotb.start_soon(read_until_stopped())
    collision_edge = await h.collide_write(a_mid, new_value)
    await Timer(2 * h.t_w, unit="ns")
    stop = True
    await reader
    await h.settle()
    around = h.results[first_pending:]
    assert any(masked for masked, _, _ in around), (
        f"no read edge was masked around the write at {collision_edge} ns: {around}")
    post = [await h.read(a_mid, "post-collision read"),
            await h.read(a_mid, "post-collision stability")]
    # Other addresses were untouched by the collision.
    await h.read(a_min, "unaffected neighbour after collision")
    await h.read(a_max, "unaffected neighbour after collision")
    await h.settle()
    for index in post:
        masked, observed, _ = h.results[index]
        assert not masked and observed == new_value, (
            f"post-collision read {index + 1}: masked={masked} observed={observed}")

    # (e) Extreme addresses are a_min/a_max above. (f) No hold: alternating
    #     read addresses with differing words change the output every edge.
    for address in (a_one, a_max, a_one, a_min, a_max, a_mid):
        await h.read(address, "every-edge read")
    await h.settle()
    every_edge = h.results[-6:]
    assert all(not masked for masked, _, _ in every_edge)
    for (_, previous, _), (_, current, _) in zip(every_edge, every_edge[1:]):
        assert current != previous, "output did not change between alternating reads"

    # (g) write_enable low: address and data are ignored.
    await h.write(a_min, h.pattern(31), enable=False)
    await h.settle()
    await h.read(a_min, "disabled write ignored")

    # Final readback of every written word, including the burst addresses.
    for address in addresses + tuple(burst_addresses):
        await h.read(address, "final readback")
    await h.settle()
    assert len(h.results) == len(h.pending) == h.reads

    assert h.reads <= max_reads, f"read budget exceeded: {h.reads}>{max_reads}"
    fraction = h.checked / h.reads
    cocotb.log.info("sdp_ram_dc[%s] reads=%d checked=%d masked=%d checked_fraction=%.2f",
                    name, h.reads, h.checked, h.masked, fraction)
    assert h.checked >= MIN_CHECKED_ABSOLUTE, (
        f"too few unambiguous reads: {h.checked} < {MIN_CHECKED_ABSOLUTE}")
    assert fraction >= MIN_CHECKED_FRACTION, (
        f"too many masked reads: checked fraction {fraction:.2f} < {MIN_CHECKED_FRACTION}")


@cocotb.test(timeout_time=60, timeout_unit="us")
async def sdp_ram_dc_aligned(dut) -> None:
    await run_relationship(dut, "aligned")


@cocotb.test(timeout_time=60, timeout_unit="us")
async def sdp_ram_dc_half(dut) -> None:
    await run_relationship(dut, "half")


@cocotb.test(timeout_time=60, timeout_unit="us")
async def sdp_ram_dc_fast(dut) -> None:
    await run_relationship(dut, "fast")


@cocotb.test(timeout_time=60, timeout_unit="us")
async def sdp_ram_dc_offset(dut) -> None:
    await run_relationship(dut, "offset")
