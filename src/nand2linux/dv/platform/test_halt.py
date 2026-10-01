"""Halt/resume architectural equivalence on the cached SoC over SDRAM, public ports only.

Runs halt_checks.halt_regression (the independent reviewer's reproducer and the
redirect-kind x gap x request-delay effect-equivalence matrix) on
n2l_halt_fixture, plus the three cache-miss/drain placements. Every case
reloads the image under reset, so every case pays the SDRAM power-up and its
own cache misses: the retained bounds are extended by that start-up allowance
only. Requires the pinned riscv64-unknown-elf toolchain (compile_program).
"""
import os
import re
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.platform.halt_checks import CACHE_CASES, halt_regression
from src.nand2linux.dv.platform.linux_driver import initialize

ROOT = Path(__file__).resolve().parents[4]
CLOCK_NS = 40
RETAINED_VARIANTS = 13 * 3 * 3
CACHED_VARIANTS = (13 + len(CACHE_CASES)) * 3 * 3


def sdram_powerup_cycles():
    """The controller's power-up length, read from its owning package."""
    text = (ROOT / 'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv').read_text()
    return int(re.search(r'SDRAM_POWERUP_CYCLES\s*=\s*(\d+)\s*;', text).group(1))


@cocotb.test()
async def cached_halt_regression(dut):
    seed = int(os.environ.get('DV_SEED', '85'))
    limit = int(os.environ.get('DV_MAX_CYCLES', '2000000'))
    # Power-up, then eight refreshes and the mode word, then the first
    # instruction/data misses of a short program: a fixed allowance, not a
    # measured minimum. It scales every retained bound (500/100/200 cycles).
    startup = sdram_powerup_cycles() + 1500
    # A halt acknowledgement may wait for one data-cache miss service (an SDRAM
    # burst read behind a possible refresh and a dirty eviction): a bounded
    # allowance added to the reproducer's 20 cycles, failing explicitly beyond it.
    ack_allowance = 200
    dut._log.info('seed=%d max_cycles=%d clock=%dns startup_allowance=%d ack_allowance=%d cycles',
                  seed, limit, CLOCK_NS, startup, ack_allowance)

    async def watchdog():
        await Timer(limit * CLOCK_NS, unit='ns')
        raise AssertionError('cached halt regression whole-test cycle watchdog')

    cocotb.start_soon(watchdog())
    await initialize(dut)
    variants, placements = await halt_regression(dut, startup=startup, ack_allowance=ack_allowance, cache_cases=True)
    assert variants == CACHED_VARIANTS, variants
    assert [p['case'] for p in placements] == [c[0] for c in CACHE_CASES], placements
    for p in placements:
        dut._log.info('placement %s (%s): request %d ack %d release %d held %d; expected %s; matched read %s fill %s victim %s',
                      p['case'], p['witness'], p['requested_at'], p['acknowledged_at'], p['released_at'], p['held'],
                      p['expected'], p['matched_pending_read'], p['matched_fill_read'], p['matched_victim_write'])
    cocotb.log.info('halt/resume architectural equivalence on the cached SoC: %d matrix variants (%d retained + %d cache cases) and %d witnessed placements PASS',
                    variants, RETAINED_VARIANTS, CACHED_VARIANTS - RETAINED_VARIANTS, len(placements))
