"""Public MC ordering: partial overlay, capture-edge merge, pop and in-flight write."""
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def partial_write_order(d):
    address = 0x80013000
    original = bytes(range(16))
    older = bytearray(original)
    older[1] = 0xA1
    committed = bytearray(older)
    committed[6] = 0xB6
    newest = bytearray(committed)
    newest[1] = 0xC1
    trace = []
    for name in ('clk', 'fetch_line_req', 'data_line_req', 'fill_line_req',
                 'fetch_req_id', 'fill_req_id', 'fill_req_demand', 'fill_promote_valid',
                 'fetch_req_demand', 'fetch_promote_valid', 'fetch_promote_line',
                 'fill_promote_line', 'wr_req_Q103H', 'wr_line_req', 'quiesce',
                 'sdram_req_ready', 'sdram_resp_valid', 'sdram_resp_data', 'sdram_refresh_count'):
        getattr(d, name).value = 0
    d.rst.value = 1
    d.sdram_idle.value = 1
    d.sdram_initialized.value = 1

    def post(byte, value):
        lane = byte % 4
        return (1 << 68) | (((address + byte)//4) << 36) | (1 << (32+lane)) | (value << (8*lane))

    async def tick(**changes):
        d.clk.value = 0
        for name, value in changes.items():
            getattr(d, name).value = value
        await Timer(20, unit='ns')
        row = {name: int(getattr(d, name).value) for name in
               ('sdram_req_valid', 'sdram_req_ready', 'sdram_req_write', 'sdram_req_address',
                'sdram_req_data', 'sdram_req_mask', 'fill_late', 'fill_late_id', 'fill_late_line',
                'fetch_late', 'fetch_late_id', 'fetch_late_line', 'data_late', 'writes_pending')}
        row['cycle'] = len(trace)
        trace.append(row)
        d.clk.value = 1
        await Timer(20, unit='ns')
        assert len(trace) < 100
        return row

    def operation(row, write):
        assert row['sdram_req_valid'] and row['sdram_req_ready'], trace[-8:]
        assert row['sdram_req_write'] == write, trace[-8:]
        assert row['sdram_req_address'] == address-0x80000000, trace[-8:]

    try:
        await tick()
        await tick(rst=0)
        await tick(fill_line_req=(1 << 28) | (address >> 4), fill_req_id=3)
        # Present the read before the older partial post; retain it through stall.
        await tick(fill_line_req=0, wr_req_Q103H=post(1, 0xA1))
        row = await tick(wr_req_Q103H=0, sdram_req_ready=1)
        operation(row, 0)
        await tick(sdram_req_ready=0, sdram_idle=0)
        # New bytes accepted at snapshot edge belong to subsequent reads.
        await tick(sdram_resp_valid=1, sdram_resp_data=int.from_bytes(original, 'little'),
                   wr_req_Q103H=post(6, 0xB6))
        row = await tick(sdram_resp_valid=0, wr_req_Q103H=0)
        assert row['fill_late'] and row['fill_late_id'] == 3, trace
        assert row['fill_late_line'] == int.from_bytes(older, 'little'), trace
        # Pop the old write while a younger same-line byte allocates a new entry.
        row = await tick(sdram_req_ready=1, wr_req_Q103H=post(1, 0xC1))
        operation(row, 1)
        assert row['sdram_req_mask'] == (1 << 1) | (1 << 6), row
        raw = row['sdram_req_data'].to_bytes(16, 'little')
        assert raw[1] == 0xA1 and raw[6] == 0xB6, row
        await tick(sdram_req_ready=0, wr_req_Q103H=0,
                   fetch_line_req=(1 << 28) | (address >> 4), fetch_req_id=5)
        for _ in range(4):
            row = await tick(fetch_line_req=0)
            assert not row['fetch_late'] and not row['sdram_req_valid'], trace[-8:]
        await tick(sdram_idle=1)
        row = await tick(sdram_req_ready=1)
        operation(row, 0)
        await tick(sdram_req_ready=0, sdram_idle=0)
        await tick(sdram_resp_valid=1, sdram_resp_data=int.from_bytes(committed, 'little'))
        row = await tick(sdram_resp_valid=0)
        assert row['fetch_late'] and row['fetch_late_id'] == 5, trace
        assert row['fetch_late_line'] == int.from_bytes(newest, 'little'), trace
        row = await tick(sdram_req_ready=1)
        operation(row, 1)
        assert row['sdram_req_mask'] == 1 << 1, row
        assert (row['sdram_req_data'] >> 8) & 255 == 0xC1, row
        await tick(sdram_req_ready=0)
        await tick(sdram_idle=1)
        await tick()
        assert int(d.drained.value), trace[-8:]
        assert sum(r['fill_late'] for r in trace) == 1
        assert sum(r['fetch_late'] for r in trace) == 1
        assert not any(r['data_late'] for r in trace)
        assert sum(r['sdram_req_valid'] and r['sdram_req_ready'] for r in trace) == 4
        d._log.info('MC_PARTIAL_WRITE_ORDER PASS cycles=%d', len(trace))
    finally:
        (Path(os.environ['COCOTB_RESULTS_RELATIVE_TO'])/'mc-write-order.json').write_text(
            json.dumps(trace, indent=2)+'\n')
