"""Host scan codes through the JTAG keyboard endpoint reach the Hack key decoder.

Reuses the common endpoint Bench (scan/TAP driving, hub padding) and the shared
host translation (tools/jtag); checks KBD values, not endpoint internals."""
import cocotb

from src.common.dv.jtag.test_jtag_keyboard import Bench
from tools.jtag.n2a_jtag_keyboard import key_strokes

HACK_LEFT, HACK_UP, HACK_RIGHT, HACK_DOWN, HACK_ENTER = 130, 131, 132, 133, 128


class KeysBench(Bench):
    READY = 'inject_ready_o'
    EXTRA_INPUTS = ()

    async def reset(self):
        self.d.ps2_clk_i.value = 1
        self.d.ps2_data_i.value = 1
        await super().reset()

    async def deliver(self, codes, seq):
        """Send up to four codes per command exactly as the host does."""
        for offset in range(0, len(codes), 4):
            batch = codes[offset:offset + 4]
            status = await self.send(seq & 255, batch)
            assert status[2:4] == (1, len(batch)), status
            seq += 1
        return seq

    def key(self):
        return int(self.d.key_code_o.value)


@cocotb.test()
async def jtag_keys_reach_kbd(dut):
    b = KeysBench(dut)
    await b.reset()
    assert await b.status() == (0, 0, 0, 0, 0, 0)
    assert b.key() == 0
    seq = 0
    # Each host key stroke: make codes hold the key, break codes release it.
    for text, code in ((b'a', ord('a')), (b'A', ord('A')), (b'\x1b[D', HACK_LEFT), (b'\x1b[A', HACK_UP),
                       (b'\x1b[C', HACK_RIGHT), (b'\x1b[B', HACK_DOWN), (b'\n', HACK_ENTER)):
        (make, brk), = key_strokes(text)
        seq = await b.deliver(make, seq)
        assert b.key() == code, (text, b.key())
        seq = await b.deliver(brk, seq)
        assert b.key() == 0, (text, b.key())
    # One command carrying a make and its break leaves nothing held; the hub's
    # padded scan (seven junk bits on the DE2-115) delivers the same bytes.
    await b.scan(1, (0xA3 << 56) | (3 << 48) | (seq << 40) | int.from_bytes(bytes.fromhex('1cf01c'), 'little'), pad=7)
    status = await b.status()
    if status[0]: status = await b.status()
    assert status[2:4] == (1, 3), status
    assert b.key() == 0
    assert b.accepted[-3:] == [0x1c, 0xf0, 0x1c]
    dut._log.info('JTAG_KEYS PASS cycles=%d', b.cycles)
