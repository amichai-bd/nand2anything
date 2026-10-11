"""Independent integer oracle and ownership checks for the canonical M unit."""

import json
import os
from pathlib import Path
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer


@cocotb.test(timeout_time=1_600_000, timeout_unit="ns")
async def muldiv_arithmetic(dut):
    dut.force_hold.value = 0
    dut.rst.value = 1
    dut.load_we.value = 0
    dut.load_index.value = 0
    dut.load_word.value = 0
    dut.unit_rst.value = 1
    dut.unit_req.value = 0
    dut.unit_ready.value = 0
    dut.unit_kill.value = 0
    dut.unit_op.value = 0
    dut.unit_a.value = 0
    dut.unit_b.value = 0
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    await Timer(400, unit="ns")
    import random

    seed = int(os.environ.get("DV_SEED", "101"))
    rng = random.Random(seed)
    mask = (1 << 32) - 1

    def signed(x):
        return x - (1 << 32) if x >> 31 else x

    def oracle(op, a, b):
        aa = signed(a) if op in (2, 3, 5, 7) else a
        bb = signed(b) if op in (2, 5, 7) else b
        if op < 5:
            return (aa * bb >> (0 if op == 1 else 32)) & mask
        if b == 0:
            return mask if op in (5, 6) else a
        q = abs(aa) // abs(bb)
        if (aa < 0) != (bb < 0):
            q = -q
        return (q if op in (5, 6) else aa - q * bb) & mask

    await FallingEdge(dut.clk)
    dut.unit_rst.value = 0
    edge = [0, 1, 2, 0x7FFFFFFF, 0x80000000, 0x80000001, 0xFFFFFFFE, 0xFFFFFFFF]
    vectors = [(op, a, b) for op in range(1, 9) for a in edge for b in edge]
    vectors += [
        (rng.randrange(1, 9), rng.getrandbits(32), rng.getrandbits(32))
        for _ in range(256)
    ]
    vectors += [
        (6, 0xFEDCBA98, 17), (8, 0xFEDCBA98, 17), (6, 0xFEDCBA98, 17),
        (5, 0xFEDCBA98, 17), (7, 0xFEDCBA98, 17),  # signedness miss, then hit
        (7, 0xFEDCBA97, 17), (5, 0xFEDCBA97, 18),  # each operand misses
        (8, 1234567, 255), (6, 1234567, 255),      # REMU then DIVU
        (1, 7, 9), (8, 1234567, 255),             # intervening MUL preserves it
        (5, (-1234567) & mask, 255), (2, 7, 9),  # negative divide, positive MULH
        (7, (-1234567) & mask, 255), (5, (-1234567) & mask, 255),
        (5, 1234567, 255), (2, mask, 9),          # positive divide, negative MULH
        (7, 1234567, 255), (5, 1234567, 255),
        (5, 0x80000000, 0xFFFFFFFF), (7, 0x80000000, 0xFFFFFFFF),
        (5, 0xFFFFFFFD, 0), (7, 0xFFFFFFFD, 0),
    ]
    # Every possible significant-width difference, with powers and neighbors.
    vectors += [(op, a, b) for op in (5, 6, 7, 8)
                for width in range(32) for a in (1 << width, (1 << width) - 1)
                for b in (1, 1 << width)]
    latencies = {}
    cached = None

    def expected_latency(op, a, b, previous):
        if op < 5:
            return 2
        key = (a, b, op in (5, 7))
        if key == previous or b == 0:
            return 1
        aa, bb = (abs(signed(a)), abs(signed(b))) if key[2] else (a, b)
        if aa == 0 or aa.bit_length() < bb.bit_length():
            return 2
        return 2 + aa.bit_length() - bb.bit_length() + 1

    for op, a, b in vectors:
        dut.unit_op.value = op
        dut.unit_a.value = a
        dut.unit_b.value = b
        dut.unit_req.value = 1
        await FallingEdge(dut.clk)
        dut.unit_req.value = 0
        latency = 1
        while not int(dut.unit_valid.value):
            assert latency < 35, (op, a, b, "completion timeout")
            dut.unit_a.value = rng.getrandbits(32)
            dut.unit_b.value = rng.getrandbits(32)
            dut.unit_op.value = rng.randrange(1, 9)
            await FallingEdge(dut.clk)
            latency += 1
        assert latency == expected_latency(op, a, b, cached), (op, a, b, latency, cached)
        if op >= 5:
            cached = (a, b, op in (5, 7))
        expected = oracle(op, a, b)
        assert int(dut.unit_result.value) == expected, (
            op,
            hex(a),
            hex(b),
            hex(expected),
            hex(int(dut.unit_result.value)),
        )
        latencies.setdefault(str(op), set()).add(latency)
        for _ in range(rng.randrange(1, 5)):
            dut.unit_a.value = rng.getrandbits(32)
            dut.unit_b.value = rng.getrandbits(32)
            await FallingEdge(dut.clk)
            assert (
                int(dut.unit_valid.value) and int(dut.unit_result.value) == expected
            ), "held result changed"
        dut.unit_ready.value = 1
        await FallingEdge(dut.clk)
        assert not int(dut.unit_busy.value) and not int(dut.unit_valid.value), (
            "not idle after acceptance"
        )
        dut.unit_ready.value = 0
    # A kill is the public trap/replay cancellation contract. Exercise each
    # boundary: admission, SETUP, first/middle/final RUN, held DONE and reuse.
    # No killed work may assert a later valid or supply a cached pair.
    kill_cases = [(6, 0xFFFFFFFF, 1, age) for age in (0, 1, 2, 16, 33, 34)]
    kill_cases += [(6, 7, 0, 1), (6, 1, 2, 2), (8, 0xFFFFFFFF, 1, 1)]
    for op, a, b, age in kill_cases:
        dut.unit_rst.value = 1
        await FallingEdge(dut.clk)
        dut.unit_rst.value = 0
        dut.unit_op.value, dut.unit_a.value, dut.unit_b.value = op, a, b
        dut.unit_req.value = 1
        dut.unit_kill.value = int(age == 0)
        await FallingEdge(dut.clk)
        dut.unit_req.value = 0
        for _ in range(max(0, age - 1)):
            await FallingEdge(dut.clk)
        dut.unit_kill.value = 1
        await FallingEdge(dut.clk)
        assert not int(dut.unit_busy.value) and not int(dut.unit_valid.value), ("kill", age)
        dut.unit_kill.value = 0
        for _ in range(35):
            await FallingEdge(dut.clk)
            assert not int(dut.unit_valid.value), ("stale after kill", age)
        dut.unit_op.value, dut.unit_a.value, dut.unit_b.value = op, a, b
        dut.unit_req.value = 1
        await FallingEdge(dut.clk)
        dut.unit_req.value = 0
        latency = 1
        while not int(dut.unit_valid.value):
            assert latency < 35
            await FallingEdge(dut.clk)
            latency += 1
        assert latency == expected_latency(op, a, b, None), ("killed cache", age, latency)
        assert int(dut.unit_result.value) == oracle(op, a, b), ("post-kill result", age)
        dut.unit_ready.value = 1
        await FallingEdge(dut.clk)
        dut.unit_ready.value = 0

    # The preceding completed REMU primes this pair. Kill an actual reuse
    # hit in held DONE, with ready also high: kill must still invalidate it.
    dut.unit_op.value, dut.unit_a.value, dut.unit_b.value = 6, 0xFFFFFFFF, 1
    dut.unit_req.value = 1
    await FallingEdge(dut.clk)
    dut.unit_req.value = 0
    assert int(dut.unit_valid.value) and int(dut.unit_result.value) == 0xFFFFFFFF
    dut.unit_kill.value = 1
    dut.unit_ready.value = 1
    await FallingEdge(dut.clk)
    assert not int(dut.unit_busy.value) and not int(dut.unit_valid.value)
    dut.unit_kill.value = 0
    dut.unit_ready.value = 0
    dut.unit_req.value = 1
    await FallingEdge(dut.clk)
    dut.unit_req.value = 0
    for _ in range(33):
        assert not int(dut.unit_valid.value), "killed reuse entry survived"
        await FallingEdge(dut.clk)
    assert int(dut.unit_valid.value) and int(dut.unit_result.value) == 0xFFFFFFFF
    dut.unit_ready.value = 1
    await FallingEdge(dut.clk)
    dut.unit_ready.value = 0

    for op in [1, 2, 3, 4, 5, 6, 7, 8]:
        dut.unit_op.value = op
        dut.unit_a.value = 0x87654321
        dut.unit_b.value = 0x12345
        dut.unit_req.value = 1
        await FallingEdge(dut.clk)
        dut.unit_req.value = 0
        dut.unit_rst.value = 1
        await FallingEdge(dut.clk)
        assert not int(dut.unit_busy.value) and not int(dut.unit_valid.value), (
            "reset failed to cancel"
        )
        dut.unit_rst.value = 0
        await FallingEdge(dut.clk)
        assert not int(dut.unit_valid.value), "stale result after reset"
    # The first loop resets division in SETUP; independently reach RUN
    # before reset, then require a complete fresh operation (never reuse).
    for op in (5, 6, 7, 8):
        a, b = 0x87654321, 0x12345
        dut.unit_op.value, dut.unit_a.value, dut.unit_b.value = op, a, b
        dut.unit_req.value = 1
        await FallingEdge(dut.clk)
        dut.unit_req.value = 0
        await FallingEdge(dut.clk)  # SETUP -> RUN
        assert int(dut.unit_busy.value) and not int(dut.unit_valid.value)
        dut.unit_rst.value = 1
        await FallingEdge(dut.clk)
        assert not int(dut.unit_busy.value) and not int(dut.unit_valid.value)
        dut.unit_rst.value = 0
        for _ in range(35):
            await FallingEdge(dut.clk)
            assert not int(dut.unit_valid.value), "stale RUN result after reset"
        dut.unit_req.value = 1
        await FallingEdge(dut.clk)
        dut.unit_req.value = 0
        latency = 1
        while not int(dut.unit_valid.value):
            assert latency < 35
            await FallingEdge(dut.clk)
            latency += 1
        assert latency == expected_latency(op, a, b, None), ("RUN reset reused", op, latency)
        assert int(dut.unit_result.value) == oracle(op, a, b), ("RUN reset result", op)
        dut.unit_ready.value = 1
        await FallingEdge(dut.clk)
        dut.unit_ready.value = 0

    for op in range(1, 9):
        dut.unit_op.value = op
        dut.unit_a.value = 0x87654321
        dut.unit_b.value = 0x12345
        dut.unit_req.value = 1
        await FallingEdge(dut.clk)
        dut.unit_req.value = 0
        for _ in range(34):
            if int(dut.unit_valid.value):
                break
            await FallingEdge(dut.clk)
        else:
            raise AssertionError("DONE reset setup timeout")
        dut.unit_rst.value = 1
        await FallingEdge(dut.clk)
        assert not int(dut.unit_busy.value) and not int(dut.unit_valid.value), (
            "DONE reset failed to cancel"
        )
        dut.unit_rst.value = 0
        for _ in range(35):
            await FallingEdge(dut.clk)
            assert not int(dut.unit_valid.value), "stale result after DONE reset"
    # Reset may coincide with a presented request. The first post-reset
    # request is a fresh admission, not an obligation inherited across reset.
    dut.unit_rst.value = 1
    dut.unit_req.value = 1
    dut.unit_op.value = 1
    dut.unit_a.value = 7
    dut.unit_b.value = 9
    await FallingEdge(dut.clk)
    assert not int(dut.unit_busy.value) and not int(dut.unit_valid.value)
    dut.unit_rst.value = 0
    await FallingEdge(dut.clk)
    dut.unit_req.value = 0
    assert not int(dut.unit_valid.value)
    await FallingEdge(dut.clk)
    assert int(dut.unit_valid.value) and int(dut.unit_result.value) == 63
    dut.unit_ready.value = 1
    await FallingEdge(dut.clk)
    assert not int(dut.unit_valid.value)
    Path("unit.json").write_text(
        json.dumps(
            dict(
                seed=seed,
                vectors=len(vectors),
                reset_operations=20,
                kill_cases=len(kill_cases) + 1,
                request_held_across_reset=True,
                latencies={k: sorted(v) for k, v in latencies.items()},
            ),
            indent=2,
        )
        + "\n"
    )
    dut.unit_rst.value = 1
