"""Composed warm reset requested while memory-side activity is in flight.

Public ports of n2l_halt_fixture only (no injection hook exists in the
canonical fixture and none is added: forcing SoC internals would break its
public-port contract, so the injected timeouts are covered on the unit
target n2l_warm_reset_contract, whose handshake inputs are public ports).
For each stall_programs entry the program is loaded under reset, a bounded
phase search locates actual live work, then the host arm writes REQUEST once;
the fixture snapshots the true acceptance edge and the oracle requires:
no fault, warm_busy, rst_func observed and held for the pulse, the device
CKE pin never low, readiness and STATUS accepting again, retirement from the
reset vector in the new epoch, and for the store stream at least one SDRAM
write drained by the model between the request and the reset (a dirty
victim), for the UART program at least one byte-interface output before the
request (no PHY is instantiated; physical shifter reset remains pending).
The first retirement after functional reset is latched, not sampled later.
The 25 MHz simulation profile only.

The drain observer additionally checks actual pre-edge producer/MC handoff
and independently counted exactly-once acceptance; no request is injected.
"""
import os

import cocotb
from cocotb.triggers import ReadOnly, RisingEdge, Timer

from src.nand2linux.dv.platform.linux_driver import FIELDS, host, initialize, load_words
from src.nand2linux.dv.platform.test_platform_registers import sdram_powerup_cycles
from src.nand2linux.dv.reset.stall_programs import PROGRAMS, RESET_PC
from src.nand2linux.dv.reset.stall_observation import first_retire_check, request_when_live
from src.nand2linux.dv.reset.drain_observation import DrainObserver
from src.nand2linux.dv.reset.warm_reset_block_model import (
    REQUEST_KEY, SIM_PROFILE, FAST_PROFILE, STATUS_BUSY_BIT, STATUS_FAULT_BIT, STATUS_READY_BIT, derive_bounds)

CLOCK_NS = 40
WARM_RESET_BASE = 0x2000_0100
STATUS_ADDR = WARM_RESET_BASE + 0x4
REQUEST_ADDR = WARM_RESET_BASE + 0x8
STARTUP_MARGIN_CYCLES = 1500
HOST_CALLS_PER_PROGRAM = 3
HOST_CALL_CYCLES = 3
LOAD_OVERHEAD_CYCLES = 8
RETIRE_WAIT = 512


def cycle_budget(startup, bounds):
    warm = bounds["quiesce_bound"] + bounds["safe_bound"] + bounds["reinit_bound"] + bounds["ready_bound"]
    per_program = [startup + p.settle_cycles + warm + startup + RETIRE_WAIT +
                   HOST_CALLS_PER_PROGRAM * HOST_CALL_CYCLES + LOAD_OVERHEAD_CYCLES for p in PROGRAMS.values()]
    return sum(per_program)


@cocotb.test()
async def warm_reset_stalls(dut):
    seed = int(os.environ.get("DV_SEED", "88"))
    limit = int(os.environ["DV_MAX_CYCLES"])
    startup = sdram_powerup_cycles() + STARTUP_MARGIN_CYCLES
    bounds = derive_bounds(FAST_PROFILE if int(dut.sdram_fast_profile.value) else SIM_PROFILE)
    budget = cycle_budget(startup, bounds)
    dut._log.info("seed=%d startup=%d bounds=%s budget=%d max_cycles=%d programs=%s",
                  seed, startup, bounds, budget, limit, list(PROGRAMS))
    assert limit == budget, (limit, budget)
    cke_low_seen = False
    drain = DrainObserver()

    async def watchdog():
        await Timer(limit * CLOCK_NS, unit="ns")
        raise AssertionError(f"warm reset stalls whole-test cycle watchdog ({limit} cycles)")

    async def cke_monitor():
        nonlocal cke_low_seen
        owned = False
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            drain.step(int(dut.warm_drain_sample.value),
                       int(dut.warm_drain_evictions.value), int(dut.warm_drain_posts.value))
            if int(dut.rst.value):
                owned = False
            elif int(dut.dram_cke_o.value):
                owned = True
            elif owned:
                cke_low_seen = True

    async def wait_for(signal, value, bound, what):
        for _ in range(bound):
            await RisingEdge(dut.clk)
            await ReadOnly()
            if int(getattr(dut, signal).value) == value:
                return
        raise AssertionError(f"{what}: {signal} did not become {value} within {bound} cycles")

    cocotb.start_soon(watchdog())
    await initialize(dut)
    cocotb.start_soon(cke_monitor())

    for program in PROGRAMS.values():
        dut._log.info("stall case %s: %s", program.name, program.description)
        await load_words(dut, list(program.words))
        await wait_for("platform_ready", 1, startup, f"{program.name} cold readiness")
        retire_before = int(dut.retire_count.value)
        console_before = int(dut.console_count.value)
        accepted, writes_before = await request_when_live(
            dut, program, REQUEST_ADDR, REQUEST_KEY, retire_before, console_before)
        dut._log.info("stall accepted %s count=%d live=%d writes=%d", program.name,
                      accepted, int(dut.warm_accept_live.value), writes_before)
        await wait_for("warm_busy", 1, 4, f"{program.name} acceptance")
        await wait_for("rst_func", 1, bounds["quiesce_bound"] + bounds["safe_bound"], f"{program.name} reset")
        if program.name == "dirty_eviction":
            assert int(dut.model_writes.value) > writes_before, "no dirty victim reached the SDRAM during the drain"
            drain.require_dirty_handoff()
            dut._log.info("dirty drain handoffs=%d q2_to_q3=%d", drain.dirty_handoffs, drain.late_handoffs)
        for _ in range(bounds["reset_pulse"]):
            assert int(dut.rst_func.value) == 1 and int(dut.warm_failed.value) == 0
            await RisingEdge(dut.clk)
            await ReadOnly()
            assert int(dut.warm_live.value) & 3 == 0, "reservation/walker survived functional reset"
        await wait_for("rst_func", 0, bounds["reinit_bound"], f"{program.name} release")
        await wait_for("platform_ready", 1, bounds["ready_bound"] + startup, f"{program.name} readiness")
        await wait_for("warm_busy", 0, 4, f"{program.name} completion")
        assert int(dut.warm_failed.value) == 0, f"{program.name}: fault"
        assert not cke_low_seen, f"{program.name}: CKE lowered"
        status, value = await host(dut, STATUS_ADDR)
        assert status == 1 and value & (1 << STATUS_READY_BIT), hex(value)
        assert not value & ((1 << STATUS_BUSY_BIT) | (1 << STATUS_FAULT_BIT)), hex(value)
        await wait_for("warm_first_seen", 1, RETIRE_WAIT, f"{program.name} first new-epoch retirement")
        packed = int(dut.warm_first_retire.value)
        record = {}
        for name, width in reversed(FIELDS):
            record[name] = packed & ((1 << width) - 1)
            packed >>= width
        assert packed == 0
        first_retire_check(int(dut.warm_first_seen.value), record, RESET_PC, program.words[0])
        assert int(dut.warm_accept_count.value) == accepted, "duplicate reset acceptance"
        dut._log.info("stall completed %s first_pc=%08x first_instruction=%08x writes_after_accept=%d",
                      program.name, record['pc'], record['instruction'],
                      int(dut.model_writes.value) - writes_before)
        # the next program reloads under a cold reset (load_words asserts rst)
    cocotb.log.info("warm reset stalls: %d programs, CKE never low, no fault", len(PROGRAMS))
