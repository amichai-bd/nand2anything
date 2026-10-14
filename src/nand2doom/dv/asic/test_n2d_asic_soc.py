"""Run the unchanged board-visible oracle against the full neutral ASIC core."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import Timer

from src.common.dv.jtag.test_jtag_keyboard import Bench
from src.nand2doom.dv.fpga.test_n2d_de2_115 import board_serial_sdram_video_contract


def clear_scan(dut):
    for name in ('tck', 'tdi', 'capture', 'shift', 'update', 'update_ir', 'ir'):
        getattr(dut, 'scan_' + name + '_i').value = 0


@cocotb.test(timeout_time=25, timeout_unit='ms')
async def full_core_serial_sdram_video(dut):
    clear_scan(dut)
    # Reuse the existing independent external pin/software oracle, not an
    # internal-array backdoor or a second copy of its expected results.
    await board_serial_sdram_video_contract.func(dut)


class ScanPins:
    def __init__(self, dut):
        self.dut = dut

    def __getattr__(self, name):
        return getattr(self.dut, 'scan_' + name)


class CoreScanBench(Bench):
    async def tick(self, count=1):
        for _ in range(count):
            await Timer(40, unit='ns')
            self.cycles += 1


@cocotb.test(timeout_time=1, timeout_unit='ms')
async def neutral_scan_endpoint(dut):
    clear_scan(dut)
    dut.KEY.value = 0
    dut.UART_RX.value = 1
    dut.PS2_CLK.value = 1
    dut.PS2_DAT.value = 1
    dut.dram_data_i.value = 0
    dut.dram_drive_i.value = 0
    cocotb.start_soon(Clock(dut.CLOCK_50, 20, unit='ns').start())
    await Timer(100, unit='ns')
    dut.KEY.value = 1
    await Timer(250, unit='us')
    assert int(dut.LEDR.value) == 7
    b = CoreScanBench(ScanPins(dut))
    for _ in range(5):
        await b.tck()
    assert await b.status() == (0, 0, 0, 0, 0, 0)
    assert await b.send(0, bytes.fromhex('1c f0 1c')) == (0, 0, 1, 3, 0, 3)
    # Same command is replay-safe. It reaches the live endpoint inside the
    # full SoC, proving synthesis must not select the portable idle TAP.
    assert await b.send(0, bytes.fromhex('1c f0 1c')) == (0, 0, 1, 3, 0, 3)
