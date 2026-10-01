"""Composed DMA release, production ROM/OpenSBI, and board-rate UART pins."""

import hashlib
import os
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time
from src.nand2linux.dv.platform.linux_driver import host


FIRMWARE_SHA = "eac2c96b739e8d032789a759a316d3c3104359be5f50a8f23b1c825d944219d6"
DTB_SHA = "9527278e610c6cacdb414b16e7d3af6363b717add64baf875c3a7d18cc317a3a"
ROM_SHA = "c471c69a575aecf8166cc04403cb04ee57e0c994064393c0dc6e5304c2622a8c"


def checked(path, digest, size):
    data = path.read_bytes()
    assert len(data) == size and hashlib.sha256(data).hexdigest() == digest, path
    return data


async def receive_pin(dut, count):
    """Independent 8N1 wire decoder at the host's exact 2 Mbaud timebase."""
    result = []
    for _ in range(count):
        await FallingEdge(dut.serial_tx)
        await Timer(750, unit="ns")
        bits = []
        for bit in range(8):
            bits.append(int(dut.serial_tx.value))
            await Timer(500, unit="ns")
        assert int(dut.serial_tx.value) == 1, "TX stop bit"
        result.append(sum(value << bit for bit, value in enumerate(bits)))
    return bytes(result)


async def first_runtime_banner(dut):
    """Arm before CPU release; decode the first OpenSBI wire byte at 2 Mbaud."""
    await FallingEdge(dut.serial_tx)
    start_ns = int(get_sim_time(unit="ns"))
    assert int(dut.cpu_run.value) == 1, "pre-release UART activity"
    assert int(dut.boot_serial_tx.value) == 1, "boot PHY still owns TX"
    assert int(dut.runtime_serial_tx.value) == 0
    assert int(dut.runtime_bit_clks.value) == 6, "first runtime start used wrong divisor"

    async def rising_times():
        stamps = []
        for _ in range(3):
            await RisingEdge(dut.serial_tx)
            stamps.append(int(get_sim_time(unit="ns")) - start_ns)
        return stamps

    edges = cocotb.start_soon(rising_times())
    await Timer(250, unit="ns")
    assert int(dut.serial_tx.value) == 0, "first start bit did not hold"
    await Timer(500, unit="ns")
    bits = []
    for _ in range(8):
        bits.append(int(dut.serial_tx.value))
        await Timer(500, unit="ns")
    assert int(dut.serial_tx.value) == 1, "first stop bit"
    first = sum(value << bit for bit, value in enumerate(bits))
    assert first == 0x0d, f"first OpenSBI byte {first:#x}, expected CR"
    # The CR waveform rises at the first and third data bits and at STOP.
    # Its final edge distinguishes exact 500 ns bits from 480 ns/2.083 Mbaud.
    edge_times = await edges
    assert all(abs(actual - nominal) <= 80 for actual, nominal in
               zip(edge_times, (500, 1500, 4500), strict=True)), edge_times
    following = await receive_pin(dut, 2)
    assert following == b"\nO", following
    dut._log.info("first CPU-owned UART bytes=0d0a4f divisor=6 CR-rise-ns=%s", edge_times)
    return b"\r" + following


async def send_pin(dut, value):
    """Host 8N1 input; 500 ns/bit is independent of the RTL divisor."""
    await FallingEdge(dut.clk)
    for bit in (0, *(value >> index & 1 for index in range(8)), 1):
        dut.boot_serial_rx.value = bit
        await Timer(500, unit="ns")


async def uart_host(dut, offset, data=None):
    status, word = await host(dut, 0x10000000 + offset, data, mask=1)
    assert status == 1, (offset, status)
    return (word >> (8 * (offset & 3))) & 0xff


@cocotb.test()
async def boot_dma_rom_uart_composed(dut):
    assert (int(os.environ["DV_CLOCK_HZ"]), int(os.environ["DV_MAX_CYCLES"]),
            int(os.environ["DV_SEED"])) == (12_500_000, 12_000_000, 246)
    inputs = Path(os.environ["N2L_DMA_UART_IMAGES"])
    firmware = checked(inputs / "fw_jump.bin", FIRMWARE_SHA, 264680)
    dtb = checked(inputs / "nand2linux.dtb", DTB_SHA, 3180)
    checked(Path.cwd() / "n2l_boot_dma_rom_uart.hex", ROM_SHA, 8448)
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
    dut.host_cmd.value = 0
    dut.host_address.value = 0
    dut.host_data.value = 0
    dut.host_mask.value = 0
    clock = cocotb.start_soon(Clock(dut.clk, 80, unit="ns").start(start_high=False))
    cycles = 0

    async def step():
        nonlocal cycles
        await ClockCycles(dut.clk, 1)
        cycles += 1
        assert cycles < 12_000_000, "composed boot cycle bound"
        assert int(dut.dma_fault.value) == 0

    async def upload(base, data):
        for offset in range(0, len(data), 16):
            line = data[offset:offset + 16]
            mask = (1 << len(line)) - 1
            await FallingEdge(dut.clk)
            dut.dma_req_valid.value = 1
            dut.dma_req_write.value = 1
            dut.dma_req_address.value = base + offset
            dut.dma_req_data.value = int.from_bytes(line.ljust(16, b"\0"), "little")
            dut.dma_req_mask.value = mask
            await Timer(1, unit="ns")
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
        await upload(0x200000, firmware)
        await upload(0x3ff0000, dtb)
        await upload(0x400000, (0x0000006f).to_bytes(4, "little"))
        assert not int(dut.cpu_run.value)
        assert int(dut.runtime_tx_drained.value) == 1
        assert int(dut.runtime_serial_tx.value) == 1
        assert int(dut.serial_tx.value) == 1
        first_wire = cocotb.start_soon(first_runtime_banner(dut))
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
        saw_sbi = False
        for _ in range(9_000_000):
            await step()
            if int(dut.retire_valid.value):
                pc = int(dut.retire_pc.value)
                saw_rom |= pc == 0x80000000
                saw_sbi |= pc == 0x80200000
            if saw_rom and saw_sbi and int(dut.runtime_bit_clks.value) == 6:
                break
        else:
            raise AssertionError(f"ROM/OpenSBI setup stalled: rom={saw_rom} sbi={saw_sbi} pc={int(dut.retire_pc.value):#x} bitclks={int(dut.runtime_bit_clks.value)} reads={int(dut.model_reads.value)} writes={int(dut.model_writes.value)}")
        assert await first_wire == b"\r\nO"
        assert int(dut.model_writes.value) >= (len(firmware) + len(dtb)) // 16
        for _ in range(8_000_000):
            await step()
            if int(dut.retire_valid.value) and int(dut.retire_pc.value) == 0x80400000:
                break
        else:
            raise AssertionError(f"OpenSBI did not enter tiny kernel pc={int(dut.retire_pc.value):#x} cycles={cycles}")
        await ClockCycles(dut.clk, 3000)  # drain OpenSBI's final wire traffic
        assert int(dut.serial_tx.value) == 1
        assert int(dut.runtime_bit_clks.value) == 6
        tx = bytes(range(0x40, 0x50))
        wire = cocotb.start_soon(receive_pin(dut, len(tx)))
        for value in tx:
            await uart_host(dut, 0, value)
        assert await wire == tx, "back-to-back TX changed at the physical pin"

        # FIFO trigger 14 keeps the single final byte below RDA; the IRQ
        # must then arise from receive timeout and clear on the RBR pop.
        await uart_host(dut, 2, 0xc1)  # FIFO enable, clear, trigger 14
        await uart_host(dut, 1, 0x01)  # RX IRQ only
        rx = bytes(range(0x30, 0x40))
        for value in rx:
            await send_pin(dut, value)
        await send_pin(dut, 0x52)  # one past the 16-entry RX FIFO
        await ClockCycles(dut.clk, 20)
        assert await uart_host(dut, 5) & 0x02, "RX overflow was not reported"
        got = bytes([await uart_host(dut, 0) for _ in rx])
        assert got == rx, (got, rx)
        assert int(dut.runtime_uart_irq.value) == 0
        await send_pin(dut, 0x51)
        await ClockCycles(dut.clk, 280)
        assert int(dut.runtime_uart_irq.value) == 1, "receive timeout IRQ missing"
        assert await uart_host(dut, 2) & 0x0f == 0x0c, "IIR did not report RX timeout"
        assert await uart_host(dut, 0) == 0x51
        await ClockCycles(dut.clk, 4)
        assert int(dut.runtime_uart_irq.value) == 0

        duplex_tx = bytes(range(0x60, 0x68))
        duplex_rx = bytes(range(0x70, 0x78))
        wire_duplex = cocotb.start_soon(receive_pin(dut, len(duplex_tx)))

        async def incoming():
            for value in duplex_rx:
                await send_pin(dut, value)

        incoming_task = cocotb.start_soon(incoming())
        for value in duplex_tx:
            await uart_host(dut, 0, value)
        assert await wire_duplex == duplex_tx
        await incoming_task
        assert bytes([await uart_host(dut, 0) for _ in duplex_rx]) == duplex_rx
        assert int(dut.boot_rx_errors.value) == 0
        dut._log.info("composed ROM/OpenSBI exact-2M TX/RX/duplex/FIFO/timeout PASS cycles=%d", cycles)

        # A fresh cold epoch must reject an unexpected exact-2-Mbaud byte
        # before DMA release; the CPU may never retire in that failed epoch.
        await FallingEdge(dut.clk)
        dut.rst.value = 1
        dut.boot_record_valid.value = 0
        dut.boot_record_generation.value = 0
        await ClockCycles(dut.clk, 5)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        while not int(dut.sdram_initialized.value):
            await step()
        await FallingEdge(dut.clk)
        for index, bit in enumerate((0, *(0x58 >> index & 1 for index in range(8)), 1)):
            dut.boot_serial_rx.value = bit
            await ClockCycles(dut.clk, 7 if index % 4 == 3 else 6)
        dut.boot_serial_rx.value = 1
        for _ in range(100):
            await step()
            if int(dut.boot_link_fault.value):
                break
        assert int(dut.boot_link_fault.value) == 1
        assert int(dut.cpu_run.value) == 0 and int(dut.retire_valid.value) == 0
    finally:
        clock.cancel()
