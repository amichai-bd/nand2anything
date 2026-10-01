"""Boot mux plus real SDRAM controller against the independent pin device."""

import os

import cocotb

from src.nand2linux.dv.memory.sdram_g3_oracle import Operation, pattern
from src.nand2linux.dv.memory.test_sdram_board import Driver


@cocotb.test(timeout_time=2, timeout_unit='ms')
async def boot_sdram_pin_roundtrip(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 20_000, 222)
    dut.verified_release.value = 0
    driver = Driver(dut)
    await driver.reset(1)
    assert int(dut.cpu_run.value) == 0
    assert int(dut.protocol_fault.value) == 0

    first = pattern(31)
    second = pattern(32)
    await driver.operation(Operation(0x120, True, first))
    assert await driver.operation(Operation(0x120)) == first
    await driver.operation(Operation(0x120, True, second, 0x0F0F))
    expected = sum((((second if 0x0F0F & (1 << lane) else first) >> (8 * lane)) & 0xFF)
                   << (8 * lane) for lane in range(16))
    assert await driver.operation(Operation(0x120)) == expected
    for _ in range(300):
        await driver.step()
    assert len(driver.model.refresh) >= 3
    assert int(dut.dma_drained.value) == 1
    assert driver.model.read_commands == 2
    assert driver.model.write_commands == 2

    dut.verified_release.value = 1
    await driver.step()
    dut.verified_release.value = 0
    await driver.step()
    assert int(dut.cpu_run.value) == 1
    assert int(dut.request_ready.value) == 0
    assert int(dut.protocol_fault.value) == 0
    # A duplicate permission pulse after CPU ownership cannot reopen DMA.
    dut.verified_release.value = 1
    await driver.step()
    dut.verified_release.value = 0
    await driver.step()
    assert int(dut.cpu_run.value) == 1
    assert int(dut.request_ready.value) == 0
    assert int(dut.protocol_fault.value) == 0
    dut._log.info('boot mux SDRAM pin roundtrip PASS cycles=%d refresh=%d',
                  driver.total, len(driver.model.refresh))


@cocotb.test(timeout_time=2, timeout_unit='ms')
async def boot_sdram_pin_cold_abort(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 20_000, 224)
    dut.verified_release.value = 0
    driver = Driver(dut)
    await driver.reset(1)
    first = pattern(31)

    # Reset after an accepted write, before its eight beats complete. The
    # controller and owner both lose that epoch; no stale response escapes.
    await driver.reset(1)
    abort_write = Operation(0x140, True, pattern(33))
    assert await driver.step(abort_write, valid=True)
    assert int(dut.dma_drained.value) == 0
    await driver.reset(1)
    assert int(dut.cpu_run.value) == 0
    assert int(dut.protocol_fault.value) == 0
    assert not driver.responses
    await driver.operation(Operation(0x140, True, first))
    assert await driver.operation(Operation(0x140)) == first
    assert len(driver.responses) == 1
    dut._log.info('boot mux SDRAM write-abort PASS cycles=%d', driver.total)


@cocotb.test(timeout_time=2, timeout_unit='ms')
async def boot_sdram_pin_read_abort(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 20_000, 225)
    dut.verified_release.value = 0
    driver = Driver(dut)
    await driver.reset(1)
    second = pattern(32)
    await driver.operation(Operation(0x140, True, pattern(31)))

    # Reset after accepting a read, before the CL2 response. Recovery starts
    # a new DMA epoch and still returns only the newly written line.
    read_deadline = driver.cycle + 220
    while not await driver.step(Operation(0x140), valid=True):
        assert driver.cycle < read_deadline
    assert int(dut.dma_drained.value) == 0
    await driver.reset(1)
    assert int(dut.cpu_run.value) == 0
    assert not driver.responses
    await driver.operation(Operation(0x140, True, second))
    assert await driver.operation(Operation(0x140)) == second
    assert len(driver.responses) == 1
    dut._log.info('boot mux SDRAM read-abort PASS cycles=%d', driver.total)
