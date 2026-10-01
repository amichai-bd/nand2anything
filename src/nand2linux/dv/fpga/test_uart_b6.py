"""Actual canonical public PHY, two phases/all bytes, no composed W change."""
import json
import os
from pathlib import Path
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, ReadOnly, Timer
from cocotb.utils import get_sim_time
from .uart_b6_oracle import PERIOD_NS, bits, check_received


async def run_framing(dut, bit_clocks):
    assert bit_clocks in (5, 6)
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25000000, 40000, 85)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.rx.value = 1
    dut.bit_clks.value = bit_clocks
    dut.tx_valid.value = 0
    dut.tx_byte.value = 0
    sent, received = [], []
    cycles = 0
    now = lambda: int(get_sim_time(unit='ns'))

    async def observe():
        nonlocal cycles
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            cycles += 1
            assert cycles <= 40000, 'finite PHY cycle ceiling'
            assert int(dut.rx_frame_errors.value) == 0, 'invalid 8N1 frame'
            assert int(dut.tx.value) == 1 and int(dut.tx_busy.value) == 0
            if not int(dut.rst.value) and int(dut.rx_valid.value):
                received.append(dict(value=int(dut.rx_byte.value), time_ns=now()))
                assert len(received) <= 512, 'duplicate/unsolicited byte'

    async def watchdog():
        await Timer(40000 * PERIOD_NS, unit='ns')
        raise AssertionError('PHY elapsed simulation bound')

    tasks = [cocotb.start_soon(Clock(dut.clk, PERIOD_NS, unit='ns').start(start_high=False)),
             cocotb.start_soon(observe()), cocotb.start_soon(watchdog())]
    try:
        await ClockCycles(dut.clk, 4)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        await ClockCycles(dut.clk, 8)
        for phase in (0, 20):
            await FallingEdge(dut.clk)
            # Both offsets avoid a clock-drive race: falling+1ns and
            # rising+1ns, exactly half a host clock apart.
            await Timer(1 + phase, unit='ns')
            for value in range(256):
                start = now()
                for bit in bits(value):
                    dut.rx.value = bit
                    await Timer(bit_clocks * PERIOD_NS, unit='ns')
                sent.append(dict(value=value, phase_ns=phase, start_ns=start, end_ns=now()))
            await ClockCycles(dut.clk, 12)
            await ReadOnly()
            assert len(received) == (256 if phase == 0 else 512)
            assert int(dut.rx_busy.value) == 0
        check_received(sent, received, bit_clocks)
        dut._log.info('UART_B%d PASS bytes=512 phases=2 errors=0 cycles=%d seed=85', bit_clocks, cycles)
    finally:
        Path(f'uart-b{bit_clocks}.json').write_text(json.dumps(dict(seed=85, cycles=cycles,
            bit_clocks=bit_clocks,
            sent=sent, received=received), indent=2) + '\n')
        for task in tasks:
            task.cancel()


@cocotb.test()
async def uart_b6_framing(dut):
    await run_framing(dut, 6)


@cocotb.test()
async def uart_b5_framing(dut):
    await run_framing(dut, 5)
