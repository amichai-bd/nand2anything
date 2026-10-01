"""Simulation-only runtime queue occupancy at exact-average 2 Mbaud, seed 205.

The byte oracle uses the public 16550 register port and host wire stream. The
occupancy probes only measure product registers; they never supply expected data.
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

from src.nand2linux.tools import n2l_hostbridge_client as hb


@cocotb.test()
async def exact_2m_runtime_occupancy(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 400_000, 205)
    dut.reset_i.value = 1
    dut.tx_hold_i.value = 0
    dut.wire_rx_valid_i.value = 0
    dut.wire_rx_byte_i.value = 0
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
    peaks = {'mux_rx': 0, 'mux_tx': 0, 'uart_rx': 0, 'uart_tx': 0}
    splitter = hb.Splitter(escaped=True, strict=True)
    raw_tx = bytearray()

    async def observe():
        nonlocal cycles
        while True:
            await RisingEdge(dut.clk_i)
            await Timer(1, unit='ns')
            cycles += 1
            assert cycles < 400_000, (cycles, peaks)
            for key, signal in (('mux_rx', dut.mux_rx_count_o),
                                ('mux_tx', dut.mux_tx_count_o),
                                ('uart_rx', dut.uart_rx_count_o),
                                ('uart_tx', dut.uart_tx_count_o)):
                peaks[key] = max(peaks[key], int(signal.value))
            if int(dut.wire_tx_valid_o.value):
                byte = int(dut.wire_tx_byte_o.value)
                raw_tx.append(byte)
                splitter.feed(bytes((byte,)))

    async def write_uart(byte, lane, word=0):
        await FallingEdge(dut.clk_i)
        dut.uart_word_idx_i.value = word
        dut.uart_lanes_i.value = 1 << lane
        dut.uart_wdata_i.value = byte << (8 * lane)
        dut.uart_wr_valid_i.value = 1
        await FallingEdge(dut.clk_i)
        dut.uart_wr_valid_i.value = 0

    async def read_uart(lane, word=0):
        await FallingEdge(dut.clk_i)
        dut.uart_word_idx_i.value = word
        dut.uart_lanes_i.value = 1 << lane
        dut.uart_rd_valid_i.value = 1
        await RisingEdge(dut.clk_i)
        await Timer(1, unit='ns')
        value = (int(dut.uart_rdata_o.value) >> (8 * lane)) & 0xff
        await FallingEdge(dut.clk_i)
        dut.uart_rd_valid_i.value = 0
        return value

    wire_char_index = 0

    async def send_wire(data):
        nonlocal wire_char_index
        # Host character starts alternate 62 and 63 clocks: 12.5 MHz / 6.25
        # clocks per bit / 10 bits per character = exact-average 2 Mbaud.
        for byte in data:
            await FallingEdge(dut.clk_i)
            dut.wire_rx_byte_i.value = byte
            dut.wire_rx_valid_i.value = 1
            await FallingEdge(dut.clk_i)
            dut.wire_rx_valid_i.value = 0
            await ClockCycles(dut.clk_i, (62 if wire_char_index % 2 == 0 else 63) - 1)
            wire_char_index += 1

    async def wait_for(predicate, bound):
        end = cycles + bound
        while cycles < end:
            if predicate():
                return
            await ClockCycles(dut.clk_i, 8)
        assert False, ('bounded wait expired', cycles, peaks, len(splitter.responses))

    observer = cocotb.start_soon(observe())
    try:
        # Public 16550 setup: divisor 6, 8N1, FIFO enabled. No hidden state
        # writes configure the UART or supply the byte oracle.
        await write_uart(0x83, 3)
        await write_uart(6, 0)
        await write_uart(0, 1)
        await write_uart(0x03, 3)
        await write_uart(0x01, 2)
        assert int(dut.divisor_o.value) == 6
        assert int(dut.char_clks_o.value) in (62, 63)

        image = [0x41000000 | ((i * 37) & 0xffffff) for i in range(600)]
        for i, word in enumerate(image):
            await FallingEdge(dut.clk_i)
            dut.mem_wr_index_i.value = i
            dut.mem_wr_data_i.value = word
            dut.mem_wr_valid_i.value = 1
            await FallingEdge(dut.clk_i)
            dut.mem_wr_valid_i.value = 0

        await send_wire(hb.ping(1, 0xC05E0005))
        await wait_for(lambda: any(r.seq == 1 for r in splitter.responses), 5_000)
        claim = next(r for r in splitter.responses if r.seq == 1)
        assert claim.ok and int(dut.owned_o.value), claim

        frame_identity = 0x1234ABCD
        await send_wire(hb.frame_request(2, frame_identity))
        host_console = bytes(32 + i % 95 for i in range(256))
        guest_console = bytes((31 + i * 29) & 0xff for i in range(256))
        received = bytearray()
        sent_host = 0
        sent_guest = 0

        async def guest_service():
            nonlocal sent_guest
            # First eight host console characters wait in the 16550 FIFO;
            # then this polled software model uses public LSR/RBR/THR only.
            # Private count probes are measurement outputs, not service inputs.
            while len(received) < len(host_console) or sent_guest < len(guest_console):
                lsr = await read_uart(1, word=1)
                if sent_host >= 8 and lsr & 0x01:
                    received.append(await read_uart(0))
                    assert received[-1] == host_console[len(received) - 1], len(received)
                elif sent_guest < len(guest_console) and lsr & 0x20:
                    for _ in range(min(8, len(guest_console) - sent_guest)):
                        await write_uart(guest_console[sent_guest], 0)
                        sent_guest += 1
                else:
                    await ClockCycles(dut.clk_i, 8)

        async def bounded_bridge_stall():
            # Delay an active response for eight character times while UART
            # TX continues feeding the mux; the byte oracle must still pass.
            await ClockCycles(dut.clk_i, 1_300)
            dut.tx_hold_i.value = 1
            await ClockCycles(dut.clk_i, 8 * 63)
            dut.tx_hold_i.value = 0

        service = cocotb.start_soon(guest_service())
        stall = cocotb.start_soon(bounded_bridge_stall())
        for i, byte in enumerate(host_console):
            await send_wire(bytes((byte,)))
            sent_host = i + 1
        await wait_for(lambda: len(received) == 256 and sent_guest == 256, 60_000)
        await wait_for(lambda: any(r.seq == 2 and r.status == hb.FRAME_DONE
                                   for r in splitter.responses), 230_000)
        await wait_for(lambda: len(splitter.text) == len(guest_console), 20_000)
        await service
        await stall

        chunks = [r for r in splitter.responses if r.seq == 2]
        assert len(splitter.responses) == 12, splitter.responses
        assert len(chunks) == 11 and chunks[-1].status == hb.FRAME_DONE, chunks
        assert chunks[-1].data == frame_identity and chunks[-1].address == hb.FRAME_BASE + 2400
        assert [word for r in chunks[:-1] for word in r.payload] == image
        assert bytes(received) == host_console
        assert bytes(splitter.text) == guest_console
        escaped = sum(byte in (hb.REQ_SOF, hb.RESP_SOF) for byte in guest_console)
        expected_wire_bytes = 16 + sum(16 + 4 * len(r.payload) + 2 for r in chunks[:-1]) \
            + 16 + len(guest_console) + escaped
        assert len(raw_tx) == expected_wire_bytes, (len(raw_tx), expected_wire_bytes)
        assert int(dut.mux_rx_dropped_o.value) == 0
        assert int(dut.mux_tx_dropped_o.value) == 0
        assert int(dut.uart_rx_dropped_o.value) == 0
        assert 8 <= peaks['uart_rx'] <= 16, peaks
        assert 1 <= peaks['uart_tx'] <= 16, peaks
        assert 8 <= peaks['mux_rx'] <= 64, peaks
        assert 8 <= peaks['mux_tx'] <= 1024, peaks
        dut._log.info('runtime occupancy seed=205 bytes host=%d guest=%d frame=%d '
                      'peaks mux_rx=%d/64 mux_tx=%d/1024 uart_rx=%d/16 uart_tx=%d/16 '
                      'drops mux_rx=0 mux_tx=0 uart_rx=0 cycles=%d',
                      len(received), len(splitter.text), len(image) * 4,
                      peaks['mux_rx'], peaks['mux_tx'], peaks['uart_rx'],
                      peaks['uart_tx'], cycles)
    finally:
        observer.cancel()
        clock.cancel()
