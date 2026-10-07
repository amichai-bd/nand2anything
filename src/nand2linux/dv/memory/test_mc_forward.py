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
                 "sdram_resp_valid", "sdram_resp_data", "sdram_refresh_count",
                 "fetch_req_id", "fill_req_id", "fill_req_demand", "fill_promote_valid", "fill_promote_line",
                 "fetch_req_demand", "fetch_promote_valid", "fetch_promote_line"):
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
                   ("fetch_late", "fetch_late_line", "data_late", "data_late_line",
                    "fill_late", "fill_late_line", "writes_pending", "sdram_req_valid",
                    "sdram_req_ready", "sdram_req_write", "sdram_req_address", "sdram_req_data")})
        trace.append(row)
        d.clk.value = 1
        await Timer(20, unit="ns")
        return row

    try:
        for channel in ("fill", "data", "fetch"):
            begin = len(trace)
            await tick(rst=1, sdram_req_ready=0, wr_line_req=0)
            await tick(rst=0)
            # Hold the SDRAM handshake low: write remains resident in the MC.
            await tick(wr_line_req=(1 << 156) | ((address >> 4) << 128) | data)
            await tick(**{"wr_line_req": 0, channel + "_line_req": (1 << 28) | (address >> 4)})
            # On two channels, a younger same-edge write changes the pending
            # WB entry exactly when the older read's response is captured.
            # The response snapshots pre-edge bytes; eventual write has new bytes.
            updated = data if channel == "fill" else data ^ ((1 << 128) - 1)
            younger = 0 if channel == "fill" else (1 << 156) | ((address >> 4) << 128) | updated
            row = await tick(**{channel + "_line_req": 0, "wr_line_req": younger})
            response = row if row[channel + "_late"] else None
            for _ in range(12):
                if response is not None:
                    break
                row = await tick(wr_line_req=0)
                if row[channel + "_late"]:
                    response = row
            assert response is not None, ("MC_FULL_LINE_FORWARD", channel, trace[begin:])
            assert response[channel + "_late_line"] == data, ("IMMUTABLE_SNAPSHOT", channel, response)
            assert response["writes_pending"], "forwarded read discarded pending write"
            accepted = []
            for _ in range(12):
                row = await tick(sdram_req_ready=1, wr_line_req=0)
                if row["sdram_req_valid"] and row["sdram_req_ready"]:
                    accepted.append(row)
                if not row["writes_pending"]:
                    break
            assert len(accepted) == 1 and accepted[0]["sdram_req_write"], accepted
            assert accepted[0]["sdram_req_data"] == updated, accepted
            assert accepted[0]["sdram_req_address"] == address - 0x80000000, accepted
            for owner in ("fill", "data", "fetch"):
                assert sum(row[owner + "_late"] for row in trace[begin:]) == int(owner == channel), (
                    "duplicate or misrouted forwarded response", channel, owner, trace[begin:])
            assert not int(d.writes_pending.value), "forwarded write never drained"
    finally:
        (Path(os.environ["COCOTB_RESULTS_RELATIVE_TO"]) / "mc-forward.json").write_text(
            json.dumps(trace, indent=2) + "\n")
