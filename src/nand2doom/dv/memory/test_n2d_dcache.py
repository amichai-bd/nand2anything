from __future__ import annotations

import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

from .cache_driver import LineResponder, Op, cpu_access, maintain, reset_cache, run_stream
from .cache_model import CacheModel, read_word


def _check_stream(oracle: CacheModel, completions, label: str) -> None:
    for done in completions:
        op = done.op
        hits_before = oracle.hits
        expected = oracle.access(
            op.address, write=op.write, write_data=op.write_data, byte_enable=op.byte_enable
        )
        hit = oracle.hits > hits_before
        assert not done.error and done.data == expected, (
            f"{label}: write={op.write} address={op.address:#x} "
            f"expected={expected:#010x} observed={done.data:#010x}"
        )
        if hit:
            assert done.latency == 1, f"{label}: hit at {op.address:#x} took {done.latency} edges"


def _transactions(responder: LineResponder) -> list[tuple[bool, int, int]]:
    return [(wr, addr, payload) for wr, addr, payload, _ in responder.transactions]


def _check_transactions(responder: LineResponder, oracle: CacheModel, label: str) -> None:
    actual = _transactions(responder)
    expected = oracle.line_transactions
    for index, (seen, wanted) in enumerate(zip(actual, expected)):
        assert seen == wanted, (
            f"{label}: line transaction {index} differs: observed=(write={seen[0]}, "
            f"address={seen[1]:#x}, data={seen[2]:#034x}) expected=(write={wanted[0]}, "
            f"address={wanted[1]:#x}, data={wanted[2]:#034x})"
        )
    assert len(actual) == len(expected), (
        f"{label}: {len(actual)} line transactions, oracle expects {len(expected)}"
    )


SET_COUNT = 512
# Documented healthy-path Halt walk slot per way/set entry (memory/MAS.md).
WALK_SLOT_CLOCKS = 24


async def _reset_and_sweep(dut, *, present: int | None = None) -> None:
    """Reset, then prove the metadata sweep: request and maintenance ready
    stay low for exactly one clock per set. With present set, a load of that
    address is held valid through the sweep; it must not be accepted early
    and completes before this returns."""
    await reset_cache(dut)
    if present is not None:
        dut.cpu_request_valid_i.value = 1
        dut.cpu_request_address_i.value = present
        dut.cpu_request_write_i.value = 0
    low = 0
    while True:
        await ReadOnly()
        if int(dut.cpu_request_ready_o.value) or int(dut.maintenance_ready_o.value):
            break
        await RisingEdge(dut.clk_i)
        low += 1
        assert low <= SET_COUNT, "D-cache metadata sweep did not finish"
    assert low == SET_COUNT, f"metadata sweep held ready low {low} clocks, expected {SET_COUNT}"
    if present is not None:
        await RisingEdge(dut.clk_i)
        await FallingEdge(dut.clk_i)
        dut.cpu_request_valid_i.value = 0
        for _ in range(40):
            await ReadOnly()
            if int(dut.cpu_response_valid_o.value):
                break
            await RisingEdge(dut.clk_i)
        else:
            raise AssertionError("request held through the sweep got no response")
        await FallingEdge(dut.clk_i)


async def _maintain_cycles(dut, *, limit: int) -> tuple[bool, int]:
    """Maintenance from acceptance to the done pulse, in rising edges."""
    await FallingEdge(dut.clk_i)
    dut.maintenance_valid_i.value = 1
    while True:
        await ReadOnly()
        accepted = int(dut.maintenance_ready_o.value)
        await RisingEdge(dut.clk_i)
        if accepted:
            break
        await FallingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.maintenance_valid_i.value = 0
    for cycles in range(1, limit + 1):
        await ReadOnly()
        if int(dut.maintenance_done_o.value):
            error = bool(int(dut.maintenance_error_o.value))
            await FallingEdge(dut.clk_i)
            return error, cycles
        await RisingEdge(dut.clk_i)
    raise AssertionError("maintenance did not complete within bound")


def _plru_line(tag: int) -> int:
    # Every tag of the replacement-order checks maps to set 0x50.
    return (tag << 13) | 0x500


# Hand-derived replacement traces for set 0x50, independent of the oracle:
# (operation, expected new (write, address) line transactions). In the
# four-way trace, the miss after "hit 0" evicts tag 2 where true LRU would
# evict tag 1, and dirty victims leave in tree-PLRU order.
_PLRU_TRACES = {
    2: [
        (Op(_plru_line(0)), [(False, 0)]),
        (Op(_plru_line(1)), [(False, 1)]),
        (Op(_plru_line(0)), []),
        (Op(_plru_line(1), True, 0x1111_0001, 0b1111), []),
        (Op(_plru_line(2)), [(False, 2)]),           # victim tag 0 (way 0)
        (Op(_plru_line(3)), [(True, 1), (False, 3)]),  # dirty tag 1 (way 1)
        (Op(_plru_line(2)), []),
        (Op(_plru_line(3)), []),
    ],
    4: [
        (Op(_plru_line(0)), [(False, 0)]),
        (Op(_plru_line(1)), [(False, 1)]),
        (Op(_plru_line(2)), [(False, 2)]),
        (Op(_plru_line(3)), [(False, 3)]),             # all four ways full
        (Op(_plru_line(0)), []),
        (Op(_plru_line(4)), [(False, 4)]),             # victim tag 2 (way 2)
        (Op(_plru_line(1), True, 0x1111_0001, 0b1111), []),
        (Op(_plru_line(3), True, 0x3333_0003, 0b1111), []),
        (Op(_plru_line(5)), [(False, 5)]),             # victim tag 0 (way 0)
        (Op(_plru_line(6)), [(False, 6)]),             # victim tag 4 (way 2)
        (Op(_plru_line(7)), [(True, 1), (False, 7)]),  # dirty tag 1 (way 1)
        (Op(_plru_line(4)), [(True, 3), (False, 4)]),  # dirty tag 3 (way 3)
        (Op(_plru_line(5)), []),
        (Op(_plru_line(6)), []),
        (Op(_plru_line(7)), []),
        (Op(_plru_line(4)), []),
    ],
}


@cocotb.test(timeout_time=20000, timeout_unit="us")
async def dcache_contract(dut):
    seed = int(os.environ.get("DV_SEED", "30"))
    rng = random.Random(seed)
    ways = int(dut.WAYS.value)
    assert ways in _PLRU_TRACES, f"unsupported D-cache WAYS={ways}"
    cocotb.log.info("D-cache geometry: %d ways, %d KiB", ways, ways * 8)
    cocotb.start_soon(Clock(dut.clk_i, 40, unit="ns").start())
    initial = bytearray((index * 19 + 3) & 0xFF for index in range(0x10000))
    memory = bytearray(initial)
    oracle = CacheModel(bytearray(initial), writable=True, ways=ways)
    responder = LineResponder(dut, memory, latency=3)
    service = cocotb.start_soon(responder.run())
    await _reset_and_sweep(dut)

    operations = [
        (False, 0x0010, 0, 0),
        (False, 0x0014, 0, 0),
        (True, 0x0014, 0xA1B2_C3D4, 0b0101),
        (False, 0x0014, 0, 0),
        (True, 0x2010, 0x5566_7788, 0b1111),
        (True, 0x4010, 0xDEAD_BEEF, 0b1111),
        (False, 0x0014, 0, 0),
        (True, 0x0300, 0x0000_0011, 0b0001),
        (True, 0x0301, 0x0000_2200, 0b0010),
        (True, 0x0302, 0x4433_0000, 0b1100),
        (False, 0x0300, 0, 0),
        # A different set proves clean-victim replacement independently.
        (False, 0x0100, 0, 0),
        (False, 0x2100, 0, 0),
        (False, 0x4100, 0, 0),
    ]
    for write, address, data, byte_enable in operations:
        hits_before = oracle.hits
        expected = oracle.access(
            address, write=write, write_data=data, byte_enable=byte_enable
        )
        observed, error = await cpu_access(
            dut, address, write=write, write_data=data, byte_enable=byte_enable,
            expected_cycles=1 if oracle.hits > hits_before else None,
        )
        assert not error and observed == expected, (
            f"access mismatch write={write} address={address:#x} expected={expected:#010x} observed={observed:#010x}"
        )
        actual = [(wr, addr, payload) for wr, addr, payload, _ in responder.transactions]
        assert actual == oracle.line_transactions

    assert oracle.access(0x0300) == 0x4433_2211
    observed, error = await cpu_access(dut, 0x0300)
    assert not error and observed == 0x4433_2211

    # Back-to-back store-then-load on the same line and set: each load is
    # accepted on the edge that writes the preceding store hit, so it reads
    # the old RAM word and must take the forwarded line. Way one of set 0x30
    # (0x2300) and way zero (0x0300) are interleaved to prove the record is
    # way-specific, and a store pair checks store-after-store merging.
    stream = [
        Op(0x2300), Op(0x0304),
        Op(0x0300, True, 0x0000_00AA, 0b0001), Op(0x0300),
        Op(0x0304, True, 0x1234_5678, 0b1111), Op(0x0300),
        Op(0x0304), Op(0x2300, True, 0x9900_0000, 0b1000), Op(0x0304),
        Op(0x2300), Op(0x0308, True, 0x0000_BB00, 0b0010),
        Op(0x0308, True, 0x00CC_0000, 0b0100), Op(0x0308), Op(0x2304),
    ]
    _check_stream(oracle, await run_stream(dut, stream), "store-then-load")
    _check_transactions(responder, oracle, "store-then-load")

    # Back-to-back hits and hit-under-refill ordering: a hit is accepted on
    # the edge that samples a refill (and a dirty writeback) completion.
    stream = [Op(0x0010 + 4 * (i % 4)) for i in range(8)]
    stream += [Op(0x6010), Op(0x0300), Op(0x4300), Op(0x0304),
               Op(0x2018, True, 0x0BAD_F00D, 0b1111), Op(0x2018)]
    _check_stream(oracle, await run_stream(dut, stream), "hit under refill")
    _check_transactions(responder, oracle, "hit under refill")

    # Replacement order, dirty-victim writeback and an all-ways-full set,
    # against the hand-derived trace as well as the oracle.
    for op, wanted in _PLRU_TRACES[ways]:
        before = len(responder.transactions)
        hits_before = oracle.hits
        expected = oracle.access(op.address, write=op.write, write_data=op.write_data,
                                 byte_enable=op.byte_enable)
        observed, error = await cpu_access(
            dut, op.address, write=op.write, write_data=op.write_data,
            byte_enable=op.byte_enable,
            expected_cycles=1 if oracle.hits > hits_before else None)
        assert not error and observed == expected, f"PLRU trace at {op.address:#x}"
        seen = [(wr, addr) for wr, addr, _ in _transactions(responder)[before:]]
        assert seen == [(wr, _plru_line(tag)) for wr, tag in wanted], (
            f"PLRU trace at {op.address:#x}: line transactions {seen}")
    _check_transactions(responder, oracle, "replacement order")

    # Every way of set 0x50 dirty: the maintenance walk below must write all
    # of them back, in way order, and invalidate the set.
    resident = [_plru_line(tag) for tag in ((2, 3) if ways == 2 else (5, 7, 6, 4))]
    for way, address in enumerate(resident):
        expected = oracle.access(address + 4, write=True, write_data=0x5A00_0000 | way,
                                 byte_enable=0b1111)
        observed, error = await cpu_access(dut, address + 4, write=True,
                                           write_data=0x5A00_0000 | way,
                                           byte_enable=0b1111, expected_cycles=1)
        assert not error and observed == expected
    walk_start = len(responder.transactions)

    oracle.maintain()
    assert not await maintain(dut)
    actual = [(wr, addr, payload) for wr, addr, payload, _ in responder.transactions]
    assert actual == oracle.line_transactions
    assert memory == oracle.memory, "flush did not make dirty bytes visible in line memory"
    set_50 = [addr for wr, addr, _ in actual[walk_start:] if wr and (addr >> 4) & 0x1FF == 0x50]
    assert set_50 == resident, f"dirty set 0x50 walk order {[hex(a) for a in set_50]}"
    for way, address in enumerate(resident):
        assert read_word(memory, address + 4) == 0x5A00_0000 | way
    before = len(responder.transactions)
    for address in resident:
        assert (await cpu_access(dut, address))[0] == oracle.access(address)
    assert len(responder.transactions) == before + len(resident), "set 0x50 was not invalidated"
    assert read_word(memory, 0x2010) == 0x5566_7788
    assert read_word(memory, 0x4010) == 0xDEAD_BEEF

    before = len(responder.transactions)
    expected = oracle.access(0x4010)
    observed, error = await cpu_access(dut, 0x4010)
    assert not error and observed == expected
    assert len(responder.transactions) == before + 1, "maintenance did not invalidate the D-cache"

    expected = oracle.access(0x0700, write=True, write_data=0xCAFE_BABE, byte_enable=0xF)
    observed, error = await cpu_access(
        dut, 0x0700, write=True, write_data=0xCAFE_BABE, byte_enable=0xF
    )
    assert not error and observed == expected
    responder.fail_write_addresses.add(0x0700)
    assert await maintain(dut), "maintenance writeback error was not reported"
    assert read_word(memory, 0x0700) != 0xCAFE_BABE
    responder.fail_write_addresses.clear()
    assert not await maintain(dut), "retry after maintenance error did not complete"
    oracle.maintain()
    assert read_word(memory, 0x0700) == 0xCAFE_BABE, "failed writeback was not retryable"

    _, error = await cpu_access(dut, 0x0400_0000)
    assert error
    responder.fail_read_addresses.add(0x6000)
    _, error = await cpu_access(dut, 0x6000)
    assert error, "line refill error must reach the CPU response"
    responder.fail_read_addresses.clear()
    observed, error = await cpu_access(dut, 0x6000)
    assert not error and observed == oracle.access(0x6000)

    await _setword_cases(dut, rng, responder, oracle, memory, ways)

    # Random traffic under random line backpressure, latency and request
    # gaps, then maintenance after traffic must publish every dirty byte.
    # The injected failures above are logged by the responder but not by the
    # oracle, so the transaction comparison restarts here.
    responder.rng = random.Random(seed + 1)
    responder.transactions.clear()
    oracle.line_transactions.clear()
    stream = []
    for _ in range(500):
        # Six tags over four sets overflow four ways as well as two.
        address = (rng.randrange(6) << 13) | (rng.randrange(4) << 4) | (rng.randrange(4) << 2)
        if rng.random() < 0.4:
            byte_enable = rng.choice((0b0001, 0b0010, 0b0100, 0b1000, 0b0011, 0b1100, 0b1111))
            stream.append(Op(address, True, rng.getrandbits(32), byte_enable))
        else:
            stream.append(Op(address))
    _check_stream(oracle, await run_stream(dut, stream, rng=rng, gap_probability=0.2), "random")
    _check_transactions(responder, oracle, "random traffic")
    oracle.maintain()
    assert not await maintain(dut)
    _check_transactions(responder, oracle, "maintenance after traffic")
    assert memory == oracle.memory, "maintenance after random traffic lost dirty bytes"
    service.cancel()
    cocotb.log.info("seed=%d hits=%d misses=%d line_transactions=%d", seed, oracle.hits, oracle.misses, len(responder.transactions))


async def _setword_cases(dut, rng: random.Random, responder: LineResponder,
                         oracle: CacheModel, memory: bytearray, ways: int) -> None:
    """Per-set metadata word: same-set hazards, dirty eviction, the halt walk
    budget and the reset sweep. The injected failures before this are not in
    the oracle's log, so both logs restart here and again on return."""
    responder.transactions.clear()
    responder.prefetches.clear()
    oracle.line_transactions.clear()
    # Same-set back-to-back hazards. Every request after the first is
    # accepted on the edge that writes the previous hit's word (dirty and
    # PLRU) or follows an install, so a lost forward shows up as a wrong
    # victim, a missing or extra writeback, or wrong data. Pinned to one
    # set with WAYS + 2 tags, with no request gaps.
    def same_set(tag: int, word: int = 0) -> int:
        return (tag << 13) | 0x0A00 | (word << 2)

    stream = [Op(same_set(tag)) for tag in range(ways)]            # fill every way
    stream += [Op(same_set(tag), True, 0xD1D1_0000 | tag, 0b1111)  # store hit per way
               for tag in range(ways)]
    stream += [Op(same_set(1)),                                      # load hit
               Op(same_set(ways)),                                   # miss: dirty eviction
               Op(same_set(ways), True, 0x0000_0E0E, 0b0011),        # store hit on the install
               Op(same_set(ways, 1))]                                # load hit, same line
    for _ in range(300):
        address = same_set(rng.randrange(ways + 2), rng.randrange(4))
        if rng.random() < 0.4:
            stream.append(Op(address, True, rng.getrandbits(32), rng.choice((0b0001, 0b1111))))
        else:
            stream.append(Op(address))
    before = len(responder.transactions)
    _check_stream(oracle, await run_stream(dut, stream), "same-set hazards")
    _check_transactions(responder, oracle, "same-set hazards")
    assert _transactions(responder)[before + ways][0], "the miss did not evict a dirty line"
    evictions = sum(w for w, _, _ in _transactions(responder)[before:])
    assert evictions > 20, f"same-set stream evicted only {evictions} dirty lines"
    oracle.maintain()
    assert not await maintain(dut)
    assert memory == oracle.memory, "maintenance after same-set hazards lost dirty bytes"

    # Halt dirty walk within the documented budget: a clean walk is one
    # entry per clock plus its read cycle and the registered done pulse, and
    # a walk with every entry dirty stays within WALK_SLOT_CLOCKS per entry.
    entries = ways * SET_COUNT
    error, cycles = await _maintain_cycles(dut, limit=entries + 16)
    assert not error and cycles == entries + 2, f"clean walk took {cycles} clocks"
    stream = [Op((tag << 13) | (index << 4), True, (tag << 16) | index, 0b1111)
              for tag in range(ways) for index in range(SET_COUNT)]
    _check_stream(oracle, await run_stream(dut, stream), "fill dirty")
    before = len(responder.transactions)
    oracle.maintain()
    error, cycles = await _maintain_cycles(dut, limit=entries * WALK_SLOT_CLOCKS)
    assert not error, "dirty walk reported an error"
    assert len(responder.transactions) - before == entries, "dirty walk missed entries"
    assert memory == oracle.memory, "dirty walk lost bytes"
    cocotb.log.info("halt walk: %d dirty entries in %d clocks (budget %d)",
                    entries, cycles, entries * WALK_SLOT_CLOCKS)
    _check_transactions(responder, oracle, "dirty walk")

    # Reset clears every word. A dirty resident line is forgotten (no
    # writeback); an invalidate requested during the sweep waits for it and
    # then walks a clean cache; a load held through the sweep refills.
    await cpu_access(dut, 0x0A10, write=True, write_data=0x5EED_0001, byte_enable=0b1111)
    before = len(responder.transactions)
    await reset_cache(dut)
    dut.maintenance_valid_i.value = 1
    held = 0
    while True:
        await ReadOnly()
        if int(dut.maintenance_ready_o.value):
            break
        await RisingEdge(dut.clk_i)
        held += 1
        assert held <= SET_COUNT, "maintenance never became ready after reset"
    assert held == SET_COUNT, f"maintenance accepted after {held} sweep clocks"
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.maintenance_valid_i.value = 0
    for _ in range(entries + 16):
        await ReadOnly()
        if int(dut.maintenance_done_o.value):
            assert not int(dut.maintenance_error_o.value)
            break
        await RisingEdge(dut.clk_i)
    else:
        raise AssertionError("maintenance during the sweep did not complete")
    await FallingEdge(dut.clk_i)
    assert len(responder.transactions) == before, "reset, sweep or clean walk issued line traffic"
    await _reset_and_sweep(dut, present=0x0A10)
    assert _transactions(responder)[before:] == [(False, 0x0A10 & ~0xF, 0)], (
        "load held through the sweep did not refill exactly once")
    observed, error = await cpu_access(dut, 0x0A10, expected_cycles=1)
    assert not error and observed == read_word(memory, 0x0A10) != 0x5EED_0001
    # The oracle restarts from reset too: empty sets, then that refill.
    fresh = CacheModel(oracle.memory, writable=True, ways=ways)
    oracle.entries, oracle.plru = fresh.entries, fresh.plru
    oracle.access(0x0A10)
    oracle.access(0x0A10)
    oracle.line_transactions.clear()
    responder.transactions.clear()
    responder.prefetches.clear()


async def _count_prefetch_events(dut, counts: dict[str, int]) -> None:
    while True:
        await FallingEdge(dut.clk_i)
        for name in counts:
            counts[name] += int(getattr(dut, f"prefetch_{name}_event_o").value)


def _check_demand_traffic(responder: LineResponder, oracle: CacheModel, label: str) -> int:
    """The cache's demand line traffic is the oracle's, less refills served
    from the prefetch buffer; return how many refills the buffer served."""
    demand = [t for t, pf in zip(_transactions(responder), responder.prefetches) if not pf]
    prefetched = {addr for (_, addr, _), pf in zip(_transactions(responder), responder.prefetches)
                  if pf}
    for (write, addr, _), pf in zip(_transactions(responder), responder.prefetches):
        assert not (pf and write), f"{label}: prefetch write at {addr:#x}"
    index = 0
    served = 0
    for wanted in oracle.line_transactions:
        if index < len(demand) and demand[index] == wanted:
            index += 1
            continue
        assert not wanted[0] and wanted[1] in prefetched, (
            f"{label}: oracle transaction (write={wanted[0]}, address={wanted[1]:#x}) "
            f"missing at demand index {index}")
        served += 1
    assert index == len(demand), f"{label}: {len(demand) - index} unexpected demand transactions"
    return served


async def _settle(dut, cycles: int = 12) -> None:
    for _ in range(cycles):
        await RisingEdge(dut.clk_i)


@cocotb.test(timeout_time=3000, timeout_unit="us")
async def dcache_prefetch_contract(dut):
    """Next-line prefetch: buffer hits, store coherence, writeback and
    maintenance drops, and data and demand traffic equal to the plain cache."""
    seed = int(os.environ.get("DV_SEED", "30"))
    rng = random.Random(seed)
    ways = int(dut.WAYS.value)
    lines = int(dut.PREFETCH_LINES.value)
    assert lines in (1, 2), f"prefetch target needs PREFETCH_LINES 1 or 2, not {lines}"
    cocotb.log.info("D-cache geometry: %d ways, %d prefetch buffer lines", ways, lines)
    cocotb.start_soon(Clock(dut.clk_i, 40, unit="ns").start())
    initial = bytearray((index * 23 + 5) & 0xFF for index in range(0x20000))
    memory = bytearray(initial)
    oracle = CacheModel(bytearray(initial), writable=True, ways=ways)
    responder = LineResponder(dut, memory, latency=3)
    service = cocotb.start_soon(responder.run())
    await _reset_and_sweep(dut)
    counts = {"issue": 0, "useful": 0, "drop": 0}
    cocotb.start_soon(_count_prefetch_events(dut, counts))

    def prefetch_addresses() -> list[int]:
        return [addr for (_, addr, _), pf in zip(_transactions(responder), responder.prefetches)
                if pf]

    async def access(address: int, *, write: bool = False, data: int = 0,
                     byte_enable: int = 0, latency: int | None = None) -> None:
        expected = oracle.access(address, write=write, write_data=data, byte_enable=byte_enable)
        observed, error = await cpu_access(dut, address, write=write, write_data=data,
                                           byte_enable=byte_enable, expected_cycles=latency)
        assert not error and observed == expected, (
            f"write={write} address={address:#x} expected={expected:#010x} "
            f"observed={observed:#010x}")

    # A demand miss refills its line and then prefetches the next one.
    await access(0x1000)
    await _settle(dut)
    assert _transactions(responder) == [(False, 0x1000, 0), (False, 0x1010, 0)]
    assert responder.prefetches == [False, True]
    assert counts["issue"] == 1

    # Prefetch hit: the buffered line installs without a line request and
    # responds three edges after acceptance, then prefetches the next line.
    before = len(responder.transactions)
    await access(0x1014, latency=3)
    # Back-to-back: the next line's prefetch is still in flight; the miss
    # waits for it and is served from the buffer, not by a second read.
    await access(0x1020)
    await access(0x1024, latency=1)
    await _settle(dut)
    assert _transactions(responder)[before:] == [(False, 0x1020, 0), (False, 0x1030, 0)]
    assert responder.prefetches[before:] == [True, True]
    assert counts["useful"] == 2 and counts["issue"] == 3, counts

    # Prefetch then store: a store to a buffered line installs it with the
    # store merged; the line is dirty and a later load and flush see it.
    await access(0x1034, write=True, data=0xA5A5_5A5A, byte_enable=0b1111, latency=3)
    await access(0x1034, latency=1)
    await access(0x1036, write=True, data=0x00C3_0000, byte_enable=0b0100, latency=1)
    await access(0x1034, latency=1)
    _check_demand_traffic(responder, oracle, "prefetch then store")

    oracle.maintain()
    assert not await maintain(dut)
    assert memory == oracle.memory, "flush lost a store to a prefetched line"
    await _settle(dut)

    # A stale buffered copy: line C is dirty in the cache when its previous
    # line's miss prefetches C from memory. Evicting C writes it back and
    # must drop that copy, so the next miss on C reads the written-back line.
    line_c = 0x0500
    others = [(tag << 13) | line_c for tag in range(1, ways + 1)]
    await access(line_c + 4, write=True, data=0xC0DE_0001, byte_enable=0b1111)
    for address in others[:-1]:
        await access(address)
    await access(line_c - 0x10)
    await _settle(dut)
    assert prefetch_addresses()[-1] == line_c, "previous-line miss did not prefetch line C"
    drops = counts["drop"]
    before = len(responder.transactions)
    await access(others[-1])  # evicts dirty line C (tree PLRU after C, others)
    await _settle(dut)
    assert (True, line_c) in [(w, a) for (w, a, _) in _transactions(responder)[before:]], (
        "line C was not written back")
    assert counts["drop"] > drops, "writeback did not drop the buffered copy of line C"
    before = len(responder.transactions)
    await access(line_c + 4)
    assert (False, line_c, 0) in _transactions(responder)[before:], (
        "line C was served from a stale prefetch buffer")
    _check_demand_traffic(responder, oracle, "stale copy")

    # Maintenance while a prefetch is in flight discards its response, and
    # maintenance after a prefetch completed clears the buffer.
    for address, settle in ((0x3000, 0), (0x5000, 12)):
        oracle.maintain()
        assert not await maintain(dut)
        await _settle(dut)
        await access(address)
        await _settle(dut, settle)
        drops = counts["drop"]
        oracle.maintain()
        assert not await maintain(dut)
        await _settle(dut)
        assert prefetch_addresses()[-1] == address + 0x10
        assert counts["drop"] == drops + 1, f"maintenance after {address:#x} dropped no line"
        before = len(responder.transactions)
        await access(address + 0x10)
        assert _transactions(responder)[before] == (False, address + 0x10, 0), (
            f"line {address + 0x10:#x} was served from the buffer after maintenance")
        assert not responder.prefetches[before]
    _check_demand_traffic(responder, oracle, "maintenance")

    # Random mostly-sequential traffic over a few streams, with stores,
    # random line backpressure and latency, and maintenance in between.
    responder.rng = random.Random(seed + 1)
    for phase in range(3):
        stream = []
        cursors = [rng.randrange(0x400) << 4 for _ in range(3)]
        for _ in range(400):
            pick = rng.randrange(3)
            if rng.random() < 0.1:
                cursors[pick] = rng.randrange(0x1000) << 4
            elif rng.random() < 0.3:
                cursors[pick] = (cursors[pick] + 0x10) & 0xFFF0
            address = cursors[pick] | (rng.randrange(4) << 2)
            if rng.random() < 0.35:
                byte_enable = rng.choice((0b0001, 0b0010, 0b0100, 0b1000, 0b0011, 0b1100, 0b1111))
                stream.append(Op(address, True, rng.getrandbits(32), byte_enable))
            else:
                stream.append(Op(address))
        for done in await run_stream(dut, stream, rng=rng, gap_probability=0.2):
            op = done.op
            expected = oracle.access(op.address, write=op.write, write_data=op.write_data,
                                     byte_enable=op.byte_enable)
            assert not done.error and done.data == expected, (
                f"random {phase}: write={op.write} address={op.address:#x} "
                f"expected={expected:#010x} observed={done.data:#010x}")
        oracle.maintain()
        assert not await maintain(dut)
        assert memory == oracle.memory, f"random {phase}: maintenance lost dirty bytes"
    await _settle(dut)
    served = _check_demand_traffic(responder, oracle, "random")
    issued = responder.prefetches.count(True)
    assert counts["issue"] == issued, f"issue events {counts['issue']} != prefetches {issued}"
    assert counts["useful"] == served, f"useful events {counts['useful']} != buffer refills {served}"
    # After the final maintenance every issued line was used or dropped.
    assert counts["useful"] + counts["drop"] == issued, counts
    assert served > 100, f"random traffic used only {served} prefetched lines"
    service.cancel()
    cocotb.log.info("seed=%d hits=%d misses=%d prefetches=%d useful=%d dropped=%d",
                    seed, oracle.hits, oracle.misses, issued, counts["useful"], counts["drop"])
