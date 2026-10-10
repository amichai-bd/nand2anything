"""Board wrapper composition, not electrical/physical inter-board evidence."""
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Timer

from src.nand2playground.dv.c2c.test_c2c_node import Host, wait_link
from src.nand2playground.tools import c2c_frames as f


@cocotb.test(timeout_time=1600, timeout_unit="ms")
async def board_pair(dut):
    seed = int(os.environ.get("DV_SEED", "134"))
    rng = random.Random(seed)
    host = Host(dut, bit_clks=217, clock_period_ns=40)  # Actual 25 MHz board default, 115207 baud.
    dut.rst_a.value = dut.rst_b.value = 1
    dut.uart_rx.value = 1
    dut.absent_b.value = 0
    tasks = [cocotb.start_soon(Clock(dut.ref_a, 20_000, unit="ps").start())]
    await Timer(7_000, unit="ps")
    tasks.append(cocotb.start_soon(Clock(dut.ref_b, 20_666, unit="ps").start()))
    monitor = cocotb.start_soon(host.monitor())
    try:
        await Timer(200, unit="ns")
        dut.rst_a.value = dut.rst_b.value = 0
        await wait_link(dut, 1)
        # Both actual clock-divider wrappers, fixed node IDs and LED mappings.
        assert await host.peek(f.CR_ID) == [0xC2C00001]
        assert await host.peek(f.CR_ID, hops=1) == [0xC2C00002]
        await host.poke(f.CR_LED, [0x2AAAA], label="DE2 LEDs")
        await host.poke(f.CR_LED, [0x2A5], hops=1, label="DE10 LEDs")
        assert int(dut.led_a.value) == 0x2AAAA
        assert int(dut.led_b.value) == 0x0A5  # LEDR9 is separately link-up.
        assert int(dut.link_up_b.value) == 1
        assert await host.peek(f.CR_LED, hops=1) == [0x2A5]

        dut._log.info("actual-board ID and LED mapping passed")

        # Three exact full frames, distinct payloads, both ends of the RAM.
        transferred = 0
        for repeat, address in enumerate((0, 768, 0)):
            words = [rng.getrandbits(32) for _ in range(256)]
            await host.mem_write(2, address, words, f"board 256-word write {repeat}")
            await host.mem_read_check(2, address, 256, f"board 256-word read {repeat}")
            transferred += 256
            dut._log.info("exact 256-word transfer %d passed", repeat)
        dut._log.info("seed=%d: 3 exact 256-word transfers, %d words/%d bytes each direction",
                      seed, transferred, 4 * transferred)

        # Unplug model leaves node running; pulled-up READY_N must drop link.
        dut.absent_b.value = 1
        await wait_link(dut, 0)
        await host.transact(f.OP_CR_READ, f.CR_ID, hops=1, expect=f.STATUS_NO_ROUTE,
                            label="disconnected read")
        await host.transact(f.OP_MEM_WRITE, 0, hops=1, words=[0x55] * 256,
                            expect=f.STATUS_NO_ROUTE, label="disconnected full write")
        assert await host.peek(f.CR_ID) == [0xC2C00001]
        dut.absent_b.value = 0
        await wait_link(dut, 1)
        assert await host.peek(f.CR_ID, hops=1) == [0xC2C00002]
        await host.mem_read_check(2, 0, 256, "disconnect did not mutate memory")

        # Reconfiguration-like reset drops READY_N, clears LEDs and recovers.
        dut.rst_b.value = 1
        await wait_link(dut, 0)
        assert int(dut.led_b.value) == 0
        await host.transact(f.OP_CR_READ, f.CR_ID, hops=1, expect=f.STATUS_NO_ROUTE,
                            label="remote reset read")
        dut.rst_b.value = 0
        await wait_link(dut, 1)
        assert await host.peek(f.CR_ID, hops=1) == [0xC2C00002]
        assert await host.peek(f.CR_LED, hops=1) == [0]
        await host.mem_read_check(2, 768, 256, "RAM survives logical reset")
        assert not host.received
        dut._log.info("disconnect and logical-reset NO_ROUTE/recovery passed; physical behavior unverified")
    finally:
        monitor.cancel()
        for task in tasks:
            task.cancel()
