"""Composed warm reset on the canonical SoC over the pin-level SDRAM model.

Public ports of n2l_halt_fixture only. Oracle from the reset HAS/MAS:
- after the cold power-up, readiness rises (both tag sweeps and the engine's
  IDLE) and STATUS at the warm-reset window reports accepting (bit 6);
- a host write of a wrong key, a partial mask or the wrong word never
  changes STATUS; a host read of REQUEST returns 0;
- the exact keyed full-word write is accepted: warm_busy rises, the
  functional reset rst_func is observed high for at least the pulse, the
  device CKE pin is never lowered, no fault is raised, readiness returns,
  STATUS reports accepting again and the core retires again from the reset
  vector (the boot program is re-executed in the new epoch);
- a second request afterwards is accepted too (repeatable).
Every wait is bounded by the derived budget; the registry's max_cycles must
equal the budget computed here (no tuned number).

Not yet run under Verilator; it depends on the N2L_*WARM_RESET_* map constants
and on the SoC instantiation of the supervisor; no PASS is claimed.
"""
import os

import cocotb
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from src.nand2linux.dv.platform.linux_driver import host, initialize, load_words, retire
from src.nand2linux.dv.platform.test_platform_registers import sdram_powerup_cycles
from src.nand2linux.dv.reset.warm_reset_block_model import (
    CAPABILITY, REQUEST_KEY, SIM_PROFILE, FAST_PROFILE, STATUS_BUSY_BIT, STATUS_FAULT_BIT, STATUS_READY_BIT, derive_bounds)

CLOCK_NS = 40
WARM_RESET_BASE = 0x2000_0100          # HAS design reservation; the map owner's regions.n2l_warm_reset.base
CAPABILITY_ADDR = WARM_RESET_BASE + 0x0
STATUS_ADDR = WARM_RESET_BASE + 0x4
REQUEST_ADDR = WARM_RESET_BASE + 0x8
# Power-up plus the same fixed startup allowance the platform register target uses
STARTUP_MARGIN_CYCLES = 1500
# A boot program of four words at the reset vector: an infinite loop keeps
# retiring so the new epoch is observable (jal x0, 0 = 0x0000006f)
PROGRAM = [0x0000006F, 0x00000013, 0x00000013, 0x00000013]
INVALID_WRITES = 4
POLLS_PER_EPOCH = 4                # STATUS polls from the host arm while quiescing (refused, ERROR)
REQUESTS = 2
# 3 header reads, (write + STATUS read) per invalid write, (REQUEST + polls + STATUS) per epoch
HOST_CALLS = 3 + 2 * INVALID_WRITES + REQUESTS * (2 + POLLS_PER_EPOCH)
HOST_CALL_CYCLES = 3
LOAD_OVERHEAD_CYCLES = 8


def cycle_budget(startup, bounds):
    """Two epochs of readiness (cold, then one warm sequence per request:
    drain, safe wait, reset hold and release wait bounds, each already at
    the derived margin), the host operations and the load overhead."""
    warm = bounds["quiesce_bound"] + bounds["safe_bound"] + bounds["reinit_bound"] + bounds["ready_bound"]
    return startup + REQUESTS * (warm + startup) + HOST_CALLS * HOST_CALL_CYCLES + LOAD_OVERHEAD_CYCLES


@cocotb.test()
async def warm_reset_composed(dut):
    seed = int(os.environ.get("DV_SEED", "88"))
    limit = int(os.environ["DV_MAX_CYCLES"])
    startup = sdram_powerup_cycles() + STARTUP_MARGIN_CYCLES
    bounds = derive_bounds(FAST_PROFILE if int(dut.sdram_fast_profile.value) else SIM_PROFILE)
    budget = cycle_budget(startup, bounds)
    dut._log.info("seed=%d startup=%d bounds=%s budget=%d max_cycles=%d", seed, startup, bounds, budget, limit)
    assert limit == budget, (limit, budget)
    cke_low_seen = False

    async def watchdog():
        await Timer(limit * CLOCK_NS, unit="ns")
        raise AssertionError(f"warm reset composed whole-test cycle watchdog ({limit} cycles)")

    async def cke_monitor():
        nonlocal cke_low_seen
        owned = False
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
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
    await load_words(dut, PROGRAM)
    cocotb.start_soon(cke_monitor())

    # 1. Cold readiness and the capability/status words on the host arm
    await wait_for("platform_ready", 1, startup, "cold readiness")
    status, value = await host(dut, CAPABILITY_ADDR)
    assert (status, value) == (1, CAPABILITY), (status, hex(value))
    status, value = await host(dut, STATUS_ADDR)
    assert status == 1 and value & (1 << STATUS_READY_BIT), hex(value)
    assert not value & ((1 << STATUS_BUSY_BIT) | (1 << STATUS_FAULT_BIT)), hex(value)
    status, value = await host(dut, REQUEST_ADDR)
    assert (status, value) == (1, 0), "REQUEST reads zero"

    # 2. Invalid requests never change STATUS
    invalid = ((REQUEST_ADDR, REQUEST_KEY ^ 1, 15), (REQUEST_ADDR, REQUEST_KEY, 0x3),
               (STATUS_ADDR, REQUEST_KEY, 15), (REQUEST_ADDR + 0x40, REQUEST_KEY, 15))
    assert len(invalid) == INVALID_WRITES
    for address, data, mask in invalid:
        status, _ = await host(dut, address, data, mask)
        assert status == 1, (hex(address), status)
        status, value = await host(dut, STATUS_ADDR)
        assert status == 1 and value & (1 << STATUS_READY_BIT) and not value & (1 << STATUS_BUSY_BIT), hex(value)
    assert int(dut.warm_busy.value) == 0 and int(dut.warm_failed.value) == 0

    # 3. Two accepted requests: full sequence each time
    for epoch in range(REQUESTS):
        status, _ = await host(dut, REQUEST_ADDR, REQUEST_KEY, 15)
        assert status == 1, "the accepted write is acknowledged"
        await wait_for("warm_busy", 1, 4, f"epoch {epoch} acceptance")
        # STATUS polls while quiescing are refused (ERROR) and must not delay the drain
        for _ in range(POLLS_PER_EPOCH):
            if int(dut.rst_func.value):
                break
            # Recheck reset at the actual issue edge. A faster safe sequence
            # can enter RESET_HOLD while this coroutine waits for falling clk.
            await FallingEdge(dut.clk)
            if int(dut.rst_func.value): break
            dut.host_address.value = STATUS_ADDR
            dut.host_data.value = 0
            dut.host_mask.value = 15
            dut.host_cmd.value = 1
            await RisingEdge(dut.clk)
            await ReadOnly()
            status = int(dut.host_status.value)
            reset_crossed = bool(int(dut.rst_func.value))
            await FallingEdge(dut.clk)
            dut.host_cmd.value = 0
            if reset_crossed: break  # functional reset cancels the old bus epoch
            assert status == 2, f"epoch {epoch}: quiesced host arm answered {status}, expected ERROR"
        # functional reset must be observed and held for at least the pulse
        await wait_for("rst_func", 1, bounds["quiesce_bound"] + bounds["safe_bound"], f"epoch {epoch} reset")
        for _ in range(bounds["reset_pulse"]):
            assert int(dut.rst_func.value) == 1, "rst_func released before the pulse"
            assert int(dut.warm_failed.value) == 0
            await RisingEdge(dut.clk)
            await ReadOnly()
        await wait_for("rst_func", 0, bounds["reinit_bound"], f"epoch {epoch} release")
        await wait_for("platform_ready", 1, bounds["ready_bound"] + startup, f"epoch {epoch} readiness")
        await wait_for("warm_busy", 0, 4, f"epoch {epoch} completion")
        assert int(dut.warm_failed.value) == 0, "no fault in a nominal sequence"
        assert not cke_low_seen, "the warm reset lowered CKE"
        status, value = await host(dut, STATUS_ADDR)
        assert status == 1 and value & (1 << STATUS_READY_BIT) and not value & (1 << STATUS_BUSY_BIT), hex(value)
        # the new epoch executes from the reset vector again
        await FallingEdge(dut.clk)
        retired_before = int(dut.retire_count.value)
        await wait_for("retire_valid", 1, 512, f"epoch {epoch} new-epoch retirement")
        pc = retire(dut)["pc"]
        assert pc in range(0x8000_0000, 0x8000_0010), hex(pc)
        # retire_valid is sampled before the fixture increments its counter.
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.retire_count.value) > retired_before, "no retirement after the warm reset"
    cocotb.log.info("warm reset composed: %d epochs, CKE never low, no fault", REQUESTS)
