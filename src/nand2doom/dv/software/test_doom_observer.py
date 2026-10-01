"""Public-port pulse/burst proof for the long Doom gate's passive observer."""
import os
import json
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

from src.nand2doom.dv.platform.event_monitors import observe_retired_stores
from .doom_gameplay import GameplayTrace


@cocotb.test(timeout_time=10, timeout_unit="us")
async def retirement_observer_contract(dut):
    trace = GameplayTrace({"gametic": 0x100, "maketic": 0x104, "ticdup": 0x108})
    dut.valid_i.value = 0
    dut.memory_valid_i.value = 0
    dut.write_i.value = 0
    dut.trap_i.value = 0
    dut.order_i.value = 0
    dut.tick_i.value = 0
    dut.address_i.value = 0
    dut.data_i.value = 0
    dut.mask_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, 40, unit="ns").start())
    observer = cocotb.start_soon(observe_retired_stores(dut, trace))
    await FallingEdge(dut.clk_i)
    cycle = 0

    async def drive(address=0, data=0, mask=15, valid=1, memory_valid=1,
                    write=1, trap=0):
        nonlocal cycle
        cycle += 1
        assert cycle <= int(os.environ["DV_MAX_CYCLES"])
        dut.order_i.value = cycle
        dut.tick_i.value = cycle
        dut.address_i.value = address
        dut.data_i.value = data
        dut.mask_i.value = mask
        dut.valid_i.value = valid
        dut.memory_valid_i.value = memory_valid
        dut.write_i.value = write
        dut.trap_i.value = trap
        await FallingEdge(dut.clk_i)

    # No low gap: all twelve byte stores must be seen, not just the first edge.
    for address in (0x100, 0x104, 0x108):
        for lane in range(4):
            await drive(address + lane, 0xFFFFFFFF ^ (0xFF << (8 * lane)), 1 << lane)
    assert trace.counters == {"gametic": 0, "maketic": 0, "ticdup": 0}
    await drive(0x108, 1)
    for invalid in ({"valid": 0}, {"memory_valid": 0}, {"trap": 1}, {"write": 0}):
        await drive(0x104, 9, **invalid)
    assert trace.counters["maketic"] == 0
    # Another edge followed by consecutive and repeated equal counter stores.
    await drive(0x104, 1)
    await drive(0x104, 1)
    await drive(0x104, 2)
    await drive(0x100, 1)
    await drive(write=0)
    assert trace.counters == {"gametic": 1, "maketic": 2, "ticdup": 1}
    assert [item["value"] for item in trace.counter_events
            if item["name"] == "maketic"] == [0, 1, 1, 2]
    observer.cancel()
    # Await the failing observer directly so the assertion is an expected
    # negative check, and verify evidence survived before it propagated.
    await drive(write=0)
    evidence = Path.cwd() / "expected-observer-failure.json"
    stimulus = cocotb.start_soon(drive(0x100, 9))
    try:
        await observe_retired_stores(dut, trace, evidence)
    except AssertionError as error:
        assert "reset/decreased/jumped" in str(error)
    else:
        raise AssertionError("malformed counter increment was accepted")
    await stimulus
    recorded = json.loads(evidence.read_text())
    assert "reset/decreased/jumped" in recorded["failure"]
    assert recorded["last_store"]["data"] == 9
    assert recorded["known_bytes"] == {"gametic": 15, "maketic": 15, "ticdup": 15}
    cocotb.log.info("PASS store pulse/burst/byte-mask/valid/failure evidence seed=%s cycles=%d",
                    os.environ["DV_SEED"], cycle)
