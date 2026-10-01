"""UART host bridge unit contract (issue #161, hostbridge/DV.md).

Offline unit tests pin the codec (CRC, layouts, splitter); the cocotb test drives the public ports of
n2l_hostbridge_fixture (product mux + bridge around a bus-timed host port model):
console bytes interleave with packets without loss, a legacy stream containing 0xA5 reaches the console
unchanged, an owned board escapes its console 0xA5, a corrupt packet is silence plus console text, version
errors are answered and not acted on, the run-mode filter refuses everything but vga_text,
READ/READ_BURST return the exact image words with a valid payload CRC, retired keyboard packets return UNKNOWN_OPCODE, and the ownership token gates every op and lapses.
Scheduled execution: Verilator target n2l_hostbridge_contract, seed 161, 80 ns clock, 1ns/1ps.
"""
import unittest

from src.nand2linux.tools import n2l_hostbridge_client as hb

WINDOW = 0x3000_1000
WORDS = 1024
RETIRED_APPLICATION_INPUT = 0x20


def retired_input(seq: int, codes: bytes) -> bytes:
    """Adversarial retired keyboard packet: 1..4 scancode bytes, one lane each; the bridge must refuse it."""
    assert 1 <= len(codes) <= 4
    return hb.request(RETIRED_APPLICATION_INPUT, seq, data=int.from_bytes(codes.ljust(4, b'\0'), 'little'),
                      byte_en=(1 << len(codes)) - 1)


class CodecTests(unittest.TestCase):
    def test_crc_layout_and_splitter(self):
        self.assertEqual(hb.crc16(b'123456789'), 0x29B1)              # CRC-16/CCITT-FALSE check value
        pkt = hb.read(7, WINDOW + 8)
        self.assertEqual((len(pkt), pkt[0], pkt[1], pkt[2], pkt[3]), (16, 0xA5, 1, 0x00, 7))
        self.assertEqual(int.from_bytes(pkt[4:8], 'little'), WINDOW + 8)
        self.assertEqual(int.from_bytes(pkt[14:16], 'big'), hb.crc16(pkt[:14]))
        resp = bytes([0x5A, 1, 0, 7]) + (WINDOW + 8).to_bytes(4, 'little') + (0x11223344).to_bytes(4, 'little') + bytes([0xF, 0])
        resp += hb.crc16(resp).to_bytes(2, 'big')
        s = hb.Splitter()
        s.feed(b'ab' + bytes([0xA5, 0xA5]) + resp + b'c' + bytes([0xA5, 0x5A]) + b'd')
        self.assertEqual(bytes(s.text), b'ab\xa5cZd')   # A5 xx -> xx while escaped
        self.assertEqual((s.responses[0].ok, s.responses[0].data), (True, 0x11223344))
        with self.assertRaises(ValueError):
            hb.parse_response(resp[:-1] + bytes([resp[-1] ^ 1]))
        retired = retired_input(1, b'\x1c\xf0\x1c')
        self.assertEqual((retired[2], int.from_bytes(retired[8:12], 'little'), retired[12]), (0x20, 0x1cf01c, 0b0111))
        self.assertFalse(hasattr(hb, 'scancodes'))                     # no product keyboard encoder remains
        self.assertEqual(hb.request(hb.CMD['PING'], 0, data=1)[0], 0xA5)


try:
    import cocotb
    from cocotb.clock import Clock
    from cocotb.triggers import RisingEdge, Timer
except ImportError:  # unit tests run without cocotb
    cocotb = None

if cocotb is not None:
    class Driver:
        def __init__(self, dut):
            self.dut = dut
            self.wire = hb.Splitter(escaped=True)
            self.console_in = bytearray()     # bytes the 16550 received
            self.raw = bytearray()            # every byte the wire carried board -> host
            self.host_completions = []        # public host-port DONE cycles
            self.cycles = 0
            self.cc = 1                       # clocks per character (char_clks_o): scales every wait

        async def start(self):
            d = self.dut
            d.wire_rx_valid_i.value = 0; d.wire_rx_byte_i.value = 0
            d.con_tx_valid_i.value = 0; d.con_tx_byte_i.value = 0
            d.mem_wr_valid_i.value = 0; d.mem_wr_index_i.value = 0; d.mem_wr_data_i.value = 0
            d.tx_hold_i.value = 0; d.mem_error_i.value = 0
            d.reset_i.value = 1
            cocotb.start_soon(Clock(d.clk_i, 80, unit='ns').start())
            for _ in range(4):
                await RisingEdge(d.clk_i)
            d.reset_i.value = 0
            await RisingEdge(d.clk_i)
            self.cc = max(1, int(d.char_clks_o.value))
            cocotb.start_soon(self.observe())

        async def observe(self):
            d = self.dut
            while True:
                await RisingEdge(d.clk_i)
                await Timer(1, unit='ns')
                self.cycles += 1
                if int(d.host_status_o.value) == 1:  # HOST_MEM_STATUS_DONE
                    self.host_completions.append(self.cycles)
                if int(d.wire_tx_valid_o.value):
                    self.raw.append(int(d.wire_tx_byte_o.value))
                    self.wire.feed(bytes([int(d.wire_tx_byte_o.value)]))
                if int(d.con_rx_valid_o.value):
                    self.console_in.append(int(d.con_rx_byte_o.value))

        async def tick(self, n=1):
            for _ in range(n):
                await RisingEdge(self.dut.clk_i)

        async def chars(self, n):
            """Wait n character times (n clocks in FAST, n * char_clks paced)."""
            await self.tick(n * self.cc)

        async def send_wire(self, data: bytes, gap=None):
            """Bytes as the PHY delivers them: one per character time unless `gap` says otherwise."""
            d = self.dut
            gap = self.cc if gap is None else gap
            for byte in data:
                d.wire_rx_valid_i.value = 1; d.wire_rx_byte_i.value = byte
                await RisingEdge(d.clk_i)
                d.wire_rx_valid_i.value = 0
                if gap > 1:
                    await self.tick(gap - 1)

        async def send_console(self, data: bytes):
            d = self.dut
            for byte in data:
                d.con_tx_valid_i.value = 1; d.con_tx_byte_i.value = byte
                await RisingEdge(d.clk_i)
                d.con_tx_valid_i.value = 0

        async def preload(self, words):
            d = self.dut
            for i, w in enumerate(words):
                d.mem_wr_valid_i.value = 1; d.mem_wr_index_i.value = i; d.mem_wr_data_i.value = w
                await RisingEdge(d.clk_i)
            d.mem_wr_valid_i.value = 0

        async def transact(self, pkt: bytes, settle=400):
            before = len(self.wire.responses)
            await self.send_wire(pkt)
            for _ in range(settle * self.cc):
                await RisingEdge(self.dut.clk_i)
                if len(self.wire.responses) > before:
                    break
            await self.chars(4)
            assert len(self.wire.responses) == before + 1, f'no response to {pkt.hex()} within {settle} chars'
            return self.wire.responses[-1]

    @cocotb.test()
    async def hostbridge_contract(dut):
        drv = Driver(dut)
        await drv.start()
        image = [(0x0700_0000 | (0x20 + (i % 95)) | ((i * 7) & 0xFF) << 16) & 0xFFFFFFFF for i in range(WORDS)]
        await drv.preload(image)

        # 1. Plain console traffic both ways before any claim: no escape, nothing lost
        await drv.send_wire(b'ls\r')
        await drv.send_console(b'# hello\r\n')
        await drv.chars(40)
        assert bytes(drv.console_in) == b'ls\r', drv.console_in
        assert bytes(drv.wire.text) == b'# hello\r\n', drv.wire.text
        # A legacy stream may contain 0xA5: the held candidate is returned to the console unchanged after
        # the timeout (nothing forms a valid packet); unowned TX 0xA5 leaves unescaped
        drv.wire.escaped = False
        await drv.send_wire(bytes([0xA5, 0xA5, 0x31, 0x32]))
        await drv.send_console(bytes([0xA5]))
        await drv.chars(64 * 2 + 40)
        assert bytes(drv.console_in[-4:]) == bytes([0xA5, 0xA5, 0x31, 0x32]) and drv.wire.text[-1] == 0xA5, drv.console_in
        drv.wire.escaped = True

        # 2. Ownership: READ before a claim is BUSY; PING claims; another token is BUSY; refresh is OK
        r = await drv.transact(hb.read(1, WINDOW))
        assert r.status_name == 'BUSY' and r.seq == 1, r
        r = await drv.transact(hb.ping(2, 0xC0FFEE01))
        assert r.ok and r.data & 0x10000 and (r.data & 0xFF) == hb.VERSION and int(dut.owned_o.value) == 1, r
        assert int(dut.token_o.value) == 0xC0FFEE01
        r = await drv.transact(hb.ping(3, 0xBAD0BAD0))
        assert r.status_name == 'BUSY' and r.data & 0x20000, r
        r = await drv.transact(hb.ping(4, 0xC0FFEE01))
        assert r.ok, r

        # 3. Owned console TX escapes both 0xA5 and 0x5A as 0xA5 <byte>; the splitter drops the prefix
        raw = len(drv.raw)
        await drv.send_console(b'A' + bytes([0xA5]) + b'Z' + b'B')
        await drv.chars(20)
        assert bytes(drv.wire.text[-4:]) == b'A\xa5ZB', drv.wire.text
        assert bytes(drv.raw[raw:]) == b'A\xa5\xa5\xa5ZB', drv.raw[raw:]

        # 4. READ: exact words, alignment, filter, byte enables
        r = await drv.transact(hb.read(5, WINDOW + 4 * 17))
        assert r.ok and r.data == image[17] and r.address == WINDOW + 68, r
        r = await drv.transact(hb.read(6, WINDOW + 2))
        assert r.status_name == 'MISALIGNED_ADDR', r
        r = await drv.transact(hb.read(7, WINDOW + 4096))
        assert r.status_name == 'DECODE_MISS', r
        r = await drv.transact(hb.read(8, 0x8000_0000))
        assert r.status_name == 'DECODE_MISS', r
        r = await drv.transact(hb.request(hb.CMD['READ'], 9, address=WINDOW, byte_en=0x3))
        assert r.status_name == 'ILLEGAL_BYTE_EN', r
        r = await drv.transact(hb.request(hb.CMD['WRITE'], 10, address=WINDOW, data=1, byte_en=0xF))
        assert r.status_name == 'READ_ONLY_WRITE', r                                  # VGA text is read-only to the host
        r = await drv.transact(hb.request(hb.CMD['HALT'], 11))
        assert r.status_name == 'DECODE_MISS', r
        r = await drv.transact(hb.request(0x55, 12))
        assert r.status_name == 'UNKNOWN_OPCODE', r

        # 4b. Shared window and mailbox (#167): WRITE lands (lanes honoured), READ/READ_BURST return it, the
        #     VGA text memory and RAM refuse writes, the mailbox commit raises the interrupt
        HOSTWIN, MAILBOX = 0x2001_0000, 0x2000_0200
        r = await drv.transact(hb.request(hb.CMD['WRITE'], 40, address=HOSTWIN + 8, data=0xCAFEBABE, byte_en=0xF))
        assert r.ok and r.data == 0xCAFEBABE and r.address == HOSTWIN + 8, r
        r = await drv.transact(hb.read(41, HOSTWIN + 8))
        assert r.ok and r.data == 0xCAFEBABE, r
        r = await drv.transact(hb.request(hb.CMD['WRITE'], 42, address=HOSTWIN + 8, data=0x00001234, byte_en=0x3))
        assert r.ok, r
        r = await drv.transact(hb.read(43, HOSTWIN + 8))
        assert r.ok and r.data == 0xCAFE1234, r
        for i, word in enumerate((0x11111111, 0x22222222, 0x33333333, 0x44444444)):
            r = await drv.transact(hb.request(hb.CMD['WRITE'], 44 + i, address=HOSTWIN + 0xFFF0 + 4 * i, data=word, byte_en=0xF))
            assert r.ok, r
        r = await drv.transact(hb.read_burst(48, HOSTWIN + 0xFFF0, 4))
        assert r.ok and list(r.payload) == [0x11111111, 0x22222222, 0x33333333, 0x44444444], r
        r = await drv.transact(hb.read_burst(49, HOSTWIN + 0xFFF8, 4))            # runs off the window end
        assert r.status_name == 'DECODE_MISS', r
        r = await drv.transact(hb.request(hb.CMD['WRITE'], 50, address=WINDOW, data=1, byte_en=0xF))
        assert r.status_name == 'READ_ONLY_WRITE', r
        r = await drv.transact(hb.request(hb.CMD['WRITE'], 51, address=0x8000_0000, data=1, byte_en=0xF))
        assert r.status_name == 'READ_ONLY_WRITE', r
        r = await drv.transact(hb.request(hb.CMD['WRITE'], 52, address=HOSTWIN, data=1, byte_en=0x0))
        assert r.status_name == 'ILLEGAL_BYTE_EN', r
        r = await drv.transact(hb.request(hb.CMD['WRITE'], 53, address=HOSTWIN + 2, data=1, byte_en=0xF))
        assert r.status_name == 'MISALIGNED_ADDR', r
        assert int(dut.mailbox_irq_o.value) == 0
        r = await drv.transact(hb.read(54, MAILBOX))
        assert r.ok and r.data == 0x4D420100, r                                     # CAPABILITY
        for off, word in ((0x10, 0x100), (0x14, 0xFFF0), (0x20, 0x6C6C6568), (0x40, 0xDEADBEEF)):
            r = await drv.transact(hb.request(hb.CMD['WRITE'], 55, address=MAILBOX + off, data=word, byte_en=0xF))
            assert r.ok, r
        r = await drv.transact(hb.request(hb.CMD['WRITE'], 56, address=MAILBOX + 8, data=1, byte_en=0xF))   # SEQ: commit
        assert r.ok and int(dut.mailbox_irq_o.value) == 1, r
        r = await drv.transact(hb.read_burst(57, MAILBOX, 6))
        assert r.ok and list(r.payload) == [0x4D420100, 1, 1, 0, 0x100, 0xFFF0], r  # CAPABILITY STATUS SEQ ACK SIZE OFFSET
        r = await drv.transact(hb.read(58, MAILBOX + 0x20))
        assert r.ok and r.data == 0x6C6C6568, r
        r = await drv.transact(hb.read(59, MAILBOX + 0x40))
        assert r.ok and r.data == 0xDEADBEEF, r

        # 5. A corrupt packet is silence on the bridge and console text (all 16 bytes, in order); a wrong
        #    version with a valid CRC is answered; the owner never changes
        bad = bytearray(hb.read(13, WINDOW)); bad[9] ^= 0x40
        before, con_before = len(drv.wire.responses), len(drv.console_in)
        await drv.send_wire(bytes(bad))
        await drv.chars(60)
        assert len(drv.wire.responses) == before and bytes(drv.console_in[con_before:]) == bytes(bad), drv.console_in[con_before:]
        assert int(dut.owned_o.value) == 1
        r = await drv.transact(hb.request(hb.CMD['PING'], 14, data=0x1234, version=2))
        assert r.status_name == 'UNSUPPORTED_VERSION' and int(dut.token_o.value) == 0xC0FFEE01, r

        # 6. READ_BURST of 16 words with console bytes interleaved: payload exact, console text intact and after
        marker = len(drv.wire.text)
        before = len(drv.wire.responses)
        await drv.send_wire(hb.read_burst(15, WINDOW + 4 * 100, 16))
        await drv.send_console(b'interleaved\n')
        for _ in range(600 * drv.cc):
            await RisingEdge(dut.clk_i)
            if len(drv.wire.responses) > before:
                break
        await drv.chars(40)
        r = drv.wire.responses[-1]
        assert r.ok and r.burst == 16 and list(r.payload) == image[100:116], r
        assert bytes(drv.wire.text[marker:]) == b'interleaved\n', drv.wire.text[marker:]
        r = await drv.transact(hb.read_burst(16, WINDOW + 4096 - 32, 9))
        assert r.status_name == 'DECODE_MISS', r
        r = await drv.transact(hb.read_burst(17, WINDOW, 17))
        assert r.status_name == 'MALFORMED', r

        # 7. Retired UART keyboard opcode rejects all byte-enable shapes.
        for lanes in (1, 3, 7, 15, 5):
            r = await drv.transact(hb.request(0x20, 18, data=0x1cf01c, byte_en=lanes))
            assert r.status_name == 'UNKNOWN_OPCODE' and r.data == 0, r

        # 8. Incomplete packet (timeout): its 9 bytes reach the console, then traffic keeps flowing
        partial = hb.read(20, WINDOW)[:9]
        con_before = len(drv.console_in)
        await drv.send_wire(partial)
        await drv.chars(64 * 2 + 40)
        assert bytes(drv.console_in[con_before:]) == partial, drv.console_in[con_before:]
        await drv.send_wire(b'x')
        await drv.chars(10)
        assert drv.console_in[-1] == ord('x'), drv.console_in
        # Console text back to back with a valid packet, no gaps: the text queued before the packet is
        # still draining when the packet completes; the packet leaves the queue unseen and only the text
        # reaches the console, in order (gated queue, hostbridge/HAS.md "Receive side")
        con_before, before = len(drv.console_in), len(drv.wire.responses)
        await drv.send_wire(b'ab' + hb.ping(24, 0xC0FFEE01) + b'cd', gap=1)
        await drv.chars(40)
        assert bytes(drv.console_in[con_before:]) == b'abcd', drv.console_in[con_before:]
        assert len(drv.wire.responses) == before + 1 and drv.wire.responses[-1].seq == 24
        assert int(dut.con_rx_dropped_o.value) == 0

        # 9. Release and lease expiry; a foreign PING (claim attempt or data 0) neither refreshes the
        #    lease nor releases the token, and reports [17] (owned by another host)
        r = await drv.transact(hb.release(21, 0xC0FFEE01))
        assert r.ok and int(dut.owned_o.value) == 0, r
        r = await drv.transact(hb.ping(22, 0x00000042))
        assert r.ok and int(dut.owned_o.value) == 1
        await drv.tick(2000)
        r = await drv.transact(hb.ping(25, 0xBAD0BAD0))
        assert r.status_name == 'BUSY' and r.data & 0x20000 and int(dut.token_o.value) == 0x42, r
        r = await drv.transact(hb.request(hb.CMD['PING'], 26, address=0xBAD0BAD0, data=0))
        assert r.ok and r.data & 0x20000 and not r.data & 0x10000 and int(dut.owned_o.value) == 1, r
        await drv.tick(2400)                       # 4400 clocks since the owner's last packet > TOKEN_TIMEOUT_CYCLES
        assert int(dut.owned_o.value) == 0, 'lease did not lapse (a foreign PING refreshed it)'
        r = await drv.transact(hb.read(23, WINDOW))
        assert r.status_name == 'BUSY', r
        assert int(dut.con_tx_dropped_o.value) == 0

        # 10. Queue rate margin and no stall: a host one clock per byte faster than nominal loses nothing;
        #     a burst far faster than the drain fills the 64-entry queue, drops are counted, the delivered
        #     prefix is exact and the queue keeps draining afterwards
        stream = bytes((0x30 + (i % 10)) for i in range(160))
        con_before = len(drv.console_in)
        await drv.send_wire(stream, gap=max(1, drv.cc - 1))
        await drv.chars(80)
        assert bytes(drv.console_in[con_before:]) == stream, (len(drv.console_in) - con_before, 'bytes delivered of 160')
        assert int(dut.con_rx_dropped_o.value) == 0
        burst = bytes((0x41 + (i % 26)) for i in range(80))
        con_before = len(drv.console_in)
        await drv.send_wire(burst, gap=1)
        await drv.chars(100)
        got = bytes(drv.console_in[con_before:])
        it = iter(burst)
        assert 64 <= len(got) <= 80 and all(any(b == x for x in it) for b in got), (len(got), got)   # in-order subsequence
        assert int(dut.con_rx_dropped_o.value) == 80 - len(got), (int(dut.con_rx_dropped_o.value), len(got))
        await drv.send_wire(b'q')
        await drv.chars(10)
        assert drv.console_in[-1] == ord('q'), 'queue stalled'

        # 11. A response block never splits an escape: owned Zs with a PING arriving while they leave
        r = await drv.transact(hb.ping(27, 0x00000042))
        assert r.ok and int(dut.owned_o.value) == 1
        marker, before = len(drv.wire.text), len(drv.wire.responses)
        await drv.send_console(b'ZZZZZZZZ')
        await drv.send_wire(hb.ping(28, 0x00000042))
        await drv.chars(80)
        assert bytes(drv.wire.text[marker:]) == b'ZZZZZZZZ', drv.wire.text[marker:]
        assert len(drv.wire.responses) == before + 1 and drv.wire.responses[-1].seq == 28, drv.wire.responses[-1:]
        assert int(dut.con_tx_dropped_o.value) == 0
        # Negotiated bulk blocks use one small staging buffer; payload never reaches console.
        shared = 0x20010000
        for size in (16, 256, 1024):
            data = bytes((i*37 + size) % 256 for i in range(size))
            for offset in range(0, size, 256):
                part = data[offset:offset+256]
                assert (await drv.transact(hb.ping(40, 0x42))).data & hb.BULK_CAPABILITY
                ready = await drv.transact(hb.write_burst_header(41, shared+offset, len(part)//4))
                assert ready.status_name == 'BULK_READY' and not ready.burst, ready
                before = len(drv.console_in)
                done = await drv.transact(hb.burst_payload(part))
                assert done.ok and done.seq == 41 and not done.burst, done
                assert len(drv.console_in) == before
                assert (await drv.transact(hb.ping(42, 0x42))).ok
                got = await drv.transact(hb.request(hb.CMD['READ_BURST'], 43,
                    address=shared+offset, byte_en=15, burst=len(part)//4, version=2), settle=600)
                assert got.ok and b''.join(w.to_bytes(4, 'little') for w in got.payload) == part, got
        # Last aligned word and crossing/zero/65-word rejection, no payload sent on refusal.
        for address, words, status in ((shared+65532, 1, 'BULK_READY'),
                (shared+65532, 2, 'READ_ONLY_WRITE'), (shared+2, 1, 'MISALIGNED_ADDR'),
                (0x80000000, 1, 'READ_ONLY_WRITE'), (shared, 0, 'MALFORMED'),
                (shared, 65, 'MALFORMED')):
            dut.reset_i.value = 1; await drv.tick(4); dut.reset_i.value = 0; await drv.tick(4)
            assert (await drv.transact(hb.ping(44, 0x42))).ok
            reply = await drv.transact(hb.request(hb.CMD['WRITE_BURST'], 45,
                address=address, byte_en=15, burst=words, version=2))
            assert reply.status_name == status, reply
            if status == 'BULK_READY': assert (await drv.transact(hb.burst_payload(b'abcd'))).ok
            else:
                assert (await drv.transact(hb.ping(46, 0x42))).ok
                before = len(drv.console_in)
                await drv.send_wire(b'ok\n'); await drv.chars(10)
                assert bytes(drv.console_in[before:]) == b'ok\n'
        # A second valid header during execution cannot redirect the admitted write.
        dut.reset_i.value = 1; await drv.tick(4); dut.reset_i.value = 0; await drv.tick(4)
        assert (await drv.transact(hb.ping(60, 0x42))).ok
        assert (await drv.transact(hb.request(hb.CMD['WRITE'],61,address=shared+1024,data=0x12345678,byte_en=15))).ok
        assert (await drv.transact(hb.write_burst_header(62,shared,64))).status_name == 'BULK_READY'
        responses_before = len(drv.wire.responses)
        completions_before = len(drv.host_completions)
        await drv.send_wire(hb.burst_payload(bytes(range(256))))
        payload_done = drv.cycles
        await drv.send_wire(hb.request(hb.CMD['WRITE'],63,address=shared+1024,data=0xbadbad00,byte_en=15),gap=1)
        await drv.chars(40)
        dut._log.info('BULK_CONCURRENT early elapsed=%d host_done=%d responses=%d',
                      drv.cycles-payload_done, len(drv.host_completions)-completions_before,
                      len(drv.wire.responses)-responses_before)
        # FAST's 40 character times are only 40 clocks: fewer than the 128
        # ISSUE/WAIT clocks for 64 words, before response serialization. Wait
        # for the response under the same finite bound as Driver.transact.
        deadline = payload_done + 400*drv.cc
        while len(drv.wire.responses) == responses_before and drv.cycles < deadline:
            await drv.tick()
            await Timer(2, unit='ns')  # observe() samples public ports at +1ns
        await drv.chars(4)
        assert len(drv.wire.responses) == responses_before+1, 'bulk completion missing or extra response'
        assert all(r.seq != 63 for r in drv.wire.responses[responses_before:]), 'conflicting header executed'
        assert len(drv.host_completions) == completions_before+64, 'wrong number of memory completions'
        assert drv.wire.responses[-1].seq==62 and drv.wire.responses[-1].ok
        dut._log.info('BULK_CONCURRENT complete elapsed=%d last_host_done=%d host_done=%d',
                      drv.cycles-payload_done, drv.host_completions[-1]-payload_done,
                      len(drv.host_completions)-completions_before)
        assert (await drv.transact(hb.ping(64,0x42))).ok
        assert (await drv.transact(hb.read(65,shared+1024))).data==0x12345678
        # CRC corruption is write-free and reset-only quarantine survives token expiry.
        dut.reset_i.value = 1; await drv.tick(4); dut.reset_i.value = 0; await drv.tick(4)
        assert (await drv.transact(hb.ping(46, 0x42))).ok
        assert (await drv.transact(hb.request(hb.CMD['WRITE'],66,address=shared,data=0xcafef00d,byte_en=15))).ok
        assert (await drv.transact(hb.write_burst_header(47, shared, 4))).status_name == 'BULK_READY'
        before = len(drv.console_in)
        bad = hb.burst_payload(b'echo UNSAFE!\nxxx')
        reply = await drv.transact(bad[:-1]+bytes([bad[-1]^1]))
        assert reply.status_name == 'CRC_ERROR'
        await drv.tick(9000)
        await drv.send_wire(b'late payload\n'+hb.ping(48, 0x42))
        await drv.chars(80)
        assert len(drv.console_in) == before
        # Truncated payload: no ACK success, no writes, no shell bytes even after reset-less release.
        dut.reset_i.value = 1; await drv.tick(4); dut.reset_i.value = 0; await drv.tick(4)
        assert (await drv.transact(hb.ping(49, 0x42))).ok
        assert (await drv.transact(hb.read(67,shared))).data==0xcafef00d
        assert (await drv.transact(hb.write_burst_header(50, shared, 64))).status_name == 'BULK_READY'
        before = len(drv.console_in)
        await drv.send_wire(b'abc')
        await drv.tick(8300)
        await drv.send_wire(b'late\n'+hb.release(51, 0x42))
        await drv.chars(80)
        assert len(drv.console_in) == before
        await frame_contract(drv, image)
        dut._log.info('HOSTBRIDGE_CONTRACT PASS char_clks=%d responses=%d cycles=%d', drv.cc, len(drv.wire.responses), drv.cycles)

    async def frame_contract(drv, image):
        """Independent frame oracle: known memory words, literal wire constants, bounded waits."""
        dut = drv.dut
        token, identity, frame_seq = 0x42, 0x12345678, 100

        async def reset_claim():
            dut.reset_i.value = 1; dut.tx_hold_i.value = 0
            dut.mem_error_i.value = 0
            await drv.tick(4); dut.reset_i.value = 0; await drv.tick(4)
            reply = await drv.transact(hb.ping(99, token))
            assert reply.ok and reply.data & (1 << 19), reply

        def frame(**kwargs):
            fields = dict(address=WINDOW, data=identity, byte_en=15, version=2)
            fields.update(kwargs)
            return hb.request(4, frame_seq, **fields)

        def cancel(seq=110, **kwargs):
            fields = dict(address=WINDOW, data=identity, version=2)
            fields.update(kwargs)
            return hb.request(5, seq, **fields)

        async def wait_for(predicate, chars=4500):
            deadline = drv.cycles + chars * drv.cc
            while drv.cycles < deadline:
                await drv.tick(); await Timer(2, unit='ns')
                if predicate(): return
            assert False, f'frame wait expired at cycle {drv.cycles}'

        async def begin(at_byte=4):
            before, raw = len(drv.wire.responses), len(drv.raw)
            await drv.send_wire(frame())
            await wait_for(lambda: len(drv.raw) >= raw + at_byte, 500)
            return before

        def rows(before):
            return [r for r in drv.wire.responses[before:] if r.seq == frame_seq]

        async def terminal(before, status):
            await wait_for(lambda: any(r.status != 0 for r in rows(before)))
            found = rows(before)
            r = found[-1]
            assert r.status == status and r.data == identity and r.byte_en == 15 and r.burst == 0, found
            assert r.address == WINDOW + sum(x.burst * 4 for x in found[:-1]), found
            await drv.chars(4)
            return found

        async def auxiliary(packet, status):
            before = len(drv.wire.responses)
            await drv.send_wire(packet)
            await wait_for(lambda: any(r.seq == packet[3] for r in drv.wire.responses[before:]), 600)
            found = [r for r in drv.wire.responses[before:] if r.seq == packet[3]]
            assert len(found) == 1 and found[0].status == status and found[0].burst == 0, found
            if packet[2] == 5:
                r = found[0]
                assert (r.address, r.data, r.byte_en) == (int.from_bytes(packet[4:8], 'little'), int.from_bytes(packet[8:12], 'little'), packet[12]), r

        await reset_claim()
        # Admission validation never reads memory or starts a partial stream.
        for packet, status in ((frame(version=1), 2), (frame(address=WINDOW+4), 5),
                (frame(data=0), 1), (frame(byte_en=3), 1), (frame(burst=1), 1), (cancel(), 1)):
            count = len(drv.host_completions)
            reply = await drv.transact(packet)
            assert reply.status == status and not reply.burst, reply
            assert len(drv.host_completions) == count
        async def sustained_input(*, stop_after=None):
            # Model a permanently nonempty host key queue, consuming exactly one
            # protocol credit: refill immediately after each ACK, never pipeline.
            await reset_claim()
            console_at = len(drv.console_in)
            started = drv.cycles
            before = await begin()
            acknowledgments = []
            limit = 10 if stop_after is None else stop_after
            for i in range(limit):
                seq = 160 + i
                code = (0x1c, 0x32, 0x21, 0x23)[i % 4]  # a/b/c/d make+break
                codes = bytes((code, 0xf0, code))
                packet = retired_input(seq, codes)
                await drv.send_wire(packet)
                # Retired commands receive explicit rejection; frame still progresses.
                await wait_for(lambda: any(r.seq == seq for r in drv.wire.responses[before:]), 600)
                replies = [r for r in drv.wire.responses[before:] if r.seq == seq]
                assert len(replies) == 1, ('duplicate input ACK', seq, replies)
                r = replies[0]
                assert (r.status, r.address, r.data, r.byte_en, r.burst, r.payload) == (3, 0, 0, 7, 0, ()), r
                acknowledgments.append(seq)

            if stop_after is None:
                found = await terminal(before, 13)
                assert [r.burst for r in found] == [64]*9+[24, 0], found
                assert [w for r in found[:-1] for w in r.payload] == image[:600]
                # Every nonfinal chunk admits its waiting key before the next
                # chunk. The final pending key is ACKed after the single DONE.
                expected_order = [seq for i in range(9) for seq in (frame_seq, 160+i)]
                expected_order += [frame_seq, frame_seq, 169]
            else:
                # Stop admission after ACK3 frees the credit; unsent host keys
                # are never submitted. Cancellation must not wait for the rest.
                await auxiliary(cancel(180), 0)
                found = await terminal(before, 14)
                assert len(found) == stop_after + 2, found
                assert [w for r in found[:-1] for w in r.payload] == image[:64*(stop_after+1)]
                expected_order = [seq for i in range(stop_after) for seq in (frame_seq, 160+i)]
                expected_order += [frame_seq, 180, frame_seq]
            responses = drv.wire.responses[before:]
            assert [r.seq for r in responses] == expected_order, ('scheduler fairness/order', responses)
            offset = 0
            for r in found:
                assert (r.address, r.data, r.byte_en) == (WINDOW+offset, identity, 15), r
                offset += r.burst * 4
            bound = 7000 if drv.cc == 1 else 70000
            elapsed = drv.cycles - started
            assert elapsed <= bound, ('input starved frame', elapsed, bound)
            assert len(drv.console_in) == console_at, 'keyboard/control leaked to console'
            assert (await drv.transact(hb.release(181, token))).ok
            assert int(dut.owned_o.value) == 0
            await drv.chars(40)
            assert len(rows(before)) == len(found), 'second frame terminal after release'
            assert int(dut.con_tx_dropped_o.value) == 0 and int(dut.con_rx_dropped_o.value) == 0
            dut._log.info('FRAME_RETIRED_INPUT PASS stop_after=%s replies=%d elapsed=%d bound=%d',
                          stop_after, len(acknowledgments), elapsed, bound)

        await sustained_input()
        await sustained_input(stop_after=3)
        # Full frame with retired keyboard command during first header, one-slot overflow, and
        # invalid concurrent commands: every valid packet is absent from console.
        await reset_claim()
        con_before, text_before = len(drv.console_in), len(drv.wire.text)
        before = await begin()
        await drv.send_wire(retired_input(101, b'\x1c\xf0\x1c'))
        await drv.send_wire(hb.write_burst_header(108, 0x20010000, 64) + retired_input(102, b'\x32'))  # overflow headers consumed, never admitted/injected
        await drv.send_console(b'console\xa5\x5a')
        await wait_for(lambda: any(r.seq == 101 for r in drv.wire.responses[before:]), 600)
        await auxiliary(hb.request(0x20, 103, byte_en=5, data=0x11), 3)
        await auxiliary(hb.request(0x7f, 104, data=token, version=2), 2)
        await auxiliary(hb.write_burst_header(105, 0x20010000, 64), 9)
        await auxiliary(cancel(106, data=identity ^ 1), 1)
        found = await terminal(before, 13)
        assert len(found) == 11 and [r.burst for r in found] == [64]*9+[24, 0], found
        offset = 0
        for r in found[:-1]:
            assert r.address == WINDOW+offset and r.data == identity and r.byte_en == 15
            assert list(r.payload) == image[offset//4:offset//4+r.burst]
            offset += r.burst*4
        assert offset == 2400 and not any(r.seq == 102 for r in drv.wire.responses[before:])
        assert len(drv.console_in) == con_before
        await drv.chars(32)
        assert bytes(drv.wire.text[text_before:]) == b'console\xa5\x5a'
        assert (await drv.transact(hb.ping(107, token))).ok  # rejected bulk did not strand admission
        dut._log.info('FRAME full2400 exact, ten CRC chunks+DONE, retired-opcode and BUSY/malformed/overflow pass')

        # Late writes to the last chunk prove progressive sampling, not an atomic snapshot.
        await reset_claim()
        before = await begin()
        await wait_for(lambda: len(rows(before)) >= 1, 600)
        changed = [0x5AA50000+i for i in range(24)]
        for i, word in enumerate(changed):
            dut.mem_wr_valid_i.value = 1; dut.mem_wr_index_i.value = 576+i; dut.mem_wr_data_i.value = word
            await drv.tick()
        dut.mem_wr_valid_i.value = 0
        found = await terminal(before, 13)
        assert [w for r in found[:-1] for w in r.payload] == image[:576] + changed
        # Cancel and release arrive during both header and payload. One complete
        # chunk is drained, auxiliary ACK precedes matching CANCELLED terminal.
        for at_byte in (4, 40):
            for release in (False, True):
                await reset_claim()
                before = await begin(at_byte)
                await auxiliary(hb.release(111, token) if release else cancel(), 0)
                found = await terminal(before, 14)
                assert len(found) == 2 and found[0].burst == 64
                assert int(dut.owned_o.value) == (not release)
        # A cancel admitted after final payload begins races with DONE: exact
        # successful frame first, then MALFORMED with cancel identity echoed.
        for during_done in (False, True):
            await reset_claim()
            before = await begin()
            await wait_for(lambda: len(rows(before)) >= (10 if during_done else 9))
            if not during_done:
                marker = len(drv.raw)
                await wait_for(lambda: len(drv.raw) >= marker+40, 500)
            await auxiliary(cancel(113), 1)
            found = await terminal(before, 13)
            assert len(found) == 11 and sum(r.burst for r in found) == 600
            await auxiliary(cancel(114), 1)  # idle, ownership retained
            assert len(rows(before)) == 11, 'late cancel created a second terminal'
        # A PHY backpressure model holds TX mid-header/payload beyond lease.
        # Finish only that begun block, then BUSY terminal, no new memory reads.
        for at_byte in (4, 40):
            await reset_claim()
            before = await begin(at_byte)
            count = len(drv.host_completions)
            await drv.tick()  # finish the byte sampled by observe before gating next byte
            dut.tx_hold_i.value = 1
            await drv.tick(4200)
            dut.tx_hold_i.value = 0
            found = await terminal(before, 9)
            assert len(found) == 2 and len(drv.host_completions) == count
            assert int(dut.owned_o.value) == 0
            await auxiliary(cancel(115), 9)  # expiry cannot masquerade as a late-DONE race
        # Memory error after a valid first chunk aborts the frame with identity.
        await reset_claim()
        before = await begin(40)
        dut.mem_error_i.value = 1
        found = await terminal(before, 11)
        assert len(found) == 2
        dut.mem_error_i.value = 0
        assert int(dut.con_tx_dropped_o.value) == 0 and int(dut.con_rx_dropped_o.value) == 0
        dut._log.info('FRAME progressive capture/cancel/release/lease/header/payload/memory-error PASS')


if __name__ == '__main__':
    unittest.main()
