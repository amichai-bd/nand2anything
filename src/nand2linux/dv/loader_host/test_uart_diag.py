"""Read-only UART diagnostic words via the public 16550 bus ports."""
import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def read_only_diagnostics(dut):
    cycles = 0

    async def step(**values):
        nonlocal cycles
        cycles += 1
        assert cycles <= 5000
        dut.clk.value = 0
        for key, value in values.items():
            getattr(dut, key).value = value
        await Timer(20, unit="ns")
        dut.clk.value = 1
        await Timer(20, unit="ns")
        return int(dut.core_word.value), int(dut.host_word.value)

    await step(rst=1, ready=1, core_read=0, host_read=0,
               core_write=0, write_word=0, word_idx=2, lanes=15,
               rx_valid=0, rx_byte=0, phy_errors=0, mux_drops=0)
    await step(rst=0)
    # External PHY and mux loss counters are passed through without mutating
    # the 8250 byte registers. FCR enables the full 16-byte FIFO.
    await step(core_write=1, word_idx=0, lanes=4, write_word=0x10000)
    await step(core_write=0, word_idx=2, phy_errors=3, mux_drops=5)
    for byte in range(16):
        await step(rx_valid=1, rx_byte=byte)
    await step(rx_valid=1, rx_byte=0xee)
    await step(rx_valid=0)
    core, host = await step(core_read=1, host_read=1, word_idx=2)
    assert core == (1 << 16) | 3
    assert host == core
    for _ in range(3):
        core, _ = await step(word_idx=2)
        assert core == (1 << 16) | 3  # no clear-on-read
    core, host = await step(word_idx=3)
    assert core == host == 5
    # Writes to diagnostics cannot alter them or alias standard RBR/LSR.
    await step(core_read=0, host_read=0, core_write=1,
               word_idx=2, lanes=15, write_word=0xffffffff)
    core, _ = await step(core_read=1, core_write=0, word_idx=2)
    assert core == (1 << 16) | 3
    core, _ = await step(word_idx=1, lanes=2)
    assert (core >> 8) & 2  # OE remains standard sticky status
    core, _ = await step(word_idx=2, lanes=15)
    assert core == (1 << 16) | 3  # reading LSR did not clear history
    core, _ = await step(word_idx=0, lanes=1)
    assert core & 0xff == 0  # first FIFO byte survived diagnostic accesses
    await step(rst=1, core_read=0, phy_errors=0, mux_drops=0)
    core, host = await step(rst=0, core_read=1, host_read=1, word_idx=2)
    assert core == host == 0
    core, host = await step(word_idx=3)
    assert core == host == 0
    cocotb.log.info("UART_DIAG_PASS cycles=%d", cycles)
