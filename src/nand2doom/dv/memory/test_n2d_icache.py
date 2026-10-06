from __future__ import annotations

import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

from .cache_driver import LineResponder, Op, cpu_access, maintain, reset_cache, run_stream
from .cache_model import CacheModel


def _check_stream(oracle: CacheModel, completions, label: str) -> None:
    for done in completions:
        hits_before = oracle.hits
        expected = oracle.access(done.op.address)
        hit = oracle.hits > hits_before
        assert not done.error and done.data == expected, (
            f"{label}: address={done.op.address:#x} expected={expected:#010x} observed={done.data:#010x}"
        )
        if hit:
            assert done.latency == 1, f"{label}: hit at {done.op.address:#x} took {done.latency} edges"


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def icache_contract(dut):
    seed = int(os.environ.get("DV_SEED", "30"))
    rng = random.Random(seed)
    cocotb.start_soon(Clock(dut.clk_i, 40, unit="ns").start())
    memory = bytearray((index * 37 + 11) & 0xFF for index in range(0x8000))
    oracle = CacheModel(bytearray(memory), writable=False)
    responder = LineResponder(dut, memory)
    service = cocotb.start_soon(responder.run())
    await reset_cache(dut)

    addresses = [0x0000, 0x0004, 0x0008, 0x000C, 0x2000, 0x4000, 0x0000]
    for address in addresses:
        hits_before = oracle.hits
        expected = oracle.access(address)
        observed, error = await cpu_access(
            dut, address, expected_cycles=1 if oracle.hits > hits_before else None)
        assert not error and observed == expected, (
            f"read mismatch address={address:#x} expected={expected:#010x} observed={observed:#010x}"
        )

    actual = [(write, address, data) for write, address, data, _ in responder.transactions]
    assert actual == oracle.line_transactions
    assert oracle.hits == 3 and oracle.misses == 4

    # Back-to-back hits: one accept per cycle, each answered one edge later.
    stream = [Op(0x0000 + 4 * (i % 4)) for i in range(12)]
    _check_stream(oracle, await run_stream(dut, stream), "back-to-back hits")

    # Hit under refill ordering: a hit accepted on the edge that samples a
    # miss's refill response, alternating with further misses in other sets.
    stream = [Op(0x0100), Op(0x0004), Op(0x0200), Op(0x0104), Op(0x0300), Op(0x0208)]
    _check_stream(oracle, await run_stream(dut, stream), "hit under refill")
    actual = [(write, address, data) for write, address, data, _ in responder.transactions]
    assert actual == oracle.line_transactions

    assert not await maintain(dut)
    oracle.maintain()
    before = len(responder.transactions)
    expected = oracle.access(0x0004)
    observed, error = await cpu_access(dut, 0x0004)
    assert not error and observed == expected
    assert len(responder.transactions) == before + 1, "invalidate did not force a refill"

    _, error = await cpu_access(dut, 0x0400_0000, expected_cycles=1)
    assert error, "address above the 26-bit physical range must fail"
    _, error = await cpu_access(dut, 0x0000_0002, expected_cycles=1)
    assert error, "unaligned instruction request must fail"
    responder.fail_read_addresses.add(0x6000)
    _, error = await cpu_access(dut, 0x6000)
    assert error, "line refill error must reach the CPU response"
    responder.fail_read_addresses.clear()
    observed, error = await cpu_access(dut, 0x6000)
    assert not error and observed == oracle.access(0x6000)

    # An instruction request withdrawn before acceptance has no effect:
    # present it while maintenance holds ready low, then drop it.
    await FallingEdge(dut.clk_i)
    dut.maintenance_valid_i.value = 1
    dut.cpu_request_valid_i.value = 1
    dut.cpu_request_address_i.value = 0x7000
    await ReadOnly()
    assert not int(dut.cpu_request_ready_o.value), "maintenance must hold CPU ready low"
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.maintenance_valid_i.value = 0
    dut.cpu_request_valid_i.value = 0
    for _ in range(600):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        assert not int(dut.cpu_response_valid_o.value), "withdrawn request produced a response"
        if int(dut.maintenance_done_o.value):
            break
    else:
        raise AssertionError("maintenance did not complete within bound")
    oracle.maintain()

    # Random traffic under random line backpressure and request gaps.
    responder.rng = random.Random(seed + 1)
    responder.transactions.clear()
    oracle.line_transactions.clear()
    stream = [
        Op((rng.randrange(4) << 13) | (rng.randrange(4) << 4) | (rng.randrange(4) << 2))
        for _ in range(400)
    ]
    _check_stream(oracle, await run_stream(dut, stream, rng=rng, gap_probability=0.2), "random")
    actual = [(write, address, data) for write, address, data, _ in responder.transactions]
    assert actual == oracle.line_transactions
    service.cancel()
    cocotb.log.info("seed=%d hits=%d misses=%d line_transactions=%d", seed, oracle.hits, oracle.misses, len(responder.transactions))


class PrefetchMonitor:
    """Counts the prefetch event pulses and records accepted line requests
    as (address, prefetch-marked) pairs."""

    def __init__(self, dut) -> None:
        self.dut = dut
        self.issued = 0
        self.useful = 0
        self.dropped = 0
        self.requests: list[tuple[int, bool]] = []

    async def run(self) -> None:
        dut = self.dut
        while True:
            await FallingEdge(dut.clk_i)
            await ReadOnly()
            self.issued += int(dut.prefetch_issue_event_o.value)
            self.useful += int(dut.prefetch_useful_event_o.value)
            self.dropped += int(dut.prefetch_drop_event_o.value)
            if int(dut.line_request_valid_o.value) and int(dut.line_request_ready_i.value):
                self.requests.append((int(dut.line_request_address_o.value),
                                      bool(int(dut.line_request_prefetch_o.value))))

    def since(self, start: int) -> list[tuple[int, bool]]:
        return self.requests[start:]


async def _idle(dut, cycles: int) -> None:
    for _ in range(cycles):
        await RisingEdge(dut.clk_i)


async def _read(dut, oracle: bytearray, address: int, expected_cycles: int | None = None) -> None:
    observed, error = await cpu_access(dut, address, expected_cycles=expected_cycles)
    expected = int.from_bytes(oracle[address:address + 4], "little")
    assert not error and observed == expected, (
        f"address={address:#x} expected={expected:#010x} observed={observed:#010x}")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def icache_prefetch_contract(dut):
    """Directed next-line prefetch cases (memory/DV.md): buffer hit,
    adoption of an in-flight prefetch, a redirect while one is in flight,
    maintenance during a prefetch, then random traffic with event
    accounting."""
    seed = int(os.environ.get("DV_SEED", "30"))
    rng = random.Random(seed)
    cocotb.start_soon(Clock(dut.clk_i, 40, unit="ns").start())
    memory = bytearray((index * 37 + 11) & 0xFF for index in range(0x10000))
    responder = LineResponder(dut, memory)
    service = cocotb.start_soon(responder.run())
    monitor = PrefetchMonitor(dut)
    cocotb.start_soon(monitor.run())
    await reset_cache(dut)

    # Prefetch hit: the miss at 0x0000 prefetches 0x0010; once it lands, the
    # access to 0x0010 is served from the buffer without a line request,
    # installs the line (the next word hits) and prefetches 0x0020.
    start = len(monitor.requests)
    await _read(dut, memory, 0x0000)
    await _idle(dut, 12)
    assert monitor.since(start) == [(0x0000, False), (0x0010, True)], monitor.since(start)
    await _read(dut, memory, 0x0010, expected_cycles=3)
    await _read(dut, memory, 0x0014, expected_cycles=1)
    await _idle(dut, 12)
    assert monitor.since(start) == [(0x0000, False), (0x0010, True), (0x0020, True)]
    assert (monitor.issued, monitor.useful, monitor.dropped) == (2, 1, 0)

    # Adoption: with a slow line memory, 0x1010 is requested while its
    # prefetch is still outstanding; the demand takes over that transaction.
    # The unused 0x0020 buffer line is dropped when 0x1020 replaces it.
    responder.latency = 10
    start = len(monitor.requests)
    await _read(dut, memory, 0x1000)
    await _read(dut, memory, 0x1010)
    await _idle(dut, 20)
    assert monitor.since(start) == [(0x1000, False), (0x1010, True), (0x1020, True)], monitor.since(start)
    assert (monitor.issued, monitor.useful, monitor.dropped) == (4, 2, 1)
    await _read(dut, memory, 0x1018, expected_cycles=1)

    # Redirect: a branch to 0x5000 while the 0x2010 prefetch is outstanding.
    # The presented prefetch completes (the line contract holds requests),
    # the demand follows it, and 0x2010 is dropped when 0x5010 replaces it,
    # so a later 0x2010 access is an ordinary demand miss.
    start = len(monitor.requests)
    await _read(dut, memory, 0x2000)
    await _read(dut, memory, 0x5000)
    await _idle(dut, 20)
    assert monitor.since(start) == [(0x2000, False), (0x2010, True), (0x5000, False), (0x5010, True)]
    assert (monitor.issued, monitor.useful, monitor.dropped) == (6, 2, 3)
    start = len(monitor.requests)
    await _read(dut, memory, 0x2010)
    await _idle(dut, 20)
    assert monitor.since(start) == [(0x2010, False), (0x2020, True)]
    assert (monitor.issued, monitor.useful, monitor.dropped) == (7, 2, 4)

    # Invalidate during a prefetch: maintenance is accepted while the 0x3010
    # prefetch is outstanding, the buffered 0x2020 line and the late 0x3010
    # response are both dropped, and both lines are refetched afterwards.
    responder.latency = 30
    start = len(monitor.requests)
    await _read(dut, memory, 0x3000)
    await FallingEdge(dut.clk_i)
    dut.maintenance_valid_i.value = 1
    await ReadOnly()
    assert int(dut.maintenance_ready_o.value), "maintenance must not wait for a prefetch"
    assert int(dut.line_request_valid_o.value) or responder.pending is not None
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.maintenance_valid_i.value = 0
    for _ in range(600):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        if int(dut.maintenance_done_o.value):
            break
    else:
        raise AssertionError("maintenance did not complete within bound")
    await _idle(dut, 40)
    assert (monitor.issued, monitor.useful, monitor.dropped) == (8, 2, 6)
    responder.latency = 2
    await _read(dut, memory, 0x3010)
    await _read(dut, memory, 0x3000)
    await _idle(dut, 12)
    assert monitor.since(start) == [(0x3000, False), (0x3010, True), (0x3010, False),
                                    (0x3020, True), (0x3000, False), (0x3010, True)]

    # Halt-style maintenance against a prefetch the memory never accepts:
    # maintenance is ready at once and completes in the bounded walk while
    # the prefetch stays presented and unchanged; the late response is
    # dropped and the line is fetched again afterwards.
    fixed_ready = responder._ready
    responder._ready = lambda: not int(dut.line_request_prefetch_o.value) and fixed_ready()
    start = len(monitor.requests)
    before = (monitor.issued, monitor.useful, monitor.dropped)
    await _read(dut, memory, 0x7000)
    await _idle(dut, 8)
    await FallingEdge(dut.clk_i)
    held = (int(dut.line_request_valid_o.value), int(dut.line_request_prefetch_o.value),
            int(dut.line_request_address_o.value))
    assert held == (1, 1, 0x7010), held
    dut.maintenance_valid_i.value = 1
    await ReadOnly()
    assert int(dut.maintenance_ready_o.value), "maintenance must not wait for a held prefetch"
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.maintenance_valid_i.value = 0
    for walk in range(600):
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        assert (int(dut.line_request_valid_o.value), int(dut.line_request_prefetch_o.value),
                int(dut.line_request_address_o.value)) == held, "held prefetch changed"
        if int(dut.maintenance_done_o.value):
            break
    else:
        raise AssertionError("maintenance did not complete within bound")
    assert walk <= 514, walk
    responder._ready = fixed_ready
    await _idle(dut, 12)
    await _read(dut, memory, 0x7010)
    await _idle(dut, 12)
    assert monitor.since(start) == [(0x7000, False), (0x7010, True), (0x7010, False), (0x7020, True)]
    # 0x3010 was the buffered line: one drop at the walk, one for 0x7010.
    assert (monitor.issued - before[0], monitor.useful - before[1],
            monitor.dropped - before[2]) == (2, 0, 2)

    # Random traffic over a few sequential lines per set group, with random
    # line latency/backpressure and request gaps: data matches memory and
    # every issued prefetch is eventually useful or dropped.
    responder.rng = random.Random(seed + 1)
    stream = []
    for _ in range(120):
        base = (rng.randrange(8) << 12) | (rng.randrange(4) << 4)
        stream += [Op(base + 4 * word) for word in range(rng.randrange(1, 9))]
    completions = await run_stream(dut, stream, rng=rng, gap_probability=0.2)
    for done in completions:
        address = done.op.address
        expected = int.from_bytes(memory[address:address + 4], "little")
        assert not done.error and done.data == expected, (
            f"random: address={address:#x} expected={expected:#010x} observed={done.data:#010x}")
    await _idle(dut, 40)
    assert not await maintain(dut)
    await _idle(dut, 4)
    assert monitor.issued == monitor.useful + monitor.dropped, (
        monitor.issued, monitor.useful, monitor.dropped)
    assert monitor.useful > 0 and all(address % 16 == 0 for address, _ in monitor.requests)
    service.cancel()
    cocotb.log.info("seed=%d prefetch issued=%d useful=%d dropped=%d line_requests=%d",
                    seed, monitor.issued, monitor.useful, monitor.dropped, len(monitor.requests))
