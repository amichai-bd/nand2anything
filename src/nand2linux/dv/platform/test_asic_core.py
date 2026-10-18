"""Full core boundary smoke; independent serial UART at exactly 2 Mbaud.

No boot commit is sent, so this fixture ROM cannot be executed. The test
establishes reset/clock composition and the real enabled boot PHY/handoff;
separate production-core tests own DMA payload integrity and CPU execution.
"""
import zlib

import cocotb
from cocotb.triggers import Timer, FallingEdge
from .test_uart_mem_link import frame


async def clock(signal, period, phase=0):
    signal.value = 0
    await Timer(period + phase, unit='ns')
    while True:
        signal.value = 1
        await Timer(period // 2, unit='ns')
        signal.value = 0
        await Timer(period // 2, unit='ns')


async def receive(signal, count):
    result = bytearray()
    for _ in range(count):
        await FallingEdge(signal)
        await Timer(750, unit='ns')
        value = 0
        for bit in range(8):
            value |= int(signal.value) << bit
            await Timer(500, unit='ns')
        assert int(signal.value) == 1, 'invalid serial stop bit'
        result.append(value)
    return bytes(result)


async def send(signal, data):
    for byte in data:
        for value in [0] + [(byte >> bit) & 1 for bit in range(8)] + [1]:
            signal.value = value
            await Timer(500, unit='ns')
    signal.value = 1


@cocotb.test(timeout_time=2, timeout_unit='ms')
async def full_core_boot_boundary(d):
    for name in ('jtag_tck', 'jtag_tdi', 'jtag_ir', 'jtag_capture',
                 'jtag_shift', 'jtag_update', 'jtag_update_ir', 'status_key', 'DRAM_DQ_i'):
        getattr(d, name).value = 0
    d.UART_RX.value = d.PS2_CLK.value = d.PS2_DAT.value = 1
    d.async_reset.value = 1
    d.clocks_valid.value = 0
    for name, period, phase in [('clk',40,0),('clk_mem',10,0),('clk_sdram',10,-3),
                                ('clk_vga',40,0),('clk_vga_dac',40,20)]:
        cocotb.start_soon(clock(getattr(d,name),period,phase))
    await Timer(160, unit='ns')
    assert int(d.DRAM_DQ_oe.value) == 0
    assert int(d.DRAM_CKE.value) == 0
    d.async_reset.value = 0
    await Timer(100, unit='ns')
    assert int(d.DRAM_CKE.value) == 0, 'invalid clocks released reset'
    d.clocks_valid.value = 1
    await Timer(250, unit='us')
    assert int(d.LEDR.value) & 4, 'full controller failed 200 us initialization'
    assert not int(d.boot_cpu_released.value), 'CPU escaped uncommitted DMA boot'
    assert not int(d.boot_error.value)
    for _ in range(80):
        await Timer(1,unit='ns')
        assert int(d.DRAM_CLK.value) == int(d.clk_sdram.value)
        assert int(d.VGA_CLK.value) == int(d.clk_vga_dac.value)
    # Discover through the actual board-equivalent RX/TX PHY before any
    # legacy I/B exchange. Common discovery must not claim legacy ownership.
    task = cocotb.start_soon(receive(d.UART_TX, 55))
    await send(d.UART_RX, frame(1))
    response = await task
    assert response[:6] == bytes((0x8a, 1, 0x81, 7, 44, 0))
    assert response[-5] == 0
    assert int.from_bytes(response[-4:], 'little') == zlib.crc32(response[1:-4])
    words = [int.from_bytes(response[i:i+4], 'little') for i in range(6, 50, 4)]
    assert words[:2] == [0x4d41324e, 0x206c326e]
    assert words[5:] == [0x80001000, 0x03fff000, 3, 0x30000000, 0x4000, 6]
    await Timer(25, unit='us')
    for expected, command in [(b'N2DMA\x01\x02\n',b'I'), (b'b',b'B')]:
        task = cocotb.start_soon(receive(d.UART_TX, len(expected)))
        await send(d.UART_RX,command)
        assert await task == expected
        await Timer(25,unit='us')
    assert int(d.boot_high_rate.value), 'real boot handoff did not arm DMA engine'
    assert not int(d.boot_error.value)
    assert not int(d.boot_cpu_released.value)
    # Clock-valid withdrawal is an off-edge asynchronous cold reset.
    await Timer(3,unit='ns')
    d.clocks_valid.value = 0
    await Timer(1,unit='ns')
    assert int(d.DRAM_CKE.value) == 0
    assert int(d.DRAM_DQ_oe.value) == 0
    assert int(d.UART_TX.value) == 1
    await Timer(200,unit='ns')
    d.clocks_valid.value = 1
    await Timer(250,unit='us')
    task = cocotb.start_soon(receive(d.UART_TX,8))
    await send(d.UART_RX,b'I')
    assert await task == b'N2DMA\x01\x02\n', 'boot PHY did not rearm after cold reset'
    assert not int(d.boot_cpu_released.value)
    d._log.info('PASS full core clocks/reset, cold common Identify, boot identify/handoff and cold rearm; CPU intentionally held')
