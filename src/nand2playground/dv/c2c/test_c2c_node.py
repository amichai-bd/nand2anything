"""Host UART peek/poke and burst traffic through two c2c nodes.

The host talks 8N1 to node A only. Hop 0 requests run on A; hop 1 requests
cross the jumper model to node B, which runs on its own, slower clock.
"""
from collections import deque
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

from src.nand2playground.tools import c2c_frames as f

BIT_CLKS = 16
TIMEOUT_CYCLES = 16384
MEM_WORDS = 1024
NODE_A = 1
NODE_B = 2


class Host:
    """Pin-level UART host on node A's clock with a reference model."""

    def __init__(self, dut, bit_clks=BIT_CLKS, clock_period_ns=None):
        self.dut = dut
        self.bit_clks = bit_clks
        self.clock_period_ns = clock_period_ns
        self.received = deque()
        self.mem = {NODE_A: [None] * MEM_WORDS, NODE_B: [None] * MEM_WORDS}

    async def wait_clocks(self, count, *, falling=False):
        # Board baud rates otherwise register millions of irrelevant clock
        # callbacks. Timer preserves the known pin-level bit timing; unit
        # targets retain cycle-based waits by default.
        if self.clock_period_ns is not None:
            await Timer(count * self.clock_period_ns, unit="ns")
        else:
            await ClockCycles(self.dut.clk_a, count,
                              edge_type=FallingEdge if falling else RisingEdge)

    async def monitor(self):
        dut = self.dut
        while True:
            await FallingEdge(dut.uart_tx)
            await self.wait_clocks(self.bit_clks // 2)
            await ReadOnly()
            assert int(dut.uart_tx.value) == 0, "short start bit"
            value = 0
            for index in range(8):
                await self.wait_clocks(self.bit_clks)
                await ReadOnly()
                value |= int(dut.uart_tx.value) << index
            await self.wait_clocks(self.bit_clks)
            await ReadOnly()
            assert int(dut.uart_tx.value) == 1, f"bad stop bit after {value:02x}"
            self.received.append(value)

    async def send(self, data):
        dut = self.dut
        for value in data:
            await FallingEdge(dut.clk_a)
            for level in [0] + [(value >> i) & 1 for i in range(8)] + [1]:
                dut.uart_rx.value = level
                await self.wait_clocks(self.bit_clks, falling=True)

    async def receive(self, count, label):
        idle = 0
        seen = len(self.received)
        while len(self.received) < count:
            await self.wait_clocks(self.bit_clks)
            idle = 0 if len(self.received) != seen else idle + 1
            seen = len(self.received)
            assert idle < 400, f"{label}: response timeout ({len(self.received)}/{count})"
        return bytes(self.received.popleft() for _ in range(count))

    async def transact(self, op, address, *, hops=0, count=1, words=None,
                       expect=f.STATUS_OK, label=""):
        frame = f.request(op, address, hops=hops, count=count, words=words)
        count = len(words) if words else count
        await self.send(frame)
        status = (await self.receive(1, label))[0]
        assert status == expect, (f"{label}: status {f.STATUS_NAMES.get(status, hex(status))}"
                                  f", wanted {f.STATUS_NAMES[expect]}")
        rest = f.response_length(op, count, status) - 1
        data = status.to_bytes(1, "little") + await self.receive(rest, label)
        assert not self.received, f"{label}: extra response bytes"
        return f.decode_response(op, count, data)[1]

    async def peek(self, address, *, hops=0, count=1, label=""):
        return await self.transact(f.OP_CR_READ, address, hops=hops, count=count,
                                   label=label)

    async def poke(self, address, words, *, hops=0, label=""):
        await self.transact(f.OP_CR_WRITE, address, hops=hops, words=words, label=label)

    async def mem_write(self, node, address, words, label):
        hops = 0 if node == NODE_A else 1
        await self.transact(f.OP_MEM_WRITE, address, hops=hops, words=words, label=label)
        self.mem[node][address:address + len(words)] = words

    async def mem_read_check(self, node, address, count, label):
        hops = 0 if node == NODE_A else 1
        got = await self.transact(f.OP_MEM_READ, address, hops=hops, count=count,
                                  label=label)
        assert got == self.mem[node][address:address + count], f"{label}: data mismatch"


async def wait_link(dut, up):
    for _ in range(400):
        await RisingEdge(dut.clk_a)
        if int(dut.link_up_a.value) == up and (not up or int(dut.link_up_b.value)):
            return
    raise AssertionError(f"link_up never became {up}")


@cocotb.test()
async def node_pair(dut):
    seed = int(os.environ.get("DV_SEED", "1"))
    rng = random.Random(seed)
    dut._log.info("c2c node pair seed=%d", seed)
    host = Host(dut)
    dut.uart_rx.value = 1
    dut.absent_b.value = 0
    dut.rst_a.value = 1
    dut.rst_b.value = 1
    tasks = [cocotb.start_soon(Clock(dut.clk_a, 40_000, unit="ps").start())]
    await Timer(17_000, unit="ps")
    tasks.append(cocotb.start_soon(Clock(dut.clk_b, 41_334, unit="ps").start()))
    monitor = cocotb.start_soon(host.monitor())
    try:
        await ClockCycles(dut.clk_a, 5)
        dut.rst_a.value = 0
        dut.rst_b.value = 0
        await wait_link(dut, 1)

        # Peek and poke: local (hop 0) and on the far board (hop 1).
        assert f.node_id((await host.peek(f.CR_ID, label="local ID"))[0]) == NODE_A
        assert f.node_id((await host.peek(f.CR_ID, hops=1, label="remote ID"))[0]) == NODE_B
        await host.poke(f.CR_SCRATCH0, [0x12345678], label="local poke")
        await host.poke(f.CR_SCRATCH0, [0xDEADBEEF, 0xCAFEF00D], hops=1,
                        label="remote poke")
        await host.poke(f.CR_LED, [0x2A5], hops=1, label="remote LED")
        assert int(dut.led_b.value) == 0x2A5 and int(dut.led_a.value) == 0
        assert await host.peek(f.CR_SCRATCH0, label="local scratch") == [0x12345678]
        remote = await host.peek(f.CR_ID, hops=1, count=9, label="remote CR burst")
        assert remote[f.CR_SCRATCH0:f.CR_LED + 1] == [0xDEADBEEF, 0xCAFEF00D, 0x2A5]
        assert remote[f.CR_STATUS] & 0b11 == 0b11, "remote link/peer status"
        assert remote[f.CR_MEM_WORDS] == MEM_WORDS

        # Memory bursts: edges of the count range and the address space,
        # then random bursts on both nodes, all checked against the model.
        ramp = [rng.getrandbits(32) for _ in range(MEM_WORDS)]
        start = int(cocotb.utils.get_sim_time(unit="ns"))
        await host.mem_write(NODE_B, 0, ramp[:256], "remote 256-word write")
        await host.mem_write(NODE_B, 768, ramp[768:], "remote write at the top")
        await host.mem_write(NODE_B, 256, ramp[256:257], "remote 1-word write")
        await host.mem_read_check(NODE_B, 0, 256, "remote 256-word read")
        elapsed = int(cocotb.utils.get_sim_time(unit="ns")) - start
        await host.mem_read_check(NODE_B, 768, 256, "remote read at the top")
        await host.mem_read_check(NODE_B, 256, 1, "remote 1-word read")
        await host.mem_write(NODE_A, 0, [~w & 0xFFFFFFFF for w in ramp[:64]],
                             "local write")
        await host.mem_read_check(NODE_A, 0, 64, "local read")
        await host.mem_read_check(NODE_B, 0, 64, "remote unchanged by local write")
        for index in range(12):
            node = rng.choice((NODE_A, NODE_B))
            count = rng.randint(1, 64)
            address = rng.randrange(0, MEM_WORDS - count + 1)
            await host.mem_write(node, address,
                                 [rng.getrandbits(32) for _ in range(count)],
                                 f"random write {index}")
            node = rng.choice((NODE_A, NODE_B))
            written = [i for i in range(MEM_WORDS) if host.mem[node][i] is not None]
            address = rng.choice(written)
            count = 1
            while (count < 64 and address + count < MEM_WORDS
                   and host.mem[node][address + count] is not None):
                count += 1
            await host.mem_read_check(node, address, count, f"random read {index}")
        dut._log.info("remote 256w write+256w write+1w write+256w read: %d ns", elapsed)

        # Rejected frames: every status is returned at the frame boundary, so
        # the next request still parses.
        await host.transact(f.OP_MEM_READ, 1000, hops=1, count=100,
                            expect=f.STATUS_RANGE, label="remote range read")
        await host.transact(f.OP_MEM_WRITE, 1020, hops=1, words=[1] * 8,
                            expect=f.STATUS_RANGE, label="remote range write")
        await host.transact(f.OP_CR_READ, 10, count=7, expect=f.STATUS_RANGE,
                            label="local CR range")
        bad = bytearray(f.request(f.OP_MEM_WRITE, 0, hops=1, words=[7, 7]))
        bad[0] |= 0x04
        await host.send(bytes(bad))
        assert await host.receive(1, "bad command") == bytes((f.STATUS_BAD_CMD,))
        await host.transact(f.OP_CR_READ, f.CR_ID, hops=2, expect=f.STATUS_NO_ROUTE,
                            label="hop past the far node")
        await host.mem_read_check(NODE_B, 0, 4, "remote read after rejects")

        # A partial frame is discarded after the inter-byte timeout.
        await host.send(bytes((f.OP_MEM_READ | 1 << 6, 3)))
        await ClockCycles(dut.clk_a, TIMEOUT_CYCLES + 100)
        assert not host.received, "partial frame produced a response"
        await host.mem_read_check(NODE_B, 768, 4, "remote read after timeout")

        # An unconfigured far board: hop-1 requests fail cleanly, local ones run.
        dut.rst_b.value = 1
        dut.absent_b.value = 1
        await wait_link(dut, 0)
        await host.transact(f.OP_CR_READ, f.CR_ID, hops=1, expect=f.STATUS_NO_ROUTE,
                            label="absent peer read")
        await host.transact(f.OP_MEM_WRITE, 0, hops=1, words=list(range(16)),
                            expect=f.STATUS_NO_ROUTE, label="absent peer write")
        await host.mem_read_check(NODE_A, 0, 64, "local read with absent peer")
        status = (await host.peek(f.CR_STATUS, label="local status"))[0]
        assert status & 0b11 == 0, "local status still reports the link"
        dut.absent_b.value = 0
        dut.rst_b.value = 0
        await wait_link(dut, 1)
        assert await host.peek(f.CR_SCRATCH0, hops=1, label="reset scratch") == [0]
        await host.mem_read_check(NODE_B, 768, 256, "remote memory kept over reset")
        requests = (await host.peek(f.CR_REQUESTS, hops=1, label="remote requests"))[0]
        assert requests == 3, f"remote request counter {requests}"

        # Resetting the requesting node in the middle of a remote read must
        # abort B's response: once the link recovers, no tail byte may reach
        # A as a request. The read data is shaped as a CR write of A's LED at
        # every byte alignment, so a resumed tail would execute it.
        for prefix in range(4):
            payload = bytes([0xAA] * prefix) + f.request(f.OP_CR_WRITE, f.CR_LED,
                                                         words=[0x12345678])
            payload = payload.ljust(64, b"\x00")
            words = [int.from_bytes(payload[i:i + 4], "little")
                     for i in range(0, len(payload), 4)]
            await host.mem_write(NODE_B, 0, words, f"LED-shaped data {prefix}")
            await host.send(f.request(f.OP_MEM_READ, 0, hops=1, count=len(words)))
            assert await host.receive(1, "read status") == bytes((f.STATUS_OK,))
            monitor.cancel()
            await FallingEdge(dut.clk_a)
            dut.rst_a.value = 1
            await ClockCycles(dut.clk_a, 8)
            dut.rst_a.value = 0
            await wait_link(dut, 1)
            await ClockCycles(dut.clk_a, 40_000)
            assert int(dut.led_a.value) == 0, f"read tail executed on A (prefix {prefix})"
            host.received.clear()
            monitor = cocotb.start_soon(host.monitor())
            assert f.node_id((await host.peek(f.CR_ID, hops=1,
                                              label="remote ID after abort"))[0]) == NODE_B
        await host.mem_read_check(NODE_B, 0, 16, "remote read after aborts")
    finally:
        monitor.cancel()
        for task in tasks:
            task.cancel()
