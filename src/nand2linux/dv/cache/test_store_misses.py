"""Issue 175 public-boundary acceptance witnesses; initially fail on the base.

These are ordinary failing tests, not expected-failure tests. They stay outside
the default regression until the implementation satisfies their contracts.
"""

import json
import os
from pathlib import Path

import cocotb

from src.nand2linux.dv.performance.test_pipeline_tq import Transactions
from src.nand2linux.dv.pmon.test_pmon_cache import BASE, Cache


def save(name, payload):
    root = Path(os.environ["COCOTB_RESULTS_RELATIVE_TO"])
    (root / f"{name}.json").write_text(json.dumps(payload, indent=2) + "\n")


@cocotb.test()
async def four_store_misses(dut):
    """Admission, not eventual data correctness, proves four pending misses."""
    b = Cache(dut)
    accepted = []
    try:
        await b.init()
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
            await b.tick()
        assert len(accepted) == 4
        assert b.pending and b.n < min(due for due, _, _ in b.pending)
        # Retain fill ownership and verify all accepted stores after completion.
        for _ in range(2400):
            out = await b.tick(lookup_valid_Q102H=0, req_Q103H=0)
            if out["drained"] and not b.pending:
                break
        else:
            raise AssertionError("STORE_DRAIN: accepted stores failed to complete")
        for index in range(4):
            await b.data(BASE + 16 * index, expected_word=0xA1B20000 + index)
    finally:
        save("four-store-misses", dict(cycles=b.n, accepted=accepted,
             reads=b.reads, writes=b.writes, tail=list(b.trace)))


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
