"""Boot record oracle: public ROM reads expose only the latched hardware values."""

import cocotb
from pathlib import Path
import subprocess
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

BASE_LINE = 0x8000_0000 >> 4
RECORD_LINE = BASE_LINE + 255
ROOT = Path(__file__).resolve().parents[4]
PENDING = 0x3144_324E
VALID = 0x3244_324E


@cocotb.test(timeout_time=10, timeout_unit="us")
async def dma_boot_record_line(dut):
    dut.clk.value = 0
    dut.rst.value = 1
    dut.data_valid.value = 0
    dut.data_line_addr.value = 0
    dut.record_valid.value = 0
    dut.record_generation.value = 0
    dut.record_entry.value = 0
    dut.record_dtb.value = 0
    cocotb.start_soon(Clock(dut.clk, 80, unit="ns").start())
    for _ in range(2):
        await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0

    async def read_line(address):
        await FallingEdge(dut.clk)
        dut.data_valid.value = 1
        dut.data_line_addr.value = address
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.data_valid.value = 0
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.data_late.value) == 1
        return int(dut.data_late_line.value)

    assert await read_line(RECORD_LINE) & 0xFFFFFFFF == PENDING
    await FallingEdge(dut.clk)
    dut.record_valid.value = 1
    dut.record_generation.value = 7
    dut.record_entry.value = 0x8020_0000
    dut.record_dtb.value = 0x83FF_0000
    expected = ((0x83FF_0000 << 96) | (0x8020_0000 << 64) |
                (7 << 32) | VALID)
    assert await read_line(RECORD_LINE) == expected
    elf = Path.cwd() / "boot_dma_stub.elf"
    binary = Path.cwd() / "boot_dma_stub.bin"
    subprocess.run([
        "riscv64-unknown-elf-gcc", "-march=rv32ima_zicsr_zifencei",
        "-mabi=ilp32", "-mno-relax", "-nostdlib", "-nostartfiles",
        "-Wl,--build-id=none", "-Wl,-Ttext=0x80000000", "-o", str(elf),
        str(ROOT / "src/nand2linux/sw/firmware/boot_dma_start.S"),
    ], check=True, capture_output=True, timeout=10)
    subprocess.run([
        "riscv64-unknown-elf-objcopy", "-O", "binary",
        "--only-section=.text", str(elf), str(binary),
    ], check=True, capture_output=True, timeout=10)
    instructions = binary.read_bytes()
    assert len(instructions) == 60
    for index in range(4):
        row = instructions[16*index:16*(index+1)].ljust(16, b"\x00")
        assert await read_line(BASE_LINE + index) == int.from_bytes(row, "little")
