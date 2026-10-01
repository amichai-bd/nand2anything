"""Verified boot record drives the real reset ROM into a DMA-written instruction."""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer


@cocotb.test()
async def boot_dma_rom_first_firmware_retire(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 30_000, 245)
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
    clock = cocotb.start_soon(Clock(dut.clk, 80, unit='ns').start(start_high=False))
    cycles = 0

    async def step():
        nonlocal cycles
        await ClockCycles(dut.clk, 1)
        cycles += 1
        assert cycles <= 30_000
        assert int(dut.dma_fault.value) == 0

    try:
        for _ in range(4):
            await step()
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        while not int(dut.sdram_initialized.value):
            await step()
            assert not int(dut.cpu_run.value)
            assert not int(dut.retire_valid.value)

        # Firmware starts at 0x80200000, byte offset 2 MiB in SDRAM.
        # The backing memory is filled only through the boot owner port.
        words = [0x00000013, 0x0000006f, 0x00000013, 0x00000013]
        line = int.from_bytes(b''.join(word.to_bytes(4, 'little') for word in words),
                              'little')
        await FallingEdge(dut.clk)
        dut.dma_req_address.value = 0x200000
        dut.dma_req_data.value = line
        dut.dma_req_mask.value = 0xffff
        dut.dma_req_write.value = 1
        dut.dma_req_valid.value = 1
        await Timer(1, unit='ns')
        while not int(dut.dma_req_ready.value):
            await step()
        await step()
        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 0
        while not int(dut.dma_drained.value):
            await step()
            assert not int(dut.retire_valid.value)
        assert int(dut.model_writes.value) == 1

        # Emulate only the already verified hardware engine's release record.
        await FallingEdge(dut.clk)
        dut.boot_record_valid.value = 1
        dut.boot_record_generation.value = 7
        dut.boot_record_entry.value = 0x80200000
        dut.boot_record_dtb.value = 0x83ff0000
        dut.verified_release.value = 1
        await step()
        await FallingEdge(dut.clk)
        dut.verified_release.value = 0
        while not int(dut.cpu_run.value):
            await step()
        saw_rom = False
        for _ in range(1500):
            await step()
            if int(dut.retire_valid.value):
                pc = int(dut.retire_pc.value)
                instruction = int(dut.retire_instruction.value)
                if pc == 0x80000000:
                    saw_rom = True
                if pc == 0x80200000:
                    assert saw_rom
                    assert instruction == 0x00000013
                    break
        else:
            raise AssertionError('verified ROM did not reach DMA-written firmware')
        assert int(dut.model_reads.value) >= 1
        assert not int(dut.dma_req_ready.value)
    finally:
        clock.cancel()
