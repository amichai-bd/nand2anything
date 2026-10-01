"""Console window probe through the product mux, bridge and n2l_hostwin (hostbridge/DV.md).

The unmodified host probe (Session -> BridgeMemory -> Exchange) runs in a cocotb
bridge thread; its transport hands every packet to the fixture's wire input and
returns the fixture's wire output, so the RTL sees the probe's exact packet
sequence. An independent driver token preloads the background, then rereads the
range after release; the pattern oracle is recomputed here from the SPEC.
Scheduled execution: Verilator target n2l_hostbridge_window_probe, seed 208.
"""
import hashlib
import io
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

import cocotb
from cocotb.task import bridge, resume
from cocotb.triggers import RisingEdge

from src.nand2linux.dv.hostbridge.test_hostbridge import Driver
from src.nand2linux.tools import n2l_console as core
from src.nand2linux.tools import n2l_hostbridge_client as hb
from src.nand2linux.tools import n2l_window_probe as probe

REPO = Path(__file__).resolve().parents[4]
HOSTWIN, MAILBOX = 0x2001_0000, 0x2000_0200
OFFSET, LENGTH = 0xF000, 4096
READ_IDLE_CHARS = 64


def oracle(seed, original):
    out = bytearray()
    for i in range(0, len(original), 4):
        block = hashlib.sha256(b'n2l-window-probe' + seed.to_bytes(4, 'little') + (i // 32).to_bytes(4, 'little')).digest()
        word = block[i % 32:i % 32 + 4]
        out += bytes(255 - b for b in word) if word == original[i:i+4] else word
    return bytes(out)


class SimWire:
    """Native-transport shape the Session uses for bridge packets, backed by the simulated wire."""
    baudrate = 2000000
    closed = False
    port = 'SIM-N2L-WINDOW-PROBE'

    def __init__(self, drv):
        self.drv, self.cursor, self.packets = drv, len(drv.raw), []

    def write_bridge(self, packet, *, deadline):
        self.packets.append(bytes(packet))
        resume(self.drv.send_wire)(bytes(packet))
        return len(packet)

    async def _read(self, count):
        for _ in range(READ_IDLE_CHARS * self.drv.cc):
            if len(self.drv.raw) > self.cursor:
                break
            await RisingEdge(self.drv.dut.clk_i)
        data = bytes(self.drv.raw[self.cursor:self.cursor + count])
        self.cursor += len(data)
        return data

    def read_binary(self, count, *, deadline):
        return resume(self._read)(count)


async def driver_read(drv, seq, address, length):
    out = bytearray()
    for offset in range(0, length, 256):
        words = min(256, length - offset) // 4
        r = await drv.transact(hb.read_burst(seq, address + offset, words, version=hb.BULK_VERSION))
        assert r.ok and r.burst == words and len(r.payload) == words, r
        out += b''.join(w.to_bytes(4, 'little') for w in r.payload)
        seq += 1
    return bytes(out)


@cocotb.test()
async def window_probe(dut):
    drv = Driver(dut)
    await drv.start()
    seed = int(os.environ['DV_SEED']) & 0xffffffff
    background = bytes((i * 37 + seed) & 0xff for i in range(LENGTH))

    # Independent owner preloads a known background, then releases.
    r = await drv.transact(hb.ping(1, 0xD0D0_0001))
    assert r.ok and r.data & 0x10000 and r.data & hb.BULK_CAPABILITY, r
    for n, offset in enumerate(range(0, LENGTH, 256)):
        ready = await drv.transact(hb.write_burst_header(2 + n, HOSTWIN + OFFSET + offset, 64))
        assert ready.status_name == 'BULK_READY', ready
        done = await drv.transact(hb.burst_payload(background[offset:offset + 256]))
        assert done.ok, done
    assert await driver_read(drv, 20, HOSTWIN + OFFSET, LENGTH) == background
    assert (await drv.transact(hb.release(40, 0xD0D0_0001))).ok and not int(dut.owned_o.value)

    guards = REPO / 'workdir' / 'window-probe-sim'
    guards.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=guards) as directory, \
            patch('src.nand2linux.tools.n2l_bridge_session.RESPONSE_DEADLINE_S', 30.0):
        # Wall-clock host deadlines do not measure simulated time; the RTL lease and
        # bulk-payload timeouts remain the bounds exercised here.
        wire = SimWire(drv)
        session = core.Session(wire, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                               sleep=lambda _: None, guest_directory=directory)
        session.status.mode = 'linux'
        published = []
        plan = probe.Plan(OFFSET, LENGTH, seed)
        start_cycle = drv.cycles
        result = await bridge(lambda: probe.run(session, plan, lambda *item: published.append(item)))()
        cycles = drv.cycles - start_cycle
        dut._log.info('WINDOW_PROBE seed=%d bytes=%d packets=%d cycles=%d', seed, LENGTH, len(wire.packets), cycles)
        expected = oracle(seed, background)
        assert result['pattern_sha256'] == hashlib.sha256(expected).hexdigest(), result
        assert result['original_sha256'] == hashlib.sha256(background).hexdigest(), result
        assert result['released'] and not int(dut.owned_o.value) and published == [], (result, published)
        assert not session.guest_guard.exists() and (session.status.mode, session.status.health) == ('linux', 'ok')
        headers = [p for p in wire.packets if len(p) == 16]
        opcodes = [p[2] for p in headers]
        assert (opcodes.count(hb.CMD['WRITE_BURST']), opcodes.count(hb.CMD['READ_BURST'])) == (32, 48), opcodes
        assert len(wire.packets) - len(headers) == 32 and hb.CMD['WRITE'] not in opcodes, opcodes
        # The bytes the RTL received, independent of the probe's own digests.
        payloads = [p for p in wire.packets if len(p) != 16]
        assert all(hb.crc16(p[:-2]) == int.from_bytes(p[-2:], 'big') for p in payloads)
        assert b''.join(p[:-2] for p in payloads) == expected + background

        # Independent reread through a fresh token: the RTL window holds the restored bytes.
        r = await drv.transact(hb.ping(50, 0xD0D0_0002))
        assert r.ok and r.data & 0x10000, r
        assert await driver_read(drv, 51, HOSTWIN + OFFSET, LENGTH) == background
        seq = await drv.transact(hb.read(70, MAILBOX + 8))
        assert seq.ok and seq.data == 0, seq

        # A host mailbox commit makes the window busy: the probe must refuse with no window traffic.
        commit = await drv.transact(hb.request(hb.CMD['WRITE'], 71, address=MAILBOX + 8, data=5, byte_en=0xF))
        assert commit.ok, commit
        status = await drv.transact(hb.read(72, MAILBOX + 4))
        assert status.ok and status.data & 1 and int(dut.mailbox_irq_o.value), status
        assert (await drv.transact(hb.release(73, 0xD0D0_0002))).ok
        before = len(wire.packets)

        def refused():
            try:
                probe.run(session, plan, lambda *item: published.append(item))
            except probe.Refused as exc:
                return str(exc)
            raise AssertionError('busy mailbox window was not refused')
        reason = await bridge(refused)()
        opcodes = [p[2] for p in wire.packets[before:]]
        assert 'pending' in reason and opcodes == [hb.CMD['PING']] + [hb.CMD['READ']] * 3 + [hb.CMD['PING']], (reason, opcodes)
        assert not int(dut.owned_o.value) and not session.guest_guard.exists()
        assert (session.status.mode, session.status.health) == ('linux', 'ok')

    r = await drv.transact(hb.ping(80, 0xD0D0_0003))
    assert r.ok, r
    assert await driver_read(drv, 81, HOSTWIN + OFFSET, LENGTH) == background
    assert (await drv.transact(hb.release(100, 0xD0D0_0003))).ok
    assert int(dut.con_rx_dropped_o.value) == 0 and int(dut.con_tx_dropped_o.value) == 0
    assert not drv.console_in, drv.console_in
