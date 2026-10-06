"""Issue 175 public-boundary acceptance witnesses; initially fail on the base.

These are ordinary failing tests, not expected-failure tests. They stay outside
the default regression until the implementation satisfies their contracts.
"""

import json
import os
import random
from pathlib import Path

import cocotb

from src.nand2linux.dv.performance.test_pipeline_tq import Transactions
from src.nand2linux.dv.pmon.test_pmon_cache import BASE, Cache, pattern


def save(name, payload):
    root = Path(os.environ["COCOTB_RESULTS_RELATIVE_TO"])
    (root / f"{name}.json").write_text(json.dumps(payload, indent=2) + "\n")


async def issue(b, address, *, value=None, mask=15):
    """Return the public Q105 result without draining unrelated owners."""
    for _ in range(16):
        out = await b.tick(lookup_addr_Q102H=address, lookup_valid_Q102H=1,
                           lookup_write_Q102H=value is not None)
        if out["ready_Q102H"]:
            break
    else:
        raise AssertionError(("ADMISSION", hex(address), b.n, list(b.trace)))
    request = ((1 << 69) if value is None else (1 << 68)) | ((address >> 2) << 36)
    if value is not None:
        request |= (mask << 32) | value
    await b.tick(lookup_valid_Q102H=0, req_Q103H=request, read_byte_en_Q103H=mask)
    await b.tick(req_Q103H=0)
    return await b.tick()


async def finish(b, out, bound):
    for _ in range(bound):
        if not out["mem_hold_Q105H"]:
            return out
        out = await b.tick()
    raise AssertionError(("COMPLETION", b.n, list(b.trace)))


@cocotb.test()
async def four_store_misses(dut):
    """Admission, not eventual data correctness, proves four pending misses."""
    b = Cache(dut)
    accepted = []
    try:
        await b.init()
        warm = BASE + 0x800
        await b.data(warm)
        b.delay = 512  # No response can arrive within the admission window.
        for index in range(4):
            address = BASE + 16 * index
            for _ in range(16):
                out = await b.tick(lookup_addr_Q102H=address,
                                   lookup_valid_Q102H=1, lookup_write_Q102H=1)
                if out["ready_Q102H"]:
                    accepted.append(dict(cycle=b.n - 1, address=address))
                    break
            else:
                raise AssertionError(
                    f"STORE_CONCURRENCY: accepted {len(accepted)}/4 before fills; "
                    f"blocked address={address:#x}, cycle={b.n}, tail={list(b.trace)}")
            word = 0xA1B20000 + index
            request = (1 << 68) | ((address >> 2) << 36) | (15 << 32) | word
            await b.tick(lookup_valid_Q102H=0, req_Q103H=request)
            await b.tick(req_Q103H=0)
            out = await b.tick()
            assert not out["mem_hold_Q105H"], (
                "STORE_RETIREMENT: one of the first four stores held the CPU", index, out, list(b.trace))
        assert len(accepted) == 4
        assert b.pending and b.n < min(due for due, _, _ in b.pending)
        fill_due = min(due for due, _, _ in b.pending)
        # At the four-line quota, hits and covered merge-buffer loads must
        # complete before any store fill. Same-line writes consume no new line.
        out = await issue(b, warm)
        assert not out["mem_hold_Q105H"] and out["rd_word_Q105H"] == (warm ^ 0x13579BDF), out
        for mask in (2, 12, 15):
            out = await issue(b, BASE, mask=mask)
            bits = sum(255 << (8 * lane) for lane in range(4) if mask & (1 << lane))
            assert not out["mem_hold_Q105H"] and out["rd_word_Q105H"] & bits == 0xA1B20000 & bits, out
        out = await issue(b, BASE, value=0x00005A00, mask=2)
        assert not out["mem_hold_Q105H"], ("SAME_LINE_QUOTA", out)
        out = await issue(b, BASE)
        assert not out["mem_hold_Q105H"] and out["rd_word_Q105H"] == 0xA1B25A00, out
        assert b.n < fill_due, ("lost concurrency coverage", b.n, fill_due)
        # Fifth distinct line is the one blocking demand. Older stores must
        # finish while the CPU is held, then this demand receives its own data.
        demand = BASE + 0x100
        out = await issue(b, demand)
        assert out["mem_hold_Q105H"], ("DEMAND_MUST_WAIT", out)
        out = await finish(b, out, 2700)
        assert out["rd_word_Q105H"] == (pattern(demand >> 4) & 0xFFFFFFFF), out
        await b.drain()
        expected_lines = [warm >> 4] + [(BASE + 16 * i) >> 4 for i in range(4)] + [demand >> 4]
        assert [line for _, line in b.reads] == expected_lines, ("UNIQUE_FILL_OWNERS", b.reads)
        for index in range(4):
            await b.data(BASE + 16 * index, expected_word=0xA1B25A00 if index == 0 else 0xA1B20000 + index)

        # A fifth DISTINCT store cannot retire while four store lines remain
        # pending. It may occupy a pipeline reservation, but must backpressure
        # the CPU until an older owner completes and then resume exactly once.
        b.delay = 80
        quota_base = BASE + 0x200
        for index in range(4):
            out = await issue(b, quota_base + 16 * index, value=0xBB000000 + index)
            assert not out["mem_hold_Q105H"], ("QUOTA_FIRST_FOUR", index, out)
        due = min(row[0] for row in b.pending)
        out = await issue(b, quota_base + 64, value=0xBB000004)
        assert b.n < due and out["mem_hold_Q105H"], ("FIFTH_STORE_QUOTA", b.n, due, out)
        out = await finish(b, out, 120)
        assert b.n >= due, ("QUOTA_RELEASE_BEFORE_FILL", b.n, due)
        for _ in range(450):
            out = await b.tick()
            if out["drained"] and not b.pending:
                break
        else:
            raise AssertionError(("QUOTA_DRAIN", b.n, list(b.trace)))
        for index in range(5):
            await b.data(quota_base + 16 * index, expected_word=0xBB000000 + index)
        assert [line for _, line in b.reads[len(expected_lines):]] == [
            (quota_base + 16 * i) >> 4 for i in range(5)], ("QUOTA_DUPLICATE_FILL", b.reads)
        dut._log.info("STORE_CONCURRENCY PASS cycles=%d four stores + concurrent loads + fifth-store hold", b.n)
    finally:
        save("four-store-misses", dict(cycles=b.n, accepted=accepted,
             reads=b.reads, writes=b.writes, tail=list(b.trace)))


@cocotb.test()
async def dirty_store_pressure(dut):
    """Returned fills cannot discard dirty victims without downstream credit."""
    b = Cache(dut)
    oracle = {}
    random_ops = []
    seed = cocotb.RANDOM_SEED
    rng = random.Random(seed)
    try:
        await b.init()
        # All eight lines map to one set in both supported geometries.
        addresses = [BASE + 4096 * i for i in range(8)]
        for index, address in enumerate(addresses):
            line = pattern(address >> 4)
            for offset in range(16):
                oracle[address + offset] = (line >> (8 * offset)) & 255
            value = 0x81820000 + index
            for lane in range(4):
                oracle[address + lane] = (value >> (8 * lane)) & 255
        for index, address in enumerate(addresses[:4]):
            await b.data(address, write=0x81820000 + index)
        assert not b.writes, ("warm four ways unexpectedly evicted", b.writes)
        await b.tick(ram_wr_ready=0)
        b.delay = 12
        for index, address in enumerate(addresses[4:], 4):
            out = await issue(b, address, value=0x81820000 + index)
            assert not out["mem_hold_Q105H"], ("pending store admission", index, out)
        # All four returns arrive but none may install and lose a dirty way.
        for _ in range(80):
            out = await b.tick()
            assert not b.writes, ("WRITE_WITHOUT_CREDIT", b.n, b.writes)
            assert not out["drained"], ("PREMATURE_DRAIN", b.n, out)
        assert not b.pending and len(b.reads) == 8, (b.pending, b.reads)
        # Even with replacement blocked, buffered store bytes stay available.
        out = await issue(b, addresses[6])
        assert not out["mem_hold_Q105H"] and out["rd_word_Q105H"] == 0x81820006, out
        assert not b.writes
        await b.tick(ram_wr_ready=1)
        await b.drain()
        assert len(b.writes) == 4, ("REPLACEMENT_PROGRESS", b.writes)
        # Evict/reload every line and check every byte, including untouched
        # words. The oracle derives only from initial memory and CPU stores.
        for address in addresses:
            for offset in range(0, 16, 4):
                expected = sum(oracle[address + offset + lane] << (8 * lane) for lane in range(4))
                await b.data(address + offset, expected_word=expected)
        for line, data in b.writes:
            expected = sum(oracle[(line << 4) + lane] << (8 * lane) for lane in range(16))
            assert data == expected, ("DIRTY_VICTIM_BYTES", hex(line << 4), hex(expected), hex(data))
        # Independent byte memory across more lines than ways. Do not drain
        # between operations: fills and replacements overlap younger traffic.
        for index in range(128):
            address = rng.choice(addresses) + 4 * rng.randrange(4)
            mask = rng.choice((1, 2, 4, 8, 3, 12, 15))
            value = rng.getrandbits(32) if rng.randrange(4) else None
            b.delay = rng.randrange(1, 10)
            random_ops.append(dict(index=index, cycle=b.n, address=address,
                                   mask=mask, value=value, latency=b.delay))
            out = await issue(b, address, value=value, mask=mask)
            out = await finish(b, out, 128)
            if value is not None:
                for lane in range(4):
                    if mask & (1 << lane):
                        oracle[address + lane] = (value >> (lane * 8)) & 255
            else:
                bits = sum(255 << (lane * 8) for lane in range(4) if mask & (1 << lane))
                expected = sum(oracle[address + lane] << (lane * 8) for lane in range(4))
                assert out["rd_word_Q105H"] & bits == expected & bits, (
                    "RANDOM_BYTE_LOAD", seed, random_ops[-1], hex(expected), out, list(b.trace))
        await b.drain()
        for address in addresses:
            for offset in range(0, 16, 4):
                expected = sum(oracle[address + offset + lane] << (8 * lane) for lane in range(4))
                await b.data(address + offset, expected_word=expected)
        dut._log.info("DIRTY_STORE_PRESSURE PASS cycles=%d writes=%d", b.n, len(b.writes))
    finally:
        save("dirty-store-pressure", dict(cycles=b.n, seed=seed, random_ops=random_ops, reads=b.reads,
             writes=b.writes, tail=list(b.trace)))


async def forward_case(dut, mask):
    b = Transactions(dut)
    b.latency = 80
    b.cycle_bound = 2000
    for name in ("request_valid", "request_write", "request_probe", "request_address",
                 "request_data", "request_mask", "fill_valid", "fill_address", "fill_data"):
        getattr(dut, name).value = 0
    dut.rst.value = 1
    try:
        await b.tick()
        dut.rst.value = 0
        for _ in range(512):
            await b.tick()
            if int(dut.tags_ready.value):
                break
        else:
            raise AssertionError("tag initialization timeout")
        # Byte lanes are word-positioned. The selected bytes include sign bits.
        value = 0x81FE80A5
        await b.send(BASE, value, mask, write=True)
        for _ in range(4):
            await b.tick()
        assert len(b.pending) == 1, ("unique store fill", b.pending)
        due = b.pending[0][0]
        await b.send(BASE, mask=mask)
        for _ in range(8):
            await b.tick()
            if b.responses:
                break
        assert b.cycle < due, ("test accidentally allowed fill", b.cycle, due)
        assert len(b.responses) == 1, (
            "TQ_EARLY_FORWARD", hex(mask), b.cycle, due, b.responses, b.trace[-12:])
        rsp = b.responses[0]
        byte_mask = sum(0xff << (8 * lane) for lane in range(4) if mask & (1 << lane))
        assert not rsp["miss"] and rsp["address"] == BASE, rsp
        assert rsp["data"] & byte_mask == value & byte_mask, (rsp, mask, value)
        # The store must still fill/install; the answered load must not reappear.
        await b.drain()
        assert len(b.responses) == 1, ("duplicate response after fill", b.responses)
        await b.read(BASE)
    finally:
        save(f"tq-forward-{mask:x}", dict(cycles=b.cycle, mask=mask,
             accepted=b.accepted, responses=b.responses, pending=b.pending,
             evictions=b.evictions, trace=b.trace))


@cocotb.test()
async def tq_forward_byte(dut):
    await forward_case(dut, 2)


@cocotb.test()
async def tq_forward_halfword(dut):
    await forward_case(dut, 12)


@cocotb.test()
async def tq_forward_word(dut):
    await forward_case(dut, 15)
