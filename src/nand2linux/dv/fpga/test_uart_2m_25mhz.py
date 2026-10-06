"""25 MHz (DE2-115) exact 2 Mbaud: PHY pins, 16550 cadence and mux pacing.

The board runs the console at 12.5 clocks per bit (EXACT_2M_QUARTERS = 50,
bits alternate 12/13 clocks, a character is exactly 125 clocks) with the 16550
prescale 2, so software keeps divisor 6 for 2 Mbaud and 25 for 500 kbaud. The
host model is independent of the RTL: it drives and samples 500 ns bits.
"""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer


CLK_NS = 40
BIT_NS = 500  # Independent host: 1/2,000,000 second per bit.
N_2M = 12     # Nominal clocks per 2 Mbaud bit: divisor 6 x prescale 2.


def _check_env(max_cycles, seed):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25_000_000, max_cycles, seed)


def _sequence(seed, count):
    values = bytearray()
    for _ in range(count):
        seed ^= (seed << 13) & 0xffffffff
        seed ^= seed >> 17
        seed ^= (seed << 5) & 0xffffffff
        seed &= 0xffffffff
        values.append(seed & 0xff)
    return values


@cocotb.test()
async def exact_2m_phy_25mhz(dut):
    """TX bit cadence, host RX at two phases, framing errors, 500 kbaud, duplex."""
    _check_env(200_000, 301)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.bit_clks.value = N_2M
    dut.rx.value = 1
    dut.tx_valid.value = 0
    dut.tx_byte.value = 0
    cycles = 0
    edges = []
    received = []
    previous_tx = 1

    async def observe():
        nonlocal cycles, previous_tx
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            cycles += 1
            assert cycles <= 200_000, 'finite PHY cycle ceiling'
            if dut.rst.value == 0:
                wire = int(dut.tx.value)
                if wire != previous_tx:
                    edges.append(cycles)
                previous_tx = wire
                if dut.rx_valid.value:
                    received.append(int(dut.rx_byte.value))

    async def send_host_frame(value, stop=1, bit_ns=BIT_NS):
        for bit in [0] + [(value >> i) & 1 for i in range(8)] + [stop]:
            dut.rx.value = bit
            await Timer(bit_ns, unit='ns')

    clock = cocotb.start_soon(Clock(dut.clk, CLK_NS, unit='ns').start(start_high=False))
    observer = cocotb.start_soon(observe())
    try:
        await ClockCycles(dut.clk, 4)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        await ClockCycles(dut.clk, 8)

        # Sixteen queued 0x55 frames: every one of the 159 bit intervals.
        # Exact 2 Mbaud at 25 MHz is 12.5 clocks: 12, 13, 12, 13, ... and a
        # whole 160-bit burst spans exactly 160 x 12.5 = 2000 clocks (80 us).
        for _ in range(16):
            await FallingEdge(dut.clk)
            dut.tx_valid.value = 1
            dut.tx_byte.value = 0x55
        await FallingEdge(dut.clk)
        dut.tx_valid.value = 0
        await ClockCycles(dut.clk, 2100)
        assert len(edges) == 160, f'TX bit boundaries: {len(edges)}'
        intervals = [b - a for a, b in zip(edges, edges[1:])]
        assert intervals == [12, 13] * 79 + [12], intervals[:20]
        assert edges[-1] - edges[0] + 13 == 2000
        assert (int(dut.tx_ready.value), int(dut.tx_drained.value)) == (1, 1)

        # Host frames at exact 500 ns bits, starting just after a rising edge
        # and mid-cycle: every byte lands with no framing error.
        expected = [(i * 73 + 19) & 0xFF for i in range(256)]
        for phase_ns in (1, 19):
            await FallingEdge(dut.clk)
            await Timer(phase_ns, unit='ns')
            for value in expected:
                await send_host_frame(value)
            await ClockCycles(dut.clk, 24)
            await ReadOnly()
            assert received == expected * (1 if phase_ns == 1 else 2), (
                phase_ns, len(received), received[:10])
            assert int(dut.rx_frame_errors.value) == 0

        # A low stop bit publishes nothing and counts a framing error.
        await FallingEdge(dut.clk)
        await Timer(1, unit='ns')
        await send_host_frame(0xA5, stop=0)
        dut.rx.value = 1
        await ClockCycles(dut.clk, 40)
        await ReadOnly()
        assert int(dut.rx_frame_errors.value) >= 1
        assert len(received) == 512, 'bad stop must not publish a byte'

        # Divisor 25 x prescale 2 = 50 clocks: the integer 500 kbaud path.
        # Two queued frames: every wire bit is exactly 50 clocks and the
        # second start follows the first stop with no gap (500-clock frames)
        await FallingEdge(dut.clk)
        dut.bit_clks.value = 50
        edges.clear()
        dut.tx_byte.value = 0x55
        dut.tx_valid.value = 1
        await FallingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.tx_valid.value = 0
        await ClockCycles(dut.clk, 1060)
        assert [b - a for a, b in zip(edges, edges[1:])] == [50] * 19
        await FallingEdge(dut.clk)
        await Timer(1, unit='ns')
        await send_host_frame(0x3C, bit_ns=2000)
        await ClockCycles(dut.clk, 40)
        assert received[-1] == 0x3C

        # Back to 2 Mbaud: a new burst restarts the 12/13 phase.
        await FallingEdge(dut.clk)
        dut.bit_clks.value = N_2M
        edges.clear()
        dut.tx_valid.value = 1
        await FallingEdge(dut.clk)
        dut.tx_valid.value = 0
        await ClockCycles(dut.clk, 160)
        assert [b - a for a, b in zip(edges, edges[1:])] == [12, 13, 12, 13, 12, 13, 12, 13, 12]

        # Full duplex: a seeded host stream while the PHY transmits back to back.
        expected_rx = _sequence(301, 512)
        tx_bytes = _sequence(301 ^ 0xa5c39e71, 512)
        received.clear()

        async def transmit():
            for value in tx_bytes:
                await FallingEdge(dut.clk)
                while not int(dut.tx_ready.value):
                    await FallingEdge(dut.clk)
                dut.tx_byte.value = value
                dut.tx_valid.value = 1
                await FallingEdge(dut.clk)
                dut.tx_valid.value = 0
                await ClockCycles(dut.clk, 123)

        producer = cocotb.start_soon(transmit())
        await FallingEdge(dut.clk)
        await Timer(7, unit='ns')
        for value in expected_rx:
            await send_host_frame(value)
        await producer
        await ClockCycles(dut.clk, 160)
        await ReadOnly()
        assert bytes(received) == bytes(expected_rx), len(received)
        assert int(dut.tx_drained.value) == 1
        dut._log.info('25 MHz exact 2 Mbaud PHY PASS tx_bits=160 rx_bytes=1024 duplex=512 cycles=%d',
                      cycles)
    finally:
        observer.cancel()
        clock.cancel()


@cocotb.test()
async def exact_2m_16550_25mhz(dut):
    """Divisor 6 at prescale 2: one character every 125 clocks (5 us); divisor 25 at 500 kbaud."""
    _check_env(20_000, 302)
    dut.clk.value = 0
    dut.rst.value = 1
    for name in ('wr_valid', 'wr_word', 'wr_lanes', 'rd_valid', 'rd_lanes', 'word_idx',
                 'rx_valid', 'rx_byte'):
        getattr(dut, name).value = 0
    cycle = 0
    emitted = []

    async def observe():
        nonlocal cycle
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            cycle += 1
            assert cycle < 20_000
            if dut.tx_valid.value:
                emitted.append((cycle, int(dut.tx_byte.value)))

    async def write(value, lane):
        await FallingEdge(dut.clk)
        dut.wr_valid.value = 1
        dut.wr_lanes.value = 1 << lane
        dut.wr_word.value = value << (8 * lane)
        await FallingEdge(dut.clk)
        dut.wr_valid.value = 0

    clock = cocotb.start_soon(Clock(dut.clk, CLK_NS, unit='ns').start(start_high=False))
    observer = cocotb.start_soon(observe())
    try:
        await ClockCycles(dut.clk, 4)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        await write(0x83, 3)  # DLAB + 8N1
        await write(6, 0)     # DLL: the unchanged software 2 Mbaud divisor
        await write(0, 1)     # DLM
        await write(0x03, 3)
        await ReadOnly()
        assert int(dut.divisor.value) == 6
        for value in range(8):
            await write(0x40 + value, 0)
        await ClockCycles(dut.clk, 1100)
        assert [value for _, value in emitted] == [0x40 + i for i in range(8)], emitted
        intervals = [b[0] - a[0] for a, b in zip(emitted, emitted[1:])]
        assert intervals == [125] * 7, intervals

        # Divisor 25 x prescale 2: 500 kbaud, 10 x 50 = 500 clocks per character
        emitted.clear()
        await write(0x83, 3)
        await write(25, 0)
        await write(0x03, 3)
        for value in (0x70, 0x71, 0x72):
            await write(value, 0)
        await ClockCycles(dut.clk, 1600)
        assert [value for _, value in emitted] == [0x70, 0x71, 0x72], emitted
        # The integer-mode scheduler loads char_clks and pops at zero, one
        # clock per character more than the wire (as at 12.5 MHz: 251)
        assert [b[0] - a[0] for a, b in zip(emitted, emitted[1:])] == [501, 501]
        dut._log.info('25 MHz 16550 exact 2 Mbaud PASS intervals=%s', intervals)
    finally:
        observer.cancel()
        clock.cancel()


@cocotb.test()
async def exact_2m_mux_25mhz(dut):
    """Console pacing at 125 clocks per character and a bounded RX drain."""
    _check_env(30_000, 303)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.bit_clks.value = N_2M
    dut.con_tx_valid.value = 0
    dut.con_tx_byte.value = 0
    dut.phy_rx_valid.value = 0
    dut.phy_rx_byte.value = 0
    cycle = 0
    sent = []
    received = []

    async def observe():
        nonlocal cycle
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            cycle += 1
            assert cycle < 30_000
            if dut.phy_tx_valid.value:
                sent.append((cycle, int(dut.phy_tx_byte.value)))
            if dut.con_rx_valid.value:
                received.append(int(dut.con_rx_byte.value))

    clock = cocotb.start_soon(Clock(dut.clk, CLK_NS, unit='ns').start(start_high=False))
    observer = cocotb.start_soon(observe())
    try:
        await ClockCycles(dut.clk, 4)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        for value in range(8):
            await FallingEdge(dut.clk)
            dut.con_tx_valid.value = 1
            dut.con_tx_byte.value = 0x30 + value
        await FallingEdge(dut.clk)
        dut.con_tx_valid.value = 0
        await ClockCycles(dut.clk, 1100)
        assert [value for _, value in sent] == [0x30 + i for i in range(8)], sent
        intervals = [b[0] - a[0] for a, b in zip(sent, sent[1:])]
        assert intervals == [125] * 7, intervals
        assert int(dut.char_clks.value) == 125
        assert int(dut.con_tx_dropped.value) == 0

        for value in range(64):
            await FallingEdge(dut.clk)
            dut.phy_rx_valid.value = 1
            dut.phy_rx_byte.value = 0x40 + value
            await FallingEdge(dut.clk)
            dut.phy_rx_valid.value = 0
            await ClockCycles(dut.clk, 124)
        await ClockCycles(dut.clk, 200)
        assert received == [0x40 + i for i in range(64)], (len(received), received[:10])
        assert int(dut.con_rx_dropped.value) == 0

        await FallingEdge(dut.clk)
        dut.bit_clks.value = 50
        sent.clear()
        for value in (0x70, 0x71):
            await FallingEdge(dut.clk)
            dut.con_tx_valid.value = 1
            dut.con_tx_byte.value = value
        await FallingEdge(dut.clk)
        dut.con_tx_valid.value = 0
        await ClockCycles(dut.clk, 1060)
        assert [value for _, value in sent] == [0x70, 0x71]
        assert sent[1][0] - sent[0][0] == 500
        dut._log.info('25 MHz mux exact 2 Mbaud PASS tx_intervals=%s rx_bytes=64', intervals)
    finally:
        observer.cancel()
        clock.cancel()


@cocotb.test()
async def integer_500k_16550_cadence(dut):
    """Divisor 25 at the board prescale: the 16550 hands the PHY one byte every
    10 x 25 x prescale + 1 clocks at 12.5 MHz (251) and at 25 MHz (501)."""
    clock_hz = int(os.environ['DV_CLOCK_HZ'])
    assert clock_hz in (12_500_000, 25_000_000)
    prescale = clock_hz // 12_500_000
    period_ns = 1_000_000_000 // clock_hz
    dut.clk.value = 0
    dut.rst.value = 1
    for name in ('wr_valid', 'wr_word', 'wr_lanes', 'rd_valid', 'rd_lanes', 'word_idx',
                 'rx_valid', 'rx_byte'):
        getattr(dut, name).value = 0
    cycle = 0
    emitted = []

    async def observe():
        nonlocal cycle
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            cycle += 1
            assert cycle < 4000
            if dut.tx_valid.value:
                emitted.append(cycle)

    async def write(value, lane):
        await FallingEdge(dut.clk)
        dut.wr_valid.value = 1
        dut.wr_lanes.value = 1 << lane
        dut.wr_word.value = value << (8 * lane)
        await FallingEdge(dut.clk)
        dut.wr_valid.value = 0

    clock = cocotb.start_soon(Clock(dut.clk, period_ns, unit='ns').start(start_high=False))
    observer = cocotb.start_soon(observe())
    try:
        await ClockCycles(dut.clk, 4)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        await write(0x83, 3)
        await write(25, 0)
        await write(0, 1)
        await write(0x03, 3)
        for value in (0x70, 0x71, 0x72):
            await write(value, 0)
        await ClockCycles(dut.clk, 3 * (250 * prescale + 1) + 20)
        intervals = [b - a for a, b in zip(emitted, emitted[1:])]
        assert intervals == [250 * prescale + 1] * 2, (prescale, intervals)
        dut._log.info('16550 integer 500 kbaud cadence PASS clock_hz=%d intervals=%s',
                      clock_hz, intervals)
    finally:
        observer.cancel()
        clock.cancel()
