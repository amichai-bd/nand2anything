"""Public request/response checks for the boot-only SDRAM owner switch."""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer


@cocotb.test()
async def boot_sdram_owner(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 5000, 221)
    dut.clk.value = 0
    for name in ('rst', 'verified_release', 'dma_req_valid', 'dma_req_write',
                 'dma_req_address', 'dma_req_data', 'dma_req_mask',
                 'cpu_req_valid', 'cpu_req_write', 'cpu_req_address',
                 'cpu_req_data', 'cpu_req_mask', 'ctrl_req_ready',
                 'ctrl_resp_valid', 'ctrl_resp_data', 'ctrl_idle',
                 'ctrl_initialized'):
        getattr(dut, name).value = 0
    clock = cocotb.start_soon(Clock(dut.clk, 80, unit='ns').start(start_high=False))

    async def settle():
        await Timer(1, unit='ns')

    async def reset():
        await FallingEdge(dut.clk)
        dut.rst.value = 1
        await ClockCycles(dut.clk, 2)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        await settle()
        assert int(dut.cpu_run.value) == 0
        assert int(dut.protocol_fault.value) == 0

    try:
        await reset()
        dut.ctrl_initialized.value = 1
        dut.ctrl_idle.value = 1
        dut.ctrl_req_ready.value = 1
        dut.cpu_req_valid.value = 1
        dut.cpu_req_address.value = 0x100
        await settle()
        assert int(dut.cpu_req_ready.value) == 0
        assert int(dut.ctrl_req_valid.value) == 0

        # A masked line write reaches the controller without CPU admission.
        dut.dma_req_valid.value = 1
        dut.dma_req_write.value = 1
        dut.dma_req_address.value = 0x120
        dut.dma_req_data.value = int.from_bytes(bytes(range(16)), 'little')
        dut.dma_req_mask.value = 0x55AA
        await settle()
        assert int(dut.dma_req_ready.value) == 1
        assert int(dut.ctrl_req_valid.value) == 1
        assert int(dut.ctrl_req_write.value) == 1
        assert int(dut.ctrl_req_address.value) == 0x120
        assert int(dut.ctrl_req_data.value) == int.from_bytes(bytes(range(16)), 'little')
        assert int(dut.ctrl_req_mask.value) == 0x55AA
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 0
        dut.ctrl_idle.value = 0
        dut.ctrl_req_ready.value = 0
        await settle()
        assert int(dut.dma_req_ready.value) == 0
        assert int(dut.dma_drained.value) == 0
        assert int(dut.cpu_run.value) == 0
        await ClockCycles(dut.clk, 4)
        await FallingEdge(dut.clk)
        dut.ctrl_idle.value = 1
        await ClockCycles(dut.clk, 1)
        await FallingEdge(dut.clk)
        await settle()
        assert int(dut.dma_drained.value) == 1

        # A refresh interval may delay the one-way transfer, but cannot
        # admit another DMA operation after verified release.
        dut.ctrl_idle.value = 0
        dut.verified_release.value = 1
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.verified_release.value = 0
        await settle()
        assert int(dut.cpu_run.value) == 0
        assert int(dut.dma_req_ready.value) == 0
        dut.ctrl_idle.value = 1
        await ClockCycles(dut.clk, 1)
        await FallingEdge(dut.clk)
        await settle()
        assert int(dut.cpu_run.value) == 1
        assert int(dut.cpu_req_ready.value) == 0  # controller ready still low
        dut.ctrl_req_ready.value = 1
        await settle()
        assert int(dut.cpu_req_ready.value) == 1
        assert int(dut.ctrl_req_valid.value) == 1
        assert int(dut.ctrl_req_address.value) == 0x100
        dut.dma_req_valid.value = 1
        await ClockCycles(dut.clk, 1)
        await FallingEdge(dut.clk)
        await settle()
        assert int(dut.protocol_fault.value) == 1
        assert int(dut.cpu_run.value) == 1
        assert int(dut.dma_req_ready.value) == 0

        # Cold reset revokes CPU ownership. A delayed read returns only to
        # DMA, and the response has to finish before release.
        dut.dma_req_valid.value = 0
        dut.cpu_req_valid.value = 0
        await reset()
        dut.ctrl_req_ready.value = 1
        dut.ctrl_idle.value = 1
        dut.ctrl_initialized.value = 1
        dut.dma_req_valid.value = 1
        dut.dma_req_write.value = 0
        dut.dma_req_address.value = 0x220
        await settle()
        assert int(dut.dma_req_ready.value) == 1
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 0
        dut.ctrl_req_ready.value = 0
        dut.ctrl_idle.value = 0
        await ClockCycles(dut.clk, 3)
        await FallingEdge(dut.clk)
        dut.ctrl_resp_data.value = 0x123456789ABCDEF0011223344556677
        dut.ctrl_resp_valid.value = 1
        await settle()
        assert int(dut.dma_resp_valid.value) == 1
        assert int(dut.dma_resp_data.value) == 0x123456789ABCDEF0011223344556677
        assert int(dut.cpu_resp_valid.value) == 0
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.ctrl_resp_valid.value = 0
        dut.ctrl_idle.value = 1
        await settle()
        assert int(dut.dma_drained.value) == 1
        dut.verified_release.value = 1
        await ClockCycles(dut.clk, 2)
        await FallingEdge(dut.clk)
        dut.verified_release.value = 0
        await settle()
        assert int(dut.cpu_run.value) == 1

        # An early release while a request is pending stays faulted until
        # cold reset, even after the SDRAM controller becomes idle.
        await reset()
        dut.ctrl_req_ready.value = 1
        dut.ctrl_idle.value = 1
        dut.dma_req_valid.value = 1
        dut.dma_req_write.value = 1
        dut.dma_req_address.value = 0x300
        dut.dma_req_mask.value = 0xFFFF
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 0
        dut.ctrl_idle.value = 0
        dut.verified_release.value = 1
        await ClockCycles(dut.clk, 1)
        await FallingEdge(dut.clk)
        dut.ctrl_idle.value = 1
        dut.verified_release.value = 0
        await ClockCycles(dut.clk, 2)
        await FallingEdge(dut.clk)
        await settle()
        assert int(dut.protocol_fault.value) == 1
        assert int(dut.cpu_run.value) == 0
        assert int(dut.ctrl_req_valid.value) == 0

        # Alignment errors are rejected before they can reach SDRAM.
        await reset()
        dut.dma_req_valid.value = 1
        dut.dma_req_address.value = 0x301
        await settle()
        assert int(dut.ctrl_req_valid.value) == 0
        assert int(dut.dma_req_ready.value) == 0
        await ClockCycles(dut.clk, 1)
        await FallingEdge(dut.clk)
        await settle()
        assert int(dut.protocol_fault.value) == 1
        dut._log.info('boot-only SDRAM owner mux PASS')
    finally:
        clock.cancel()
