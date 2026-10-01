"""A CPU MMIO store must rearm boot DMA after a verified release."""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer, with_timeout


@cocotb.test()
async def boot_dma_core_store_rearms(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 30_000, 253)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.dma_req_valid.value = 0
    dut.dma_req_write.value = 0
    dut.dma_req_address.value = 0
    dut.dma_req_data.value = 0
    dut.dma_req_mask.value = 0
    dut.verified_release.value = 0
    dut.boot_record_valid.value = 0
    dut.boot_record_generation.value = 0
    dut.boot_record_entry.value = 0
    dut.boot_record_dtb.value = 0
    dut.warm_request.value = 0
    dut.stall_engine_ready.value = 0
    dut.stall_producers_stopped.value = 0
    dut.boot_serial_rx.value = 1
    clock = cocotb.start_soon(Clock(dut.clk, 80, unit='ns').start(start_high=False))
    cycles = 0

    async def step():
        nonlocal cycles
        await ClockCycles(dut.clk, 1)
        cycles += 1
        assert cycles < 30_000

    async def write_line(address, words):
        line = int.from_bytes(b''.join(w.to_bytes(4, 'little') for w in words), 'little')
        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 1
        dut.dma_req_write.value = 1
        dut.dma_req_address.value = address
        dut.dma_req_data.value = line
        dut.dma_req_mask.value = 0xFFFF
        await Timer(1, unit='ns')
        while not int(dut.dma_req_ready.value):
            await step()
        await step()
        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 0
        while not int(dut.dma_drained.value):
            await step()

    try:
        for _ in range(4):
            await step()
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        while not int(dut.sdram_initialized.value):
            await step()
        # At 0x80000000: load MMIO base and exact key, then store the key to
        # the reset REQUEST register. The second line loops if the store fails.
        await write_line(0, [0x200000b7, 0x57415137, 0x24d10113, 0x1020a423])
        await write_line(16, [0x0000006f, 0x00000013, 0x00000013, 0x00000013])
        assert int(dut.model_writes.value) == 2
        await FallingEdge(dut.clk)
        dut.verified_release.value = 1
        await step()
        await FallingEdge(dut.clk)
        dut.verified_release.value = 0
        while not int(dut.cpu_run.value):
            await step()

        accepted = False
        reset_seen = False
        phases = set()
        for _ in range(8000):
            await step()
            phases.add(int(dut.warm_phase.value))
            accepted |= bool(int(dut.warm_request_accept.value))
            reset_seen |= bool(int(dut.warm_reset_active.value))
            assert int(dut.warm_failed.value) == 0, (cycles, sorted(phases))
            if reset_seen and not int(dut.warm_busy.value):
                break
        else:
            raise AssertionError(f'core warm reset did not finish: cycles={cycles} phases={sorted(phases)}')
        assert accepted, ('CPU store never accepted', cycles, sorted(phases))
        assert reset_seen, ('CPU store did not commit reset', cycles, sorted(phases))
        assert int(dut.cpu_run.value) == 0
        assert int(dut.rst_func.value) == 1
        assert int(dut.dma_drained.value) == 1
        assert int(dut.boot_link_high_rate.value) == 0
        assert int(dut.boot_link_fault.value) == 0
        assert int(dut.boot_rx_errors.value) == 0

        # The re-armed loader identifies at exact 2 Mbaud: 6.25 clocks/bit.
        async def receive_identity():
            data = bytearray()
            for _ in range(8):
                await FallingEdge(dut.boot_serial_tx)
                elapsed = 0
                levels = []
                for index in range(10):
                    target = round((index + 0.5) * 6.25)
                    await ClockCycles(dut.clk, target - elapsed)
                    elapsed = target
                    levels.append(int(dut.boot_serial_tx.value))
                assert (levels[0], levels[9]) == (0, 1), levels
                data.append(sum(bit << index for index, bit in enumerate(levels[1:9])))
            return bytes(data)

        receiver = cocotb.start_soon(receive_identity())
        bits = [0] + [(ord('I') >> index) & 1 for index in range(8)] + [1]
        for index, bit in enumerate(bits):
            await FallingEdge(dut.clk)
            dut.boot_serial_rx.value = bit
            await ClockCycles(dut.clk, 7 if index % 4 == 3 else 6)
        dut.boot_serial_rx.value = 1
        identity = await with_timeout(receiver, 500, 'us')
        assert identity == b'N2DMA\x01\x02\n', (identity, int(dut.boot_rx_errors.value),
                                                 int(dut.boot_link_fault.value))
        dut._log.info('CPU MMIO warm reset rearmed boot DMA PASS cycles=%d phases=%s',
                      cycles, sorted(phases))
    finally:
        clock.cancel()
