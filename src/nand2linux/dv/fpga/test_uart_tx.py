"""Pin-level 8N1 TX rate and FIFO boundary checks (no internal observations)."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer
from cocotb.utils import get_sim_time

CLOCK_NS = 40


async def setup(dut, period=25):
    dut.rst.value = 1
    dut.bit_clks.value = period
    dut.rx.value = 1
    dut.tx_valid.value = 0
    dut.tx_byte.value = 0
    await Timer(4 * CLOCK_NS, unit="ns")
    await FallingEdge(dut.clk)
    dut.rst.value = 0


async def offer(dut, byte):
    dut.tx_byte.value = byte
    dut.tx_valid.value = 1
    await Timer(CLOCK_NS, unit="ns")
    dut.tx_valid.value = 0


async def decode(dut, received, starts, periods):
    """Independent pin sampler; each expected frame has its own captured rate."""
    for period in periods:
        await FallingEdge(dut.tx)
        starts.append(int(get_sim_time(unit="ns")))
        await Timer(period * CLOCK_NS // 2, unit="ns")
        assert int(dut.tx.value) == 0, "start bit"
        value = 0
        for bit in range(8):
            await Timer(period * CLOCK_NS, unit="ns")
            value |= int(dut.tx.value) << bit
        await Timer(period * CLOCK_NS, unit="ns")
        assert int(dut.tx.value) == 1, "stop bit"
        received.append(value)
    await FallingEdge(dut.tx)
    raise AssertionError("unsolicited frame after expected bytes")


@cocotb.test(timeout_time=100_000_000, timeout_unit="ns")
async def uart_tx_sustained(dut):
    cocotb.start_soon(Clock(dut.clk, CLOCK_NS, unit="ns").start())
    # More than FIFO_DEPTH * character_clocks frames exposes a one-clock gap.
    expected = bytes((i * 73 + 19) & 255 for i in range(6000))
    for raw_period in (0, 1, 2, 25):
        period = max(raw_period, 1)
        await setup(dut, raw_period)
        received, starts = [], []
        task = cocotb.start_soon(decode(dut, received, starts, [period] * len(expected)))
        await FallingEdge(dut.clk)
        for byte in expected:
            await offer(dut, byte)
            await Timer((10 * period - 1) * CLOCK_NS, unit="ns")
        await Timer(20 * period * CLOCK_NS, unit="ns")
        task.cancel()
        assert bytes(received) == expected, (raw_period, len(received), len(expected))
        assert all(b - a == 10 * period * CLOCK_NS for a, b in zip(starts, starts[1:])), raw_period
        assert int(dut.tx_busy.value) == 0
        dut._log.info("period=%d: %d exact bytes, no inter-frame gap", raw_period, len(received))


@cocotb.test(timeout_time=2_000_000, timeout_unit="ns")
async def uart_tx_boundaries(dut):
    cocotb.start_soon(Clock(dut.clk, CLOCK_NS, unit="ns").start())

    # Empty FIFO plus an input precisely on stop completion: queued, not lost.
    await setup(dut)
    received, starts = [], []
    task = cocotb.start_soon(decode(dut, received, starts, [25, 25]))
    await FallingEdge(dut.clk)
    await offer(dut, 0xA6)
    await FallingEdge(dut.tx)
    await Timer((250 * CLOCK_NS) - CLOCK_NS // 2, unit="ns")
    await offer(dut, 0x39)
    await Timer(260 * CLOCK_NS, unit="ns")
    task.cancel()
    assert received == [0xA6, 0x39], received
    assert starts[1] - starts[0] == 251 * CLOCK_NS

    # Fill all sixteen queued slots while first frame is active. Admission
    # sees the pre-edge full state, even on a simultaneous frame reload.
    await setup(dut)
    expected = [0xB7] + list(range(16))
    received, starts = [], []
    task = cocotb.start_soon(decode(dut, received, starts, [25] * len(expected)))
    await FallingEdge(dut.clk)
    await offer(dut, expected[0])
    await FallingEdge(dut.tx)
    start = int(get_sim_time(unit="ns"))
    await Timer(CLOCK_NS // 2, unit="ns")
    for byte in expected[1:]:
        await offer(dut, byte)
    boundary = start + 250 * CLOCK_NS - CLOCK_NS // 2
    await Timer(boundary - int(get_sim_time(unit="ns")), unit="ns")
    await offer(dut, 0xEE)
    await Timer(17 * 250 * CLOCK_NS, unit="ns")
    task.cancel()
    assert received == expected, received
    assert all(b - a == 250 * CLOCK_NS for a, b in zip(starts, starts[1:]))
    assert int(dut.tx_busy.value) == 0

    # A queued frame captures the new divisor only upon starting.
    await setup(dut, 25)
    received, starts = [], []
    task = cocotb.start_soon(decode(dut, received, starts, [25, 2, 1]))
    await FallingEdge(dut.clk)
    await offer(dut, 0x93)
    await FallingEdge(dut.tx)
    await Timer(CLOCK_NS // 2, unit="ns")
    await offer(dut, 0x56)
    await offer(dut, 0xC1)
    dut.bit_clks.value = 2
    await Timer((250 - 3) * CLOCK_NS, unit="ns")
    # At this point the first frame is completing. Wait for next start;
    # then change the live divisor during that frame.
    await FallingEdge(dut.tx)
    await Timer(CLOCK_NS // 2, unit="ns")
    dut.bit_clks.value = 1
    await Timer(40 * CLOCK_NS, unit="ns")
    task.cancel()
    assert received == [0x93, 0x56, 0xC1], received
    assert [b - a for a, b in zip(starts, starts[1:])] == [250 * CLOCK_NS, 20 * CLOCK_NS]

    # Reset exactly where a queued byte would reload; no stale frame follows.
    await setup(dut)
    await FallingEdge(dut.clk)
    await offer(dut, 0x95)
    await FallingEdge(dut.tx)
    start = int(get_sim_time(unit="ns"))
    await Timer(CLOCK_NS // 2, unit="ns")
    await offer(dut, 0xDA)
    await Timer(start + 250 * CLOCK_NS - CLOCK_NS // 2 - int(get_sim_time(unit="ns")), unit="ns")
    dut.rst.value = 1
    await Timer(CLOCK_NS, unit="ns")
    assert int(dut.tx.value) == 1 and int(dut.tx_busy.value) == 0
    dut.rst.value = 0
    for _ in range(300):
        await Timer(CLOCK_NS, unit="ns")
        assert int(dut.tx.value) == 1 and int(dut.tx_busy.value) == 0, "stale TX after reset"
    received, starts = [], []
    task = cocotb.start_soon(decode(dut, received, starts, [25]))
    await offer(dut, 0x42)
    await Timer(260 * CLOCK_NS, unit="ns")
    task.cancel()
    assert received == [0x42], received
