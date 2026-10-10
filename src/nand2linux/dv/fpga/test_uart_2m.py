"""Public-pin 12.5 MHz / exact 2 Mbaud timing and receive checks."""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer


CLK_NS = 80
BIT_NS = 500  # Independent host: 1/2,000,000 second per bit.


@cocotb.test()
async def exact_2m_phy(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 50_000, 201)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.bit_clks.value = 6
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
            assert cycles <= 50_000, 'finite PHY cycle ceiling'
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
        assert (int(dut.tx_ready.value), int(dut.tx_drained.value)) == (1, 1)

        # 0x55 changes the pin at every bit boundary, including stop/start.
        # Sixteen queued frames expose all 159 consecutive bit intervals.
        for _ in range(16):
            await FallingEdge(dut.clk)
            dut.tx_valid.value = 1
            dut.tx_byte.value = 0x55
        await FallingEdge(dut.clk)
        dut.tx_valid.value = 0
        assert int(dut.tx_drained.value) == 0
        await ClockCycles(dut.clk, 1050)
        assert len(edges) == 160, f'TX bit boundaries: {len(edges)}'
        intervals = [b - a for a, b in zip(edges, edges[1:])]
        assert intervals == [6, 6, 6, 7] * 39 + [6, 6, 6], intervals[:20]
        assert not int(dut.tx_busy.value)
        assert (int(dut.tx_ready.value), int(dut.tx_drained.value)) == (1, 1)

        # The shifter can be active while all sixteen FIFO slots are full.
        # DMA must see ready fall and wait for a complete frame to free one.
        for _ in range(17):
            await FallingEdge(dut.clk)
            dut.tx_valid.value = 1
            dut.tx_byte.value = 0x55
        await FallingEdge(dut.clk)
        dut.tx_valid.value = 0
        assert (int(dut.tx_ready.value), int(dut.tx_drained.value)) == (0, 0)
        await ClockCycles(dut.clk, 70)
        assert int(dut.tx_ready.value) == 1
        await ClockCycles(dut.clk, 1050)
        assert int(dut.tx_drained.value) == 1

        # A 5 us frame shifts phase by half an FPGA clock. These starts
        # cover transitions just before/after rising edges and mid-cycle.
        expected = [(i * 73 + 19) & 0xFF for i in range(256)]
        for phase_ns in (1, 39):
            await FallingEdge(dut.clk)
            await Timer(phase_ns, unit='ns')
            for value in expected:
                await send_host_frame(value)
            await ClockCycles(dut.clk, 12)
            await ReadOnly()
            assert received == expected * (1 if phase_ns == 1 else 2), (
                phase_ns, len(received), received[:10])
            assert int(dut.rx_frame_errors.value) == 0

        await FallingEdge(dut.clk)
        await Timer(1, unit='ns')
        await send_host_frame(0xA5, stop=0)
        dut.rx.value = 1
        await ClockCycles(dut.clk, 20)
        await ReadOnly()
        assert int(dut.rx_frame_errors.value) >= 1
        assert len(received) == 512, 'bad stop must not publish a byte'
        prior_errors = int(dut.rx_frame_errors.value)
        await FallingEdge(dut.clk)
        dut.rx.value = 0
        await FallingEdge(dut.clk)
        dut.rx.value = 1
        await ClockCycles(dut.clk, 12)
        await ReadOnly()
        assert int(dut.rx_frame_errors.value) == prior_errors + 1, 'short start must be rejected'
        assert len(received) == 512

        # Rate changes only after both directions have drained. Divisor 25
        # remains the qualified integer 500 kbaud path; divisor 6 starts a
        # new fractional phase when selected again.
        await FallingEdge(dut.clk)
        dut.bit_clks.value = 25
        edges.clear()
        dut.tx_byte.value = 0x55
        dut.tx_valid.value = 1
        await FallingEdge(dut.clk)
        dut.tx_valid.value = 0
        await ClockCycles(dut.clk, 270)
        assert len(edges) == 10
        assert [b - a for a, b in zip(edges, edges[1:])] == [25] * 9
        await FallingEdge(dut.clk)
        await Timer(1, unit='ns')
        await send_host_frame(0x3C, bit_ns=2000)
        await ClockCycles(dut.clk, 20)
        assert received[-1] == 0x3C

        await FallingEdge(dut.clk)
        dut.bit_clks.value = 6
        edges.clear()
        dut.tx_valid.value = 1
        await FallingEdge(dut.clk)
        dut.tx_valid.value = 0
        await ClockCycles(dut.clk, 90)
        assert len(edges) == 10
        assert [b - a for a, b in zip(edges, edges[1:])] == [6, 6, 6, 7, 6, 6, 6, 7, 6]
        # Loader negative stimulus uses the unchanged integer PHY at four
        # clocks per bit. Qualify every byte value at four start phases through
        # public rx/rx_valid/rx_byte, independently of firmware FIFO service.
        # Two synchronizer clocks delay all samples equally; two-clock half
        # start and four-clock subsequent samples remain within each bit.
        await FallingEdge(dut.clk)
        dut.rst.value = 1
        dut.bit_clks.value = 4
        dut.rx.value = 1
        await ClockCycles(dut.clk, 4)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        await ClockCycles(dut.clk, 8)
        received.clear()
        stress_expected = []
        for phase, offset in zip((0, 1, 39, 79), range(0, 256, 64)):
            await FallingEdge(dut.clk)
            if phase:
                await Timer(phase, unit='ns')
            burst = [(i * 73 + 19) & 255 for i in range(offset, offset+64)]
            for value in burst:
                await send_host_frame(value, bit_ns=4*CLK_NS)
            stress_expected.extend(burst)
            await ClockCycles(dut.clk, 12)
            await ReadOnly()
            assert received == stress_expected, ('four-clock public RX bytes', phase, received, stress_expected)
            assert int(dut.rx_frame_errors.value) == 0
        assert len(set(received)) == len(received) == 256
        dut._log.info('exact 2 Mbaud PHY and integer4 RX PASS tx_bits=160 rx_bytes=512 stress_rx_bytes=256 stress_phases=4 cycles=%d', cycles)
    finally:
        observer.cancel()
        clock.cancel()


@cocotb.test()
async def long_uart_pin_stream(dut):
    """A continuously paced 5000-byte producer must leave every frame on the pin."""
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 350_000, 249)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.bit_clks.value = 6
    dut.rx.value = 1
    dut.tx_valid.value = 0
    dut.tx_byte.value = 0x55
    edges = []
    cycle = 0
    previous = 1

    async def observe():
        nonlocal cycle, previous
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            cycle += 1
            assert cycle < 350_000, (cycle, len(edges))
            wire = int(dut.tx.value)
            if wire != previous:
                edges.append(cycle)
            previous = wire

    clock = cocotb.start_soon(Clock(dut.clk, CLK_NS, unit='ns').start(start_high=False))
    observer = cocotb.start_soon(observe())
    try:
        await ClockCycles(dut.clk, 4)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        for i in range(5000):
            await FallingEdge(dut.clk)
            assert int(dut.tx_ready.value), (i, cycle)
            dut.tx_valid.value = 1
            await FallingEdge(dut.clk)
            dut.tx_valid.value = 0
            await ClockCycles(dut.clk, 61 + (i & 1))
        await ClockCycles(dut.clk, 128)
        assert len(edges) == 50_000, (len(edges), cycle)
        assert not int(dut.tx_busy.value)
        assert int(dut.tx_drained.value)
        assert set(b - a for a, b in zip(edges, edges[1:])) <= {6, 7}, edges[:20]
        dut._log.info('sustained exact 2 Mbaud PHY PASS frames=5000 cycles=%d', cycle)
    finally:
        observer.cancel()
        clock.cancel()


@cocotb.test()
async def simultaneous_seeded_pin_stream(dut):
    """Cross the board's failing byte 660 while the PHY transmits continuously."""
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 70_000, 67890)

    def sequence(seed, count):
        values = bytearray()
        for _ in range(count):
            seed ^= (seed << 13) & 0xffffffff
            seed ^= seed >> 17
            seed ^= (seed << 5) & 0xffffffff
            seed &= 0xffffffff
            values.append(seed & 0xff)
        return values

    expected_rx = sequence(67890, 1024)
    tx_bytes = sequence(67890 ^ 0xa5c39e71, 1024)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.bit_clks.value = 6
    dut.rx.value = 1
    dut.tx_valid.value = 0
    dut.tx_byte.value = 0
    cycles = 0
    received = 0
    rx_during_tx = 0

    async def observe():
        nonlocal cycles, received, rx_during_tx
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            cycles += 1
            assert cycles <= 70_000, (cycles, received)
            if dut.rx_valid.value:
                assert received < len(expected_rx), received
                actual = int(dut.rx_byte.value)
                assert actual == expected_rx[received], (
                    f'RX byte {received}: 0x{actual:02x} != 0x{expected_rx[received]:02x}')
                received += 1
                rx_during_tx += int(dut.tx_busy.value)

    async def transmit():
        for value in tx_bytes:
            await FallingEdge(dut.clk)
            while not int(dut.tx_ready.value):
                await FallingEdge(dut.clk)
            dut.tx_byte.value = value
            dut.tx_valid.value = 1
            await FallingEdge(dut.clk)
            dut.tx_valid.value = 0
            await ClockCycles(dut.clk, 61)

    async def send_host():
        await FallingEdge(dut.clk)
        await Timer(1, unit='ns')
        for value in expected_rx:
            for bit in [0] + [(value >> index) & 1 for index in range(8)] + [1]:
                dut.rx.value = bit
                await Timer(BIT_NS, unit='ns')

    clock = cocotb.start_soon(Clock(dut.clk, CLK_NS, unit='ns').start(start_high=False))
    observer = cocotb.start_soon(observe())
    try:
        await ClockCycles(dut.clk, 4)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        producer = cocotb.start_soon(transmit())
        await send_host()
        await producer
        await ClockCycles(dut.clk, 80)
        await ReadOnly()
        assert received == len(expected_rx), received
        assert rx_during_tx > 900, rx_during_tx
        assert int(dut.rx_frame_errors.value) == 0
        assert int(dut.tx_drained.value) == 1
        dut._log.info('seeded simultaneous PHY PASS rx=%d tx=%d overlapping=%d cycles=%d',
                      received, len(tx_bytes), rx_during_tx, cycles)
    finally:
        observer.cancel()
        clock.cancel()
