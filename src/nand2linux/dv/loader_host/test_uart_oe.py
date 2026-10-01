"""Set-dominant OE public-interface cases; proposed 5000 cycles/30 s/seed85."""
import cocotb
import os
from cocotb.triggers import Timer


@cocotb.test()
async def simultaneous_lsr_overflow(dut):
    assert int(os.environ['DV_CLOCK_HZ']) == 25000000
    assert int(os.environ['DV_MAX_CYCLES']) == 5000
    assert int(os.environ['DV_SEED']) == 85
    cycles = 0

    async def edge(**values):
        nonlocal cycles
        cycles += 1
        assert cycles <= 5000, 'UART OE cycle budget exceeded'
        dut.clk.value = 0
        for name, value in values.items():
            getattr(dut, name).value = value
        await Timer(20, unit="ns")
        # Both public responses capture pre-edge register status at this edge.
        dut.clk.value = 1
        await Timer(20, unit="ns")
        return int(dut.core_word.value), int(dut.host_word.value)

    async def reset_full():
        await edge(rst=1, ready=1, core_read=0, host_read=0,
                   core_write=0, write_word=0,
                   word_idx=1, lanes=2, rx_valid=0, rx_byte=0,
                   phy_errors=0, mux_drops=0)
        await edge(rst=0)
        await edge(core_write=1, word_idx=0, lanes=4, write_word=0x10000)
        await edge(core_write=0, word_idx=1, lanes=2)
        for byte in range(16):
            await edge(rx_valid=1, rx_byte=byte)
        await edge(rx_valid=0)

    async def read_lsr(arm):
        pair = await edge(core_read=arm == "core", host_read=arm == "host",
                          word_idx=1, lanes=2, rx_valid=0, ready=1)
        await edge(core_read=0, host_read=0)
        return (pair[arm == "host"] >> 8) & 255

    for arm in ("core", "host"):
        for old_oe in (0, 1):
            await reset_full()
            if old_oe:
                await edge(rx_valid=1, rx_byte=0xee)
                await edge(rx_valid=0)
            pair = await edge(core_read=arm == "core", host_read=arm == "host",
                              rx_valid=1, rx_byte=0xff)
            assert ((pair[arm == "host"] >> 9) & 1) == old_oe
            await edge(core_read=0, host_read=0, rx_valid=0)
            assert (await read_lsr(arm)) & 2  # New event retained.
            assert not (await read_lsr(arm)) & 2  # Ordinary clear still works.
            # LSR must not pop payload; dropped bytes must not replace FIFO.
            for byte in range(16):
                pair = await edge(core_read=1, word_idx=0, lanes=1)
                assert pair[0] & 255 == byte
                await edge(core_read=0)
            assert not (await read_lsr(arm)) & 1

    # Held core read is not an acknowledgement; a host read still is.
    await reset_full()
    await edge(rx_valid=1, core_read=1, ready=0)
    await edge(rx_valid=0)
    await edge(core_read=0)
    assert (await read_lsr("host")) & 2

    # Reset wins even if pre-edge FIFO full and new RX event coincide.
    await reset_full()
    await edge(rst=1, rx_valid=1, core_read=1)
    await edge(rst=0, rx_valid=0, core_read=0)
    assert not (await read_lsr("core")) & 3
    cocotb.log.info('UART_OE_PASS seed=85 cycles=%d max_cycles=5000 clock_hz=25000000', cycles)
