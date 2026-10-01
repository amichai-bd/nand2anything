"""Public-port contract of n2l_warm_reset against the block model, in lockstep.

Oracle: ``warm_reset_block_model.WarmResetBlock`` (reset MAS "Warm-reset
supervisor block"), stepped with the same inputs the fixture is driven with;
every output port is compared every cycle. Scenarios: register reads on both
arms, every single-field request deviation, a held request under a Q103H
stall, one nominal sequence with a stubbed engine (offer two cycles after the
park, REINIT completion a few cycles after the commit), a hung drain that
faults and stays faulted under every input, and a cold reset that recovers.

Prepared and NOT yet run under Verilator; a PASS here is not claimed anywhere.
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

from src.nand2linux.dv.reset.warm_reset_block_model import (
    CAPABILITY_WORD, IDLE, OUTPUT_NAMES, REQUEST_WORD, STATUS_WORD, WINDOW_WORDS,
    Access, WarmResetBlock, request_access)

EXPECTED_CLOCK_HZ = 12_500_000
BOUND_PORTS = {"quiesce_bound": "quiesce_bound_o", "safe_bound": "safe_bound_o",
               "reset_pulse": "reset_pulse_o", "reinit_bound": "reinit_bound_o",
               "ready_bound": "ready_bound_o"}
INPUT_NAMES = ("cold_ready", "producers_stopped", "memory_safe", "reinit_done", "ready_Q103H", "rst_cold")


@cocotb.test(timeout_time=500, timeout_unit="us")
async def warm_reset_block_contract(dut) -> None:
    seed = int(os.environ["DV_SEED"])
    clock_hz = int(os.environ["DV_CLOCK_HZ"])
    max_cycles = int(os.environ["DV_MAX_CYCLES"])
    assert seed >= 0, f"seed must be non-negative: {seed}"
    assert clock_hz == EXPECTED_CLOCK_HZ, (
        f"clock contract mismatch: expected={EXPECTED_CLOCK_HZ} observed={clock_hz}")
    assert max_cycles >= 512, f"cycle budget too small: {max_cycles}"
    period_ns = 1_000_000_000 // clock_hz
    cycles = 0

    def drive_access(prefix: str, access: Access) -> None:
        getattr(dut, f"{prefix}_wr_en").value = int(access.wr_en)
        getattr(dut, f"{prefix}_rd_en").value = int(access.rd_en)
        getattr(dut, f"{prefix}_word_idx").value = access.word_idx
        getattr(dut, f"{prefix}_lane_wr_en").value = access.lane_wr_en
        getattr(dut, f"{prefix}_wr_word").value = access.wr_word

    def observed() -> dict:
        return {name: (int(getattr(dut, name).value) if name.endswith("word") or name.endswith("Q104H")
                       else bool(int(getattr(dut, name).value))) for name in OUTPUT_NAMES}

    # Reset both sides, then read the fixture's bounds into the model
    for name in INPUT_NAMES:
        getattr(dut, name).value = int(name in ("rst_cold", "ready_Q103H"))
    drive_access("core", IDLE)
    drive_access("host", IDLE)
    dut.clk.value = 0
    cocotb.start_soon(Clock(dut.clk, period_ns, unit="ns").start())
    await RisingEdge(dut.clk)
    await ReadOnly()
    bounds = {name: int(getattr(dut, port).value) for name, port in BOUND_PORTS.items()}
    model = WarmResetBlock(**bounds)
    cocotb.log.info("warm_reset seed=%d clock_hz=%d max_cycles=%d bounds=%s", seed, clock_hz, max_cycles, bounds)
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst_cold.value = 0
    model.step(rst_cold=True)

    async def cycle(*, core: Access = IDLE, host: Access = IDLE, **inputs) -> dict:
        """Drive cycle-t inputs at the falling edge, step both sides at the
        rising edge, compare every output visible in cycle t+1."""
        nonlocal cycles
        cycles += 1
        assert cycles <= max_cycles, f"cycle budget exceeded: {cycles}>{max_cycles}"
        kwargs = {name: False for name in INPUT_NAMES} | {"ready_Q103H": True} | inputs
        await FallingEdge(dut.clk)
        for name, value in kwargs.items():
            getattr(dut, name).value = int(value)
        drive_access("core", core)
        drive_access("host", host)
        expected = model.step(core=core, host=host, **kwargs)
        await RisingEdge(dut.clk)
        await ReadOnly()
        got = observed()
        for name in OUTPUT_NAMES:
            assert got[name] == expected[name], (
                f"cycle {cycles} phase={model.phase} {name}: expected={expected[name]!r} observed={got[name]!r} "
                f"inputs={kwargs} core={core} host={host}")
        return expected

    # 1. Reads of every window word on both arms, cold-ready and not: no side effect
    for word in range(WINDOW_WORDS):
        for cold_ready in (False, True):
            await cycle(cold_ready=cold_ready, core=Access(rd_en=True, word_idx=word),
                        host=Access(rd_en=True, word_idx=word))
    assert model.phase == "READY"
    await cycle(cold_ready=True, core=Access(rd_en=True, word_idx=CAPABILITY_WORD))
    await cycle(cold_ready=True, ready_Q103H=False, core=Access(rd_en=True, word_idx=STATUS_WORD))

    # 2. Every single-field deviation of the request on both arms is ignored
    for deviation in (dict(wr_en=False), dict(word_idx=REQUEST_WORD + 1), dict(lane_wr_en=0xE),
                      dict(lane_wr_en=0x7), dict(wr_word=0x5741524C), dict(wr_word=0)):
        for arm in ("core", "host"):
            out = await cycle(cold_ready=True, **{arm: request_access(**deviation)})
            assert not out["accepted"] and model.phase == "READY", (deviation, arm)
    out = await cycle(cold_ready=False, core=request_access(), host=request_access())
    assert not out["accepted"]
    out = await cycle(cold_ready=True, core=Access(rd_en=True, word_idx=REQUEST_WORD))
    assert not out["accepted"]

    # 3. Held request under a Q103H stall is one transaction; nominal sequence
    for _ in range(3):
        out = await cycle(cold_ready=True, ready_Q103H=False, core=request_access())
        assert not out["accepted"]
    out = await cycle(cold_ready=True, core=request_access())
    assert out["accepted"] and model.phase == "QUIESCE"
    for _ in range(2):
        out = await cycle(cold_ready=True, core=request_access(), host=request_access())
        assert not out["accepted"]
    await cycle(producers_stopped=True)
    assert model.phase == "SAFE_WAIT"
    await cycle()                                  # engine sees commit_pending
    out = await cycle(memory_safe=True)            # registered offer sampled
    assert out["reset_commit"]
    out = await cycle(memory_safe=True)            # engine consumes the commit
    assert model.phase == "RESET_HOLD" and out["rst_warm"]
    for _ in range(5):
        await cycle()
    await cycle(reinit_done=True)
    while model.phase == "RESET_HOLD":
        await cycle()
    assert model.phase == "RELEASE_WAIT"
    await cycle()
    await cycle(cold_ready=True)
    assert model.phase == "READY"

    # 4. Host-arm request, hung drain: fault at the bound, sticky under every input
    out = await cycle(cold_ready=True, host=request_access())
    assert out["accepted"] and model.phase == "QUIESCE"
    for _ in range(bounds["quiesce_bound"] - 1):
        await cycle()
        assert model.phase == "QUIESCE"
    await cycle()
    assert model.phase == "FAULT"
    for _ in range(6):
        out = await cycle(cold_ready=True, producers_stopped=True, memory_safe=True, reinit_done=True,
                          core=request_access(), host=request_access())
        assert not out["accepted"] and model.phase == "FAULT"

    # 5. Cold reset clears the fault; a fresh request is accepted again
    await cycle(rst_cold=True, cold_ready=True, core=request_access())
    await cycle(rst_cold=True)
    assert model.phase == "READY"
    out = await cycle(cold_ready=True, core=request_access())
    assert out["accepted"] and model.phase == "QUIESCE"
    # Offer that registers only in the bound-th SAFE_WAIT cycle: fault, no late commit
    await cycle(producers_stopped=True)
    for _ in range(bounds["safe_bound"] - 1):
        await cycle()
    out = await cycle(memory_safe=True)
    assert model.phase == "FAULT" and not out["reset_commit"]
    for _ in range(3):
        out = await cycle(memory_safe=True)
        assert not out["reset_commit"]
    # 6. Post-commit failures: REINIT never completes (rst_warm and the
    #    quarantine held in FAULT, no retry); readiness never returns after a
    #    good REINIT (RELEASE_WAIT timeout keeps admission stopped and the
    #    quarantine, rst_warm released). Cold reset recovers each time.
    await cycle(rst_cold=True)
    out = await cycle(cold_ready=True, core=request_access())
    assert out["accepted"]
    await cycle(producers_stopped=True)
    await cycle(memory_safe=True)
    await cycle(memory_safe=True)
    assert model.phase == "RESET_HOLD"
    for _ in range(bounds["reinit_bound"] - 1):
        out = await cycle()
        assert model.phase == "RESET_HOLD" and out["rst_warm"] and out["epoch_blocked"]
    out = await cycle()
    assert model.phase == "FAULT" and out["rst_warm"] and out["epoch_blocked"] and out["quiesce_req"]
    for _ in range(3):
        out = await cycle(reinit_done=True, cold_ready=True, core=request_access())
        assert not out["accepted"] and out["rst_warm"] and out["warm_failed"]
    await cycle(rst_cold=True)
    out = await cycle(cold_ready=True, core=request_access())
    assert out["accepted"]
    await cycle(producers_stopped=True)
    await cycle(memory_safe=True)
    await cycle(memory_safe=True)
    await cycle(reinit_done=True)
    while model.phase == "RESET_HOLD":
        await cycle()
    assert model.phase == "RELEASE_WAIT"
    for _ in range(bounds["ready_bound"] - 1):
        out = await cycle()
        assert model.phase == "RELEASE_WAIT" and not out["rst_warm"] and out["epoch_blocked"] and out["quiesce_req"]
    out = await cycle()
    assert model.phase == "FAULT" and not out["rst_warm"] and out["epoch_blocked"] and out["quiesce_req"]
    out = await cycle(cold_ready=True, core=request_access())
    assert not out["accepted"] and model.phase == "FAULT"
    cocotb.log.info("warm_reset cycles=%d accepted=%d", cycles, model.accepted_count)
