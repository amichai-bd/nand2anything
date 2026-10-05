"""Retain a forwarded CPU word while its pipeline owner cannot advance."""

import json
import os
from pathlib import Path

import cocotb

from src.nand2linux.dv.pmon.test_pmon_cache import BASE, Cache


@cocotb.test()
async def forwarded_hold(dut):
    b = Cache(dut)
    response_cycle = None
    expected = 0x81FE80A5
    try:
        await b.init()
        b.delay = 32
        for _ in range(16):
            out = await b.tick(lookup_addr_Q102H=BASE, lookup_valid_Q102H=1,
                               lookup_write_Q102H=1)
            if out["ready_Q102H"]:
                break
        else:
            raise AssertionError("initial store admission")
        store = (1 << 68) | ((BASE >> 2) << 36) | (15 << 32) | expected
        await b.tick(lookup_valid_Q102H=0, req_Q103H=store)
        await b.tick(req_Q103H=0)
        await b.tick()
        assert len(b.pending) == 1, ("unique pending fill", b.pending)
        fill_due = b.pending[0][0]
        # Present a load as soon as legal. This is an adapter-concurrency
        # acceptance witness: the serial adapter cannot reach the forwarding
        # path because the fill installs before this load's Q2 admission.
        for _ in range(64):
            out = await b.tick(lookup_addr_Q102H=BASE, lookup_valid_Q102H=1,
                               lookup_write_Q102H=0)
            if out["ready_Q102H"]:
                break
        else:
            raise AssertionError(("load admission", list(b.trace)))
        read = (1 << 69) | ((BASE >> 2) << 36)
        await b.tick(lookup_valid_Q102H=0, req_Q103H=read)
        await b.tick(req_Q103H=0)
        out = await b.tick(ready_Q103H=0)
        response_cycle = b.n - 1
        # A cold line cannot answer from installed RAM before its sole fill.
        # This timing witness uses only public memory transactions.
        assert response_cycle < fill_due, (
            "FORWARDED_HOLD_ADMISSION: load waited for fill", response_cycle, fill_due, list(b.trace))
        assert not out["mem_hold_Q105H"] and out["rd_word_Q105H"] == expected, out
        # The production bus suppresses rd_en/wr_en when the CPU cannot
        # advance. Vary the inactive younger payload, retaining that contract;
        # a qualified request at this port would actually issue a store.
        for index in range(max(8, fill_due + 8 - b.n)):
            younger = (((BASE + 4) >> 2) << 36) | (15 << 32) | index
            out = await b.tick(ready_Q103H=0, req_Q103H=younger, read_byte_en_Q103H=0)
            assert not out["mem_hold_Q105H"] and out["rd_word_Q105H"] == expected, (
                "held response changed", index, out, list(b.trace))
        out = await b.tick(ready_Q103H=1, req_Q103H=0, read_byte_en_Q103H=15)
        assert out["rd_word_Q105H"] == expected, ("consume edge", out)
        await b.drain()
        assert len(b.reads) == 1, ("duplicate fill", b.reads)
        await b.data(BASE, expected_word=expected)
        await b.data(BASE + 4)  # unaccepted younger requests had no effect
        await b.data(BASE, write=0x55667788)
        await b.data(BASE, expected_word=0x55667788)
        dut._log.info("FORWARDED_HOLD PASS seed=175 cycles=%d", b.n)
    finally:
        (Path(os.environ["COCOTB_RESULTS_RELATIVE_TO"]) / "forwarded-hold.json").write_text(
            json.dumps(dict(cycles=b.n, response_cycle=response_cycle, reads=b.reads,
                            writes=b.writes, trace=list(b.trace)), indent=2) + "\n")
