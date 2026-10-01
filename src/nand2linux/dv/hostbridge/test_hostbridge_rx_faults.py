"""Injected framing error and 16550 RX overrun during an owned 2 Mbaud FRAME, seed 206.

The host drives the serial pin at exactly 500 ns per bit. Expected bytes, words and
counts come from this test's own stimulus; the only private signal is the
host-port write strobe, observed to prove that no memory write occurs.
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

from src.nand2linux.tools import n2l_hostbridge_client as hb

BIT_NS = 500                     # 2,000,000 baud 8N1
HOSTWIN_BASE = 0x2001_0000
UART_FIFO = 16
LSR_DR, LSR_OE = 0x01, 0x02
BUSY = 0x09


@cocotb.test()
async def rx_faults_during_frame(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 300_000, 206)
    dut.reset_i.value = 1
    dut.host_rx_i.value = 1
    dut.uart_wr_valid_i.value = 0
    dut.uart_rd_valid_i.value = 0
    dut.uart_word_idx_i.value = 0
    dut.uart_lanes_i.value = 0
    dut.uart_wdata_i.value = 0
    dut.mem_wr_valid_i.value = 0
    dut.mem_wr_index_i.value = 0
    dut.mem_wr_data_i.value = 0
    clock = cocotb.start_soon(Clock(dut.clk_i, 80, unit='ns').start(start_high=False))
    await ClockCycles(dut.clk_i, 4)
    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0

    cycles = 0
    host_writes = 0
    splitter = hb.Splitter(escaped=True, strict=True)

    async def observe():
        nonlocal cycles, host_writes
        while True:
            await RisingEdge(dut.clk_i)
            await Timer(1, unit='ns')
            cycles += 1
            assert cycles < 300_000, (cycles, splitter.responses)
            host_writes += int(dut.host_write_o.value)
            if int(dut.wire_tx_valid_o.value):
                splitter.feed(bytes((int(dut.wire_tx_byte_o.value),)))

    async def send_pin(data, *, bad_stop=False):
        # 8N1 frames back to back. A bad stop bit is held low for one bit time,
        # then the line idles two bit times so the next start edge is visible.
        for byte in data:
            bits = [0] + [(byte >> i) & 1 for i in range(8)] + [0 if bad_stop else 1]
            for bit in bits:
                dut.host_rx_i.value = bit
                await Timer(BIT_NS, unit='ns')
            if bad_stop:
                dut.host_rx_i.value = 1
                await Timer(2 * BIT_NS, unit='ns')

    async def write_uart(byte, lane, word=0):
        await FallingEdge(dut.clk_i)
        dut.uart_word_idx_i.value = word
        dut.uart_lanes_i.value = 1 << lane
        dut.uart_wdata_i.value = byte << (8 * lane)
        dut.uart_wr_valid_i.value = 1
        await FallingEdge(dut.clk_i)
        dut.uart_wr_valid_i.value = 0

    async def read_uart_word(word, lanes):
        await FallingEdge(dut.clk_i)
        dut.uart_word_idx_i.value = word
        dut.uart_lanes_i.value = lanes
        dut.uart_rd_valid_i.value = 1
        await RisingEdge(dut.clk_i)
        await Timer(1, unit='ns')
        value = int(dut.uart_rdata_o.value)
        await FallingEdge(dut.clk_i)
        dut.uart_rd_valid_i.value = 0
        return value

    async def read_uart(lane, word=0):
        return (await read_uart_word(word, 1 << lane) >> (8 * lane)) & 0xff

    async def diagnostics():
        word = await read_uart_word(2, 0xf)
        return word & 0xffff, word >> 16          # PHY frame errors, 16550 RX drops

    async def wait_for(predicate, bound, what):
        end = cycles + bound
        while cycles < end:
            if predicate():
                return
            await ClockCycles(dut.clk_i, 8)
        assert False, (f'bounded wait expired: {what}', cycles, splitter.responses)

    def response(seq):
        return next((r for r in splitter.responses if r.seq == seq), None)

    async def transact(packet, seq, bound=40_000):
        await send_pin(packet)
        await wait_for(lambda: response(seq) is not None, bound, f'seq {seq}')
        return response(seq)

    observer = cocotb.start_soon(observe())
    try:
        # Public 16550 setup: divisor 6, 8N1, FIFO enabled; the PHY follows it.
        await write_uart(0x83, 3)
        await write_uart(6, 0)
        await write_uart(0, 1)
        await write_uart(0x03, 3)
        await write_uart(0x01, 2)
        assert int(dut.divisor_o.value) == 6
        assert int(dut.char_clks_o.value) in (62, 63)
        assert await diagnostics() == (0, 0)

        image = [0x52000000 | ((i * 53) & 0xffffff) for i in range(600)]
        for i, word in enumerate(image):
            await FallingEdge(dut.clk_i)
            dut.mem_wr_index_i.value = i
            dut.mem_wr_data_i.value = word
            dut.mem_wr_valid_i.value = 1
            await FallingEdge(dut.clk_i)
            dut.mem_wr_valid_i.value = 0

        token_a, token_b, identity = 0xFA017001, 0xFA017002, 0x0F0E0D0C
        claim = await transact(hb.ping(1, token_a), 1)
        assert claim.ok and claim.data & (1 << 16) and int(dut.owned_o.value), claim

        await send_pin(hb.frame_request(2, identity))
        await wait_for(lambda: response(2) is not None, 20_000, 'first frame chunk')

        # Framing fault: an 0xA5 whose stop bit is low, immediately followed by a
        # valid WRITE. The PHY drops the faulted character, so the WRITE is a
        # clean candidate; an active frame answers it BUSY without a write.
        await send_pin(bytes((hb.REQ_SOF,)), bad_stop=True)
        busy = await transact(hb.request(hb.CMD['WRITE'], 3, address=HOSTWIN_BASE,
                                         data=0xDEADBEEF, byte_en=0xF), 3)
        assert (busy.status, busy.address, busy.burst) == (BUSY, HOSTWIN_BASE, 0), busy
        assert await diagnostics() == (1, 0)

        # RX overrun: the guest is not reading; 24 console characters overflow the
        # 16-byte 16550 FIFO while the frame streams. A refresh PING still works.
        flood = bytes(0x40 + i for i in range(UART_FIFO + 8))
        await send_pin(flood)
        refresh = await transact(hb.ping(4, token_a), 4)
        assert refresh.ok and refresh.data & (1 << 16), refresh
        assert await diagnostics() == (1, 8)
        assert not any(r.seq == 2 and r.status == hb.FRAME_DONE for r in splitter.responses), \
            'faults must land during the frame stream'

        # Bounded terminal outcome: all ten chunks and DONE, independent image oracle.
        await wait_for(lambda: any(r.seq == 2 and r.status == hb.FRAME_DONE
                                   for r in splitter.responses), 200_000, 'FRAME_DONE')
        chunks = [r for r in splitter.responses if r.seq == 2]
        assert len(chunks) == 11 and chunks[-1].status == hb.FRAME_DONE, chunks
        assert [r.address for r in chunks] == [hb.FRAME_BASE + 256 * i for i in range(10)] \
            + [hb.FRAME_BASE + 2400], chunks
        assert all(r.data == identity for r in chunks)
        assert [word for r in chunks[:-1] for word in r.payload] == image
        assert host_writes == 0

        # Clean console: exactly the first 16 flood bytes reached the guest, OE was
        # reported once and cleared, no bridge byte or faulted character leaked.
        lsr = await read_uart(1, word=1)
        assert lsr & (LSR_DR | LSR_OE) == LSR_DR | LSR_OE, hex(lsr)
        assert await read_uart(1, word=1) & LSR_OE == 0
        received = bytearray()
        while await read_uart(1, word=1) & LSR_DR:
            received.append(await read_uart(0))
        assert bytes(received) == flood[:UART_FIFO], received
        assert bytes(splitter.text) == b''
        after = b'post-fault\r\n'
        await send_pin(after)
        await ClockCycles(dut.clk_i, 200)
        received.clear()
        while await read_uart(1, word=1) & LSR_DR:
            received.append(await read_uart(0))
        assert bytes(received) == after, received
        guest = b'guest ok \xa5\x5a\r\n'
        for byte in guest:
            while not await read_uart(1, word=1) & 0x20:
                await ClockCycles(dut.clk_i, 8)
            await write_uart(byte, 0)
        await wait_for(lambda: len(splitter.text) == len(guest), 5_000, 'guest text')
        assert bytes(splitter.text) == guest

        # Re-claimable bridge: release, a new owner, then a checked read and write.
        released = await transact(hb.release(5, token_a), 5)
        assert released.ok and not int(dut.owned_o.value), released
        reclaim = await transact(hb.ping(6, token_b), 6)
        assert reclaim.ok and reclaim.data & (1 << 16) and int(dut.owned_o.value), reclaim
        burst = await transact(hb.read_burst(7, hb.FRAME_BASE, 16), 7)
        assert burst.ok and list(burst.payload) == image[:16], burst
        assert host_writes == 0
        wrote = await transact(hb.request(hb.CMD['WRITE'], 8, address=HOSTWIN_BASE,
                                          data=0xDEADBEEF, byte_en=0xF), 8)
        assert wrote.ok and host_writes == 1, (wrote, host_writes)
        readback = await transact(hb.read(9, HOSTWIN_BASE), 9)
        assert readback.ok and readback.data == 0xDEADBEEF, readback

        assert await diagnostics() == (1, 8)
        assert int(dut.mux_rx_dropped_o.value) == 0
        assert int(dut.mux_tx_dropped_o.value) == 0
        assert await read_uart_word(3, 0xf) == 0
        dut._log.info('rx faults seed=206 frame_errors=1 uart_rx_drops=8 frame_words=%d '
                      'host_writes=%d responses=%d cycles=%d',
                      len(image), host_writes, len(splitter.responses), cycles)
    finally:
        observer.cancel()
        clock.cancel()
