"""The retained platform register-path oracle on the cached SoC over SDRAM, public ports only.

Runs test_linux_platform.platform_register_checks (the unchanged retained
non-halt checks: RV32I dependency forwarding from a cold I-cache, halt
acknowledgement, unmapped-bus host error, CLINT msip and free-running mtime,
16550 SCR byte lane, PLIC per-source priority) on n2l_halt_fixture. The
halt/resume portion of the retained platform_smoke is not repeated here: it is
covered by n2l_halt_regression. Only the first fetch bound receives a
start-up allowance, because the program's first fetch misses the instruction
cache after the SDRAM power-up; every expected value is byte-identical to the
retained target. Needs no toolchain (the program is four literal words).
"""
import os
import re
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.platform.linux_driver import initialize
from src.nand2linux.dv.platform.test_linux_platform import (FORWARD_BOUND, HALT_ACK_NS, HOST_CALLS, MTIME_GAP_NS,
                                                            platform_register_checks)

ROOT = Path(__file__).resolve().parents[4]
CLOCK_NS = 40
# Power-up (package constant) plus the initialization refreshes, the mode word
# and the program's first misses: the same fixed allowance the halt regression
# and the extensions port use. Not a measured minimum.
STARTUP_MARGIN_CYCLES = 1500
# initialize waits 100 ns (2.5 clocks); load_hex then spends a falling edge, the
# image-load rising edge, a settling falling/rising pair and the release falling
# edge (at most 3 clocks from its call): 5.5 clocks, covered by 8.
LOAD_OVERHEAD_CYCLES = 8
# linux_driver.host: falling edge (drive), rising edge (registered response),
# falling edge (release) and at most one more rising edge for the DONE pulse.
HOST_CALL_CYCLES = 3


def sdram_powerup_cycles():
    """The controller's power-up length from its owning package; fail closed."""
    text = (ROOT / 'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv').read_text()
    match = re.search(r'localparam int SDRAM_POWERUP_CYCLES\s*=\s*(\d+)\s*;', text)
    if match is None:
        raise AssertionError('SDRAM_POWERUP_CYCLES not found in n2l_sdram_pkg.sv')
    return int(match.group(1))


def cycle_budget(startup):
    """Whole-test cycle budget: the extended fetch bound, the two retained timers, the
    ten host operations and the load overhead, each term from its owning constant."""
    assert HALT_ACK_NS % CLOCK_NS == 0 and MTIME_GAP_NS % CLOCK_NS == 0
    return (startup + FORWARD_BOUND + HALT_ACK_NS // CLOCK_NS + MTIME_GAP_NS // CLOCK_NS
            + HOST_CALLS * HOST_CALL_CYCLES + LOAD_OVERHEAD_CYCLES)


@cocotb.test()
async def cached_platform_registers(dut):
    seed = int(os.environ.get('DV_SEED', '85'))
    limit = int(os.environ['DV_MAX_CYCLES'])
    startup = sdram_powerup_cycles() + STARTUP_MARGIN_CYCLES
    budget = cycle_budget(startup)
    dut._log.info('seed=%d fetch_bound=%d (retained %d + startup %d) halt_ack=%d mtime_gap=%d host_calls=%dx%d load_overhead=%d budget=%d max_cycles=%d clock=%dns',
                  seed, FORWARD_BOUND + startup, FORWARD_BOUND, startup, HALT_ACK_NS // CLOCK_NS, MTIME_GAP_NS // CLOCK_NS,
                  HOST_CALLS, HOST_CALL_CYCLES, LOAD_OVERHEAD_CYCLES, budget, limit, CLOCK_NS)
    # The registry's max_cycles is the derived budget, not a tuned number; a
    # mismatch is a configuration error, never a reason to inflate the bound.
    assert limit == budget, (limit, budget)

    async def watchdog():
        await Timer(limit * CLOCK_NS, unit='ns')
        raise AssertionError(f'cached platform registers whole-test cycle watchdog ({limit} cycles)')

    cocotb.start_soon(watchdog())
    await initialize(dut)
    await platform_register_checks(dut, startup=startup)
    cocotb.log.info('platform forwarding, map error, CLINT, PLIC and 16550 register paths PASS on the cached SoC')
