"""Byte coverage, response lifetime and fill-edge races at the public TQ port."""

import json
import os
from pathlib import Path

import cocotb

from src.nand2linux.dv.performance.test_pipeline_tq import Transactions
from src.nand2linux.dv.cache.cache_geometry import CacheGeometry

BASE = 0x80040000


class Forwarding(Transactions):
    def __init__(self, dut):
        super().__init__(dut)
        self.latency = 24
        self.cycle_bound = 12000
        self.cases = []
        self.fill_requests = []
        self.observers.append(self.observe_fill)

    def observe_fill(self, row):
        request = int(self.d.memory_request.value)
        if request >> (len(self.d.memory_request) - 1) and request & 3 == 3:
            self.fill_requests.append((self.cycle, (request >> 130) & 0xffffffff))

    async def initialize(self):
        for name in ("request_valid", "request_write", "request_probe", "request_address",
                     "request_data", "request_mask", "fill_valid", "fill_address", "fill_data"):
            getattr(self.d, name).value = 0
        self.d.rst.value = 1
        await self.tick()
        self.d.rst.value = 0
        for _ in range(512):
            await self.tick()
            if int(self.d.tags_ready.value):
                return
        raise AssertionError("tag initialization timeout")

    async def slow_fill_witness(self, address, mask):
        """The former issue-175 byte/halfword/word witness, unchanged bounds."""
        self.latency = 80
        value = 0x81FE80A5
        start = len(self.responses)
        await self.send(address, value, mask, write=True)
        for _ in range(4):
            await self.tick()
        assert len(self.pending) == 1, ("unique store fill", self.pending)
        due = self.pending[0][0]
        await self.send(address, mask=mask)
        for _ in range(8):
            await self.tick()
            if len(self.responses) != start:
                break
        assert self.cycle < due, ("test accidentally allowed fill", self.cycle, due)
        assert len(self.responses) == start + 1, (
            "TQ_EARLY_FORWARD", hex(mask), self.cycle, due, self.responses[start:], self.trace[-12:])
        response = self.responses[-1]
        lanes = sum(255 << (8 * lane) for lane in range(4) if mask & (1 << lane))
        assert not response["miss"] and response["address"] == address, response
        assert response["data"] & lanes == value & lanes, (response, mask, value)
        await self.drain()
        assert len(self.responses) == start + 1, ("duplicate response after fill", self.responses[start:])
        await self.read(address)
        self.cases.append(dict(address=address, mask=mask, slow_fill=80, response=response))

    async def waiting_fill(self, address):
        for _ in range(8):
            matches = [due for due, line, _ in self.pending if line & ~15 == address & ~15]
            if matches:
                assert len(matches) == 1, ("duplicate fill", matches)
                return matches[0]
            await self.tick()
        raise AssertionError(("store requested no fill", hex(address)))

    async def load_response(self, address, mask, *, early):
        start = len(self.responses)
        # Snapshot the independently tracked architectural bytes BEFORE the load.
        wanted = self.oracle.read(address)
        due = await self.waiting_fill(address)
        await self.send(address, mask=mask)
        for _ in range(64):
            if len(self.responses) != start:
                break
            await self.tick()
        else:
            raise AssertionError(("load response bound", address, mask, self.trace[-12:]))
        assert len(self.responses) == start + 1, self.responses[start:]
        response = self.responses[-1]
        lanes = sum(255 << (8 * lane) for lane in range(4) if mask & (1 << lane))
        assert response["address"] == address and not response["miss"], response
        assert response["data"] & lanes == wanted & lanes, (response, hex(wanted), mask)
        assert (response["cycle"] < due) == early, ("coverage timing", response, due, mask)
        self.cases.append(dict(address=address, mask=mask, early=early,
                               due=due, response=response))
        return start

    async def finish_line(self, address, response_count):
        await self.drain()
        assert len(self.responses) == response_count, ("duplicate load response", self.responses)
        fills = [line for _, line in self.fill_requests if line & ~15 == address & ~15]
        assert len(fills) == 1, ("duplicate fill", hex(address), fills)
        await self.read(address)


@cocotb.test()
async def tq_forwarding_contract(dut):
    b = Forwarding(dut)
    try:
        await b.initialize()
        for index, mask in enumerate((2, 12, 15)):
            await b.slow_fill_witness(BASE + 0x40000 + 16 * index, mask)
        b.latency = 24
        # All aligned byte/halfword/word masks at each word offset. Store only
        # those bytes: the test cannot accidentally rely on a full-word buffer.
        index = 0
        for word in range(4):
            for mask in (1, 2, 4, 8, 3, 12, 15):
                address = BASE + index * 16 + word * 4
                index += 1
                await b.send(address, 0x81FE80A5 ^ index, mask, write=True)
                await b.load_response(address, mask, early=True)
                await b.finish_line(address, len(b.responses))

        # One missing byte defeats early forwarding, even when most requested
        # data is present. Memory's remaining bytes differ from buffered data.
        for stored, requested in ((1, 3), (3, 15), (4, 12)):
            address = BASE + index * 16
            index += 1
            await b.send(address, 0x10203040, stored, write=True)
            await b.load_response(address, requested, early=False)
            await b.finish_line(address, len(b.responses))

        # Several older stores assemble coverage; newest overlapping byte wins.
        address = BASE + index * 16
        index += 1
        b.latency = 64
        for value, mask in ((0x12345678, 3), (0xAABBCCDD, 12), (0x87654321, 6)):
            await b.send(address, value, mask, write=True)
        await b.load_response(address, 15, early=True)
        await b.send(address, 0xFFEEDDCC, 15, write=True)
        await b.load_response(address, 15, early=True)
        await b.finish_line(address, len(b.responses))

        # A younger store enters Q1 as the older read's snapshot is captured
        # from Q2. The older read must return old data, later load new data.
        address = BASE + index * 16
        index += 1
        await b.send(address, 0x11223344, 15, write=True)
        await b.waiting_fill(address)
        start = len(b.responses)
        await b.send(address, mask=15)
        await b.send(address, 0x55667788, 15, write=True)
        for _ in range(4):
            await b.tick()
        assert len(b.responses) == start + 1, b.responses[start:]
        assert b.responses[-1]["data"] == 0x11223344, b.responses[-1]
        await b.load_response(address, 15, early=True)
        await b.finish_line(address, len(b.responses))

        # Align Q2 with the fill return, first fill-ready cycle, and the
        # installation's Q3 data write. The last load allocates after the
        # original entry was released; array forwarding must preserve data.
        b.latency = 16
        for displacement in (-1, 0, 2):
            address = BASE + index * 16
            index += 1
            await b.send(address, 0xFEDCBA98, 15, write=True)
            due = await b.waiting_fill(address)
            while b.cycle < due + displacement:
                await b.tick()
            start = len(b.responses)
            await b.send(address)
            accepted_cycle = b.accepted[-1][0]
            assert accepted_cycle == due + displacement, (
                "race request deferred", accepted_cycle, due, displacement)
            await b.drain()
            admission = next(row for row in b.trace if row["cycle"] == accepted_cycle + 1)
            if displacement < 1:
                assert admission["merged"], ("race missed Q2 merge", admission)
            else:
                assert not admission["merged"] and admission["data_write"], (
                    "race missed installation write", admission)
            returned = [row for row in b.trace if row["fill_valid"] and
                        row["fill_address"] & ~15 == address & ~15]
            assert len(returned) == 1 and returned[0]["cycle"] == due, (
                "race fill timing", due, returned)
            assert admission["fill_valid"] == (displacement == -1), (
                "race overlap not exercised", displacement, admission)
            assert len(b.responses) == start + 1, b.responses[start:]
            assert b.responses[-1]["data"] == 0xFEDCBA98, b.responses[-1]
            await b.read(address)

        # Every early response leaves a dirty line obligation. Force those
        # lines out of one set (ways + 1 congruent lines), checking full
        # writebacks against the independent settled-byte oracle in
        # Transactions, then reload them.
        geometry = CacheGeometry.from_port(dut.set_bits, dut.way_bits)
        stride = geometry.way_bytes
        conflicts = [BASE + 0x300 + stride * way for way in range(geometry.ways + 1)]
        eviction_start = len(b.evictions)
        b.latency = 24
        for number, address in enumerate(conflicts):
            await b.send(address + 8, 0x987680A5 ^ (number << 8), 3, write=True)
            await b.load_response(address + 8, 3, early=True)
            await b.finish_line(address + 8, len(b.responses))
        evicted = {address & ~15 for _, address, _ in b.evictions[eviction_start:]}
        assert evicted.intersection(conflicts), ("early-load dirty lines never evicted", b.evictions)
        for address in conflicts:
            for word in range(4):
                await b.read(address + 4 * word)
        # Continuous warm stores occupy every offered lookup slot. A returned
        # fill must force a bubble after at most three eligible competitors;
        # otherwise fixed core priority starves installation indefinitely.
        warm = BASE + 0x380
        cold = BASE + 0x390
        await b.send(warm, 0x11112222, 15, write=True)
        await b.drain()
        b.latency = 16
        await b.send(cold, 0x33334444, 15, write=True)
        due = await b.waiting_fill(cold)
        refused = []
        start = len(b.writes)
        while b.cycle <= due + 10:
            accepted = await b.tick((warm, 0xABC00000 + b.cycle, 15, 1, 0))
            if not accepted:
                refused.append(b.cycle - 1)
        installs = [row for row in b.writes[start:]
                    if row["data_address"] >> geometry.way_bits == geometry.set_of(cold)]
        assert len(installs) == 1, ("FILL_STARVATION", due, installs, b.trace[-16:])
        assert due < installs[0]["cycle"] <= due + 6, (
            "FILL_SERVICE_BOUND", due, installs[0], b.trace[-16:])
        assert refused, ("continuous traffic never backpressured", due, b.trace[-16:])
        await b.drain()
        await b.read(cold)
        await b.read(warm)
        # All four old fills are ready before a stream of fresh cold misses.
        # Reusing low-numbered entries must not starve any older ready owner.
        dut.install_ready.value = 0
        b.latency = 1
        old_lines = [BASE + 0x10000 + 16 * i for i in range(4)]
        for i, address in enumerate(old_lines):
            await b.send(address, 0xEFEF0000 + i, 15, write=True)
        for _ in range(8):
            await b.tick()
        assert not b.pending, ("all old fills must have returned", b.pending)
        start = len(b.writes)
        dut.install_ready.value = 1
        for i in range(64):
            address = BASE + 0x20000 + 16 * (8 + i % 48) + stride * (i // 48)
            await b.tick((address, 0xDCBA0000 + i, 15, 1, 0))
        serviced = {row["data_address"] >> geometry.way_bits for row in b.writes[start:]}
        old_sets = {geometry.set_of(address) for address in old_lines}
        assert old_sets <= serviced, ("OLD_FILL_STARVATION", old_sets, serviced, b.trace[-20:])
        await b.drain()
        for address in old_lines:
            await b.read(address)
        dut._log.info("TQ_FORWARDING PASS seed=175 cycles=%d coverage_cases=%d", b.cycle, len(b.cases))
    finally:
        (Path(os.environ["COCOTB_RESULTS_RELATIVE_TO"]) / "tq-forwarding.json").write_text(
            json.dumps(dict(cycles=b.cycle, cases=b.cases, responses=b.responses,
                            fills=b.fill_requests, trace=b.trace), indent=2) + "\n")
