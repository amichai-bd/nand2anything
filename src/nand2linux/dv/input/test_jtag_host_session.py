"""Real host protocol against the public JTAG/PS2/MMIO RTL composition."""
import cocotb
from cocotb.task import bridge, resume

from src.nand2linux.dv.input.test_jtag_keyboard import Bench
from src.nand2linux.tools import n2l_jtag_keyboard as host


@cocotb.test()
async def host_session_contract(dut):
    bench = Bench(dut)
    await bench.reset()
    await bench.mmio(2, 7)

    class RTLTransport:
        submissions = 0
        lose_reply = False

        @resume
        async def scan(self, ir, value=0, *, deadline=None):
            result = await bench.scan(ir, value)
            if ir == 1:
                self.submissions += 1
                if self.lose_reply:
                    raise host.TransferError('injected lost reply after Update-DR')
            return result

    transport = RTLTransport()

    @bridge
    def attach():
        return host.Session(transport, timeout=15)

    @bridge
    def send(session, data):
        return session.send(data)

    @bridge
    def refused_send(session, data):
        try:
            session.send(data)
        except host.TransferError:
            return
        raise AssertionError('uncertain/reset session accepted another submission')

    session = await attach()
    # Physical and host sources deliver through the unchanged Linux DATA port.
    await bench.physical(0x76)
    first = bytes.fromhex('1c f0 1c e0')
    second = bytes.fromhex('75 e0 f0')
    assert await send(session, first) == 4
    assert await send(session, second) == 3
    assert await send(session, b'\x75') == 0
    assert [await bench.mmio(0) for _ in range(8)] == [0x76, *first, *second]
    assert not int(dut.data_pending_o.value)

    # A partial refusal advances the sequence; only its known suffix is resent.
    assert await send(session, b'abcd') == 4
    assert await send(session, b'efg') == 3
    assert await send(session, b'hijk') == 1
    assert [await bench.mmio(0) for _ in range(8)] == list(b'abcdefgh')
    session = await attach()  # reconnect derives the existing sequence/total
    assert await send(session, b'ijk') == 3
    assert [await bench.mmio(0) for _ in range(3)] == list(b'ijk')

    # The endpoint may have accepted before a host failure. Never replay it.
    transport.lose_reply = True
    before = transport.submissions
    await refused_send(session, b'\xf0\x75')
    assert transport.submissions == before + 1
    await bench.tick(40)
    assert [await bench.mmio(0) for _ in range(2)] == [0xf0, 0x75]
    await refused_send(session, b'\xf0\x75')
    assert transport.submissions == before + 1
    assert await bench.mmio(1) & 0x7f == 2

    # Explicit reattachment is possible; an intervening FPGA reset is detected.
    transport.lose_reply = False
    session = await attach()
    await bench.reset()
    before = transport.submissions
    await refused_send(session, b'x')
    assert transport.submissions == before
    assert await bench.mmio(1) == 2
    dut._log.info('HOST_JTAG_RTL PASS: physical source, prefix refusal, attach, uncertain delivery, reset')
