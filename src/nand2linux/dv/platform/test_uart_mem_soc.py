"""Common loader through the actual cached SoC, SDRAM pins and live VGA port."""
import zlib

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.platform.test_uart_mem_link import frame


@cocotb.test()
async def bench_load_live(dut):
    dut.clk.value = 0
    for name in ("rst dma_req_valid dma_req_write dma_req_address dma_req_data dma_req_mask "
                 "verified_release boot_record_valid boot_record_generation boot_record_entry "
                 "boot_record_dtb warm_request stall_engine_ready stall_producers_stopped "
                 "bench_rx_valid bench_rx_byte bench_tx_ready bench_tx_drained").split():
        getattr(dut, name).value = 0
    dut.boot_serial_rx.value = 1
    received = bytearray()
    retired = []
    cycles = 0

    async def tick(**values):
        nonlocal cycles
        cycles += 1
        assert cycles < 200000
        dut.clk.value = 0
        for name, value in values.items():
            getattr(dut, name).value = value
        await Timer(20, unit="ns")
        if dut.bench_tx_valid.value and dut.bench_tx_ready.value:
            received.append(int(dut.bench_tx_byte.value))
        if dut.retire_valid.value:
            retired.append((int(dut.retire_pc.value), int(dut.retire_instruction.value)))
        dut.clk.value = 1
        await Timer(20, unit="ns")

    async def exchange(command, address=0, payload=b"", length=None, status=0, byte_cycles=125):
        received.clear()
        for byte in frame(command, address, payload, length):
            await tick(bench_rx_valid=1, bench_rx_byte=byte)
            for _ in range(byte_cycles - 1):
                await tick(bench_rx_valid=0)
        for _ in range(50000):
            await tick()
            if len(received) >= 6:
                size = int.from_bytes(received[4:6], "little")
                if len(received) == 11 + size:
                    assert received[:4] == bytes((0x8a, 1, command | 128, 7))
                    assert received[6 + size] == status
                    assert int.from_bytes(received[-4:], "little") == zlib.crc32(received[1:-4])
                    return bytes(received[6:6 + size])
        raise AssertionError(f"command {command:#x} timed out: {received.hex()}")

    await tick(rst=1)
    for _ in range(5):
        await tick()
    await tick(rst=0, bench_tx_ready=1, bench_tx_drained=1)
    # Cold reset release crosses the fixture's two-flop synchronizer. The
    # original timing lost A8 under reset, then correctly claimed legacy RX
    # on the following 01 byte (f7875870 cold-link observations).
    for _ in range(2):
        await tick()
    identity = await exchange(1)
    assert int.from_bytes(identity[4:8], "little") == 0x206c326e
    await exchange(2)
    assert not retired, "cold bench Hold must precede any CPU execution"
    # Check a0/hart and a1/DTB before filling all 2400 visible text bytes.
    # Failed register checks park before any VGA write. The final arithmetic
    # loop remains observable while the host reads the screen without Hold.
    words = [
        0x00050463, 0x0000006f,             # beq a0,zero,+8; park
        0x83ff0eb7,                         # lui t4,0x83ff0
        0x01d58463, 0x0000006f,             # beq a1,t4,+8; park
        0x300012b7, 0x41414337, 0x14130313, # text base; word AAAA
        0x25800393,                         # 600 words
        0x0062a023, 0x00428293, 0xfff38393, 0xfe039ae3,
        0x80010eb7, 0x006ea023,             # dirty cached word at 0x80010000
        0x000ea303, 0x300012b7, 0x0062a023, # load it and mirror first text cell
        0x42424f37, 0x242f0f13, 0xffe316e3, # until mirrored word equals BBBB
        0x100eafaf,                         # lr.w t6,(t4)
        0x004ea283, 0xfe028ee3,             # wait for flag at reserved word+4
        0x19fea3af,                         # sc.w t2,t6,(t4), must fail after host write
        0x300012b7, 0x0072a223, 0x0000006f, # display SC result in second cell; park
    ]
    image = b"".join(word.to_bytes(4, "little") for word in words)
    # Deliberately exceed the one-outstanding-word contract. A rejected
    # partial load may write earlier words, but must not report success.
    await exchange(0x10, 0x80200000, image, status=10, byte_cycles=2)
    # Normal bytes model 2 Mbaud 8N1 at 25 MHz (125 cycles per byte).
    await exchange(0x10, 0x80200000, image)
    assert await exchange(0x11, 0x80200000, length=len(image)) == image
    before = int(dut.model_writes.value)
    await exchange(0x10, 0x80000ffc, b"12345678", status=5)
    assert int(dut.model_writes.value) == before
    await exchange(4, 0x80200000)
    await tick(bench_tx_drained=0)
    await exchange(3)
    for _ in range(30):
        await tick()
    assert not retired, "Release bytes accepted is not physical TX drain"
    await tick(bench_tx_drained=1)
    final_pc = 0x80200000 + 15 * 4
    for _ in range(50000):
        await tick()
        if retired and retired[-1][0] == final_pc:
            break
    else:
        raise AssertionError(f"guest never filled text; last retires {retired[-16:]}")
    assert retired[0][0] == 0x80000000, "bench boot must execute its ROM stub"
    before = len(retired)
    assert await exchange(0x11, 0x30001000, length=2400) == b"A" * 2400
    assert len(retired) > before + 100, "live screen read stopped the hart"
    # Ordinary Hold must flush the dirty cached word to SDRAM. A host update
    # followed by Release without Entry must resume this hart, invalidate its
    # stale cache copy, and become visible through its next load/VGA store.
    await exchange(2)
    assert await exchange(0x11, 0x80010000, length=4) == b"AAAA"
    await exchange(0x10, 0x80010000, b"BBBB\0\0\0\0")
    assert await exchange(0x11, 0x80010000, length=4) == b"BBBB"
    before = len(retired)
    await exchange(3)
    for _ in range(1000):
        await tick()
    assert len(retired) > before
    assert all(pc >= 0x80200000 for pc, _ in retired[before:]), "plain Release rebooted"
    assert await exchange(0x11, 0x30001000, length=4) == b"BBBB"
    assert any(pc == 0x80200000 + 22 * 4 for pc, _ in retired[before:]), "guest did not reach post-LR wait"
    await exchange(2)
    # Reads alone preserve the hart. The accepted overlapping host write
    # invalidates its reservation; releasing a flag lets the pending SC run.
    assert await exchange(0x11, 0x80010000, length=4) == b"BBBB"
    await exchange(0x10, 0x80010000, b"CCCC\x01\0\0\0")
    await exchange(3)
    for _ in range(1000):
        await tick()
    assert await exchange(0x11, 0x30001004, length=4) == b"\x01\0\0\0"
    await exchange(2)
    assert await exchange(0x11, 0x80010000, length=4) == b"CCCC", "stale SC overwrote host data"
    await exchange(3)
    assert not dut.dma_fault.value, "bench path must not masquerade as DMA admission"
    assert int(dut.model_refreshes.value) > 0
