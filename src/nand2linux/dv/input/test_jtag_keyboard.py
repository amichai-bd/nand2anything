"""Wire/status oracle composed with the real physical receiver and Linux FIFO."""
import cocotb
import os
from cocotb.triggers import Timer


def packet(seq, data):
    return (0xA3 << 56) | (len(data) << 48) | (seq << 40) | int.from_bytes(data, 'little')


def fields(word):
    assert word >> 56 == 0x5A, hex(word)
    assert (word >> 40) & 255 == 0, hex(word)
    return ((word >> 55) & 1, (word >> 54) & 1, (word >> 51) & 7,
            (word >> 48) & 7, (word >> 32) & 255, word & 0xffffffff)


class Bench:
    def __init__(self, d):
        self.d = d
        self.half_ns = 500_000_000 // int(os.environ.get("DV_CLOCK_HZ", "25000000"))
        self.cycles = 0
        self.accepted = []

    async def tick(self, count=1):
        d = self.d
        for _ in range(count):
            d.clk_i.value = 0
            await Timer(self.half_ns, unit='ns')
            if int(d.inject_valid_o.value) and int(d.inject_ready_o.value):
                self.accepted.append(int(d.inject_byte_o.value))
            d.clk_i.value = 1
            await Timer(self.half_ns, unit='ns')
            self.cycles += 1
            assert self.cycles < 500000

    async def reset(self):
        d = self.d
        for name in ('clk_i', 'tck_i', 'capture_i', 'shift_i', 'update_i', 'update_ir_i',
                     'tdi_i', 'ir_i', 'request_valid_i', 'request_write_i',
                     'request_register_i', 'request_data_i'):
            getattr(d, name).value = 0
        d.ps2_clk_i.value = d.ps2_data_i.value = 1
        d.request_strobe_i.value = 15
        d.response_ready_i.value = 1
        d.reset_i.value = 1
        await self.tick(4)
        d.reset_i.value = 0
        for _ in range(5):
            await self.tck()
        self.accepted.clear()

    async def tck(self, **signals):
        d = self.d
        d.tck_i.value = 0
        for k, v in signals.items():
            getattr(d, k + '_i').value = v
        await self.tick(2)
        bit = int(d.tdo_o.value)
        d.tck_i.value = 1
        await self.tick(2)
        d.tck_i.value = 0
        return bit

    async def select(self, ir):
        await self.tck(ir=ir, update_ir=1, capture=0, shift=0, update=0)
        await self.tck(update_ir=0)

    async def scan(self, ir, word=0, bits=64, update=True, pad=0):
        """`pad` models the Intel hub (seven on the DE2-115): the node sees
        `pad` junk TDI bits before the host's bits and `pad` extra Shift-DR
        cycles, while the host still reads the first `bits` TDO bits."""
        await self.select(ir)
        await self.tck(capture=1)
        result = 0
        for i in range(bits + pad):
            tdi = 1 if i < pad else (word >> (i - pad)) & 1
            out = await self.tck(capture=0, shift=1, tdi=tdi)
            if i < bits:
                result |= out << i
        await self.tck(capture=0, shift=0, update=int(update))
        await self.tck(update=0)
        return result

    async def launch_stopped(self, seq, data):
        """Submit then stop TCK immediately, leaving system execution observable."""
        await self.scan(1, packet(seq, data), update=False)
        await self.tck(update=1)
        self.d.update_i.value = 0

    async def completion(self):
        for _ in range(4):
            result = await self.status()
            if not result[0]:
                return result
        raise AssertionError('completion did not cross to resumed TCK')

    async def status(self):
        return fields(await self.scan(2))

    async def send(self, seq, data):
        await self.scan(1, packet(seq, data))
        for _ in range(4):
            status = await self.status()
            if not status[0]:
                return status
        raise AssertionError('completion did not cross to TCK')

    async def mmio(self, reg, value=None):
        d = self.d
        d.request_valid_i.value = 1
        d.request_write_i.value = int(value is not None)
        d.request_register_i.value = reg
        d.request_data_i.value = 0 if value is None else value
        await self.tick()
        d.request_valid_i.value = 0
        assert int(d.response_valid_o.value) and not int(d.response_error_o.value)
        result = int(d.response_data_o.value)
        await self.tick()
        return result

    async def physical(self, byte, parity_error=False):
        bits = [0] + [(byte >> i) & 1 for i in range(8)] + [1 ^ (byte.bit_count() & 1) ^ parity_error, 1]
        for bit in bits:
            self.d.ps2_data_i.value = bit
            self.d.ps2_clk_i.value = 1
            await self.tick(24)
            self.d.ps2_clk_i.value = 0
            await self.tick(24)
        self.d.ps2_clk_i.value = self.d.ps2_data_i.value = 1
        await self.tick(24)


@cocotb.test()
async def jtag_keyboard_contract(dut):
    b = Bench(dut)
    await b.reset()
    assert await b.status() == (0, 0, 0, 0, 0, 0)
    await b.mmio(2, 7)
    # Ordered raw Set-2 prefixes; exact replay never reinjects.
    data = bytes.fromhex('1c f0 1c e0')
    assert await b.send(0, data) == (0, 0, 1, 4, 0, 4)
    assert await b.send(0, data) == (0, 0, 1, 4, 0, 4)
    assert b.accepted == list(data)
    assert int(dut.data_pending_o.value)
    assert [await b.mmio(0) for _ in data] == list(data)
    assert not int(dut.data_pending_o.value)
    # Physical bytes and tagged errors use the same FIFO.
    await b.physical(0x75)
    await b.physical(0x32, parity_error=True)
    assert await b.mmio(0) == 0x75
    assert await b.mmio(0) == 0x132
    await b.mmio(2, 7)
    # Capacity refusal is the exact prefix, with no overwrite or extra FIFO.
    assert await b.send(1, b'abcd') == (0, 0, 1, 4, 1, 8)
    assert await b.send(2, b'efg') == (0, 0, 1, 3, 2, 11)
    assert await b.send(3, b'hijk') == (0, 0, 2, 1, 3, 12)
    assert await b.send(3, b'hijk') == (0, 0, 2, 1, 3, 12)
    assert await b.send(4, b'z') == (0, 0, 2, 0, 4, 12)
    assert [await b.mmio(0) for _ in range(8)] == list(b'abcdefgh')
    # Status Update-DR and both bypass instructions cannot submit commands.
    for ir in (0, 2, 3):
        await b.scan(ir, packet(5, b'z'))
    assert await b.status() == (0, 0, 2, 0, 4, 12)
    # Changing IR aborts a partial command without admitting its bytes.
    await b.scan(1, packet(5, b'z'), bits=31, update=False)
    assert await b.status() == (0, 0, 2, 0, 4, 12)
    assert await b.send(5, b'z') == (0, 0, 1, 1, 5, 13)
    assert await b.mmio(0) == ord('z')
    # Short scans latch a transport error; later valid packets fail closed.
    for bits in (0, 1, 63):
        await b.reset()
        await b.scan(1, packet(0, b'x'), bits=bits)
        assert (await b.status())[1] == 1
        await b.scan(1, packet(0, b'y'))
        assert b.accepted == []
    # The real hub's late TDI and extra Shift-DR cycles: the command is the
    # last 64 bits shifted in and the status readout is unchanged.
    for pad in (1, 7, 9):
        await b.reset()
        await b.scan(1, packet(0, b'x'), pad=pad)
        status = await b.status()
        if status[0]: status = await b.status()
        assert status[1:] == (0, 1, 1, 0, 1), status
        assert await b.scan(2, pad=pad) >> 56 == 0x5a
        assert await b.mmio(0) == ord('x')
    # Malformed commands and wrong sequence latch their first failure.
    for command, code in ((packet(0, b'') ,3), (packet(0,b'12345'),3),
                          (packet(0,b'x') ^ (1 << 56),3),
                          (packet(0,b'x') | (1 << 32),3), (packet(1,b'x'),4)):
        await b.reset()
        await b.scan(1, command)
        status = await b.status()
        if status[0]: status = await b.status()
        assert status[2] == code and status[3] == status[5] == 0, status
        await b.scan(1, packet(0,b'z'))
        assert b.accepted == []
        assert (await b.status())[2] == code
    # A stopped TCK never stalls accepted system writes or physical reception.
    await b.reset()
    await b.mmio(2, 7)
    await b.launch_stopped(0, b'abcd')
    await b.tick(32)
    assert b.accepted == list(b'abcd')
    await b.physical(0x75)
    assert [await b.mmio(0) for _ in range(5)] == list(b'abcd') + [0x75]
    assert await b.completion() == (0, 0, 1, 4, 0, 4)
    # CONTROL at each possible prefix refuses exactly its coincident offer.
    for control in (0, 1, 3, 5, 7):
        for prefix in range(4):
            await b.reset()
            await b.mmio(2, 7)
            await b.launch_stopped(0, b'abcd')
            for _ in range(20):
                if int(dut.inject_valid_o.value) and len(b.accepted) == prefix:
                    break
                await b.tick()
            else:
                raise AssertionError(('missing offered prefix', prefix, b.accepted))
            await b.mmio(2, control)
            await b.tick(12)
            assert b.accepted == list(b'abcd'[:prefix])
            assert await b.completion() == (0, 0, 2, prefix, 0, prefix)
            # Clear only removes queued bytes; transport accounting survives.
            count = (await b.mmio(1) >> 3) & 15
            assert count == (0 if control & 2 else prefix)
            assert await b.send(0, b'abcd') == (0, 0, 2, prefix, 0, prefix)
            assert len(b.accepted) == prefix
    # Real serial stop edge and a JTAG byte collide at the FIFO write edge.
    await b.reset()
    await b.mmio(2, 7)
    byte = 0x75
    bits = [0] + [(byte >> i) & 1 for i in range(8)] + [1 ^ (byte.bit_count() & 1)]
    for bit in bits:
        dut.ps2_data_i.value = bit
        dut.ps2_clk_i.value = 1
        await b.tick(24)
        dut.ps2_clk_i.value = 0
        await b.tick(24)
    dut.ps2_clk_i.value = dut.ps2_data_i.value = 1
    await b.tick(24)
    await b.launch_stopped(0, b'x')
    dut.ps2_clk_i.value = 0
    await b.tick(2)
    assert int(dut.inject_valid_o.value) and not int(dut.inject_ready_o.value)
    await b.tick(12)
    assert await b.completion() == (0, 0, 2, 0, 0, 0)
    assert await b.mmio(0) == byte
    assert b.accepted == []
    # Full FIFO with simultaneous DATA pop accepts exactly the freed slot.
    await b.reset()
    assert (await b.send(0, b'abcd'))[2:4] == (1, 4)
    assert (await b.send(1, b'efgh'))[2:4] == (1, 4)
    await b.launch_stopped(2, b'z')
    for _ in range(10):
        if int(dut.inject_valid_o.value): break
        await b.tick()
    assert await b.mmio(0) == ord('a')
    await b.tick(12)
    assert await b.completion() == (0, 0, 1, 1, 2, 9)
    assert [await b.mmio(0) for _ in range(8)] == list(b'bcdefghz')
    # Reset cancels every possible staged/prefix point with TCK stopped.
    for prefix in range(4):
        await b.reset()
        await b.launch_stopped(0, b'abcd')
        for _ in range(20):
            if int(dut.inject_valid_o.value) and len(b.accepted) == prefix: break
            await b.tick()
        dut.reset_i.value = 1
        await b.tick(3)
        dut.reset_i.value = 0
        await b.tick(20)
        assert not int(dut.inject_valid_o.value)
        assert ((await b.mmio(1)) >> 3) & 15 == 0
        for _ in range(4):
            await b.tck(capture=0, shift=0, update=0, update_ir=0)
        assert await b.completion() == (0, 0, 0, 0, 0, 0)
        assert await b.send(0, b'z') == (0, 0, 1, 1, 0, 1)
        assert await b.mmio(0) == ord('z')
    # Busy submit cannot overwrite the held mailbox. Pause only the system
    # clock so two complete scans occur before the first command is consumed.
    await b.reset()
    async def scan_without_system(word):
        async def edge(**signals):
            dut.tck_i.value = 0
            for name, value in signals.items():
                getattr(dut, name + '_i').value = value
            await Timer(50, unit='ns')
            dut.tck_i.value = 1
            await Timer(50, unit='ns')
        await edge(ir=1, update_ir=1, capture=0, shift=0, update=0)
        await edge(update_ir=0)
        await edge(capture=1)
        for bit in range(64):
            await edge(capture=0, shift=1, tdi=(word >> bit) & 1)
        await edge(shift=0, update=1)
        await edge(update=0)
        dut.tck_i.value = 0
    await scan_without_system(packet(0, b'a'))
    await scan_without_system(packet(1, b'b'))
    await b.tick(32)
    assert b.accepted == [ord('a')]
    assert await b.completion() == (0, 1, 1, 1, 0, 1)
    assert await b.mmio(0) == ord('a')
    assert await b.mmio(0) == 0
    # Sequence wraps naturally; drain after every packet.
    await b.reset()
    for seq in range(257):
        assert await b.send(seq & 255, b'x') == (0, 0, 1, 1, seq & 255, seq + 1)
        assert await b.mmio(0) == ord('x')
    dut._log.info('JTAG_KEYBOARD PASS cycles=%d', b.cycles)
