from __future__ import annotations

import os
import random

import cocotb
from cocotb.clock import Clock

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


@cocotb.test(timeout_time=3000, timeout_unit="us")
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
    await reset_cache(dut)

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
