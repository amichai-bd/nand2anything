"""Issue 175: buffered complete lines answer reads while SDRAM is stalled."""

import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def full_writeback_forward(d):
    address = 0x80012000
    data = 0x8877665544332211FFEEDDCCBBAA0099
    trace = []
    for name in ("clk", "fetch_line_req", "data_line_req", "fill_line_req",
                 "wr_req_Q103H", "wr_line_req", "quiesce", "sdram_req_ready",
                 "sdram_resp_valid", "sdram_resp_data", "sdram_refresh_count"):
        getattr(d, name).value = 0
    d.rst.value = 1
    d.sdram_idle.value = 1
    d.sdram_initialized.value = 1

    async def tick(**inputs):
        d.clk.value = 0
        for name, value in inputs.items():
            getattr(d, name).value = value
        await Timer(20, unit="ns")
        row = dict(cycle=len(trace), **{name: int(getattr(d, name).value) for name in
                   ("fill_late", "fill_late_line", "writes_pending", "sdram_req_valid",
                    "sdram_req_ready", "sdram_req_write", "sdram_req_address", "sdram_req_data")})
        trace.append(row)
        d.clk.value = 1
        await Timer(20, unit="ns")
        return row

    try:
        await tick()
        await tick(rst=0)
        # Hold the SDRAM handshake low: write remains resident in the MC.
        await tick(wr_line_req=(1 << 156) | ((address >> 4) << 128) | data)
        await tick(wr_line_req=0, fill_line_req=(1 << 28) | (address >> 4))
        row = await tick(fill_line_req=0)
        response = row if row["fill_late"] else None
        for _ in range(12):
            if response is not None:
                break
            row = await tick()
            if row["fill_late"]:
                response = row
        assert response is not None, ("MC_FULL_LINE_FORWARD", trace)
        assert response["fill_late_line"] == data, response
        assert response["writes_pending"], "forwarded read discarded pending write"
        # Release backend, check exact data/address, complete the retained write.
        accepted = []
        response_count = sum(row["fill_late"] for row in trace)
        for _ in range(12):
            row = await tick(sdram_req_ready=1)
            response_count += row["fill_late"]
            if row["sdram_req_valid"] and row["sdram_req_ready"]:
                accepted.append(row)
            if not row["writes_pending"]:
                break
        assert len(accepted) == 1 and accepted[0]["sdram_req_write"], accepted
        assert accepted[0]["sdram_req_data"] == data, accepted
        assert accepted[0]["sdram_req_address"] == address - 0x80000000, accepted
        assert response_count == 1, ("duplicate forwarded response", trace)
        assert not int(d.writes_pending.value), "forwarded write never drained"
    finally:
        (Path(os.environ["COCOTB_RESULTS_RELATIVE_TO"]) / "mc-forward.json").write_text(
            json.dumps(trace, indent=2) + "\n")
