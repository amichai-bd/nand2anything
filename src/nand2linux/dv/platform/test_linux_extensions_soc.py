"""The Linux atomics / privilege / Sv32 oracle on the cached SoC over SDRAM, public ports only.

Runs test_linux_extensions.linux_extensions_vectors (the unchanged retained
oracle: LR/SC, every word AMO, misaligned and illegal atomics, M/S/U
transitions and delegation, U-mode and S-mode negatives, Sv32 translation and
seven PTE/permission faults) on n2l_halt_fixture. Every program reloads
under reset and restarts the SDRAM power-up, so each program's retained cycle
bound is extended by one fixed start-up allowance; the signature and trap
expectations are byte-identical to the retained target. Requires the pinned
riscv64-unknown-elf gcc 13.2.0 (compile_program checks it; objcopy and nm are
resolved from PATH and recorded by the supervising runner).
"""
import os
import re
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

from src.nand2linux.dv.platform.linux_driver import initialize
from src.nand2linux.dv.platform.test_linux_extensions import PROGRAM_COUNT, RETIRE_BOUND, linux_extensions_vectors

ROOT = Path(__file__).resolve().parents[4]
CLOCK_NS = 40
# Power-up (package constant) plus the initialization refreshes, the mode word
# and a short program's first misses: the same fixed allowance the halt
# regression uses. Not a measured minimum.
STARTUP_MARGIN_CYCLES = 1500
# load_hex spends a reset edge, the image-load edge, one settling edge and the
# release edge before the program's first cycle is counted.
LOAD_OVERHEAD_CYCLES = 8


def sdram_powerup_cycles():
    """The controller's power-up length from its owning package; fail closed."""
    text = (ROOT / 'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv').read_text()
    match = re.search(r'localparam int SDRAM_POWERUP_CYCLES\s*=\s*(\d+)\s*;', text)
    if match is None:
        raise AssertionError('SDRAM_POWERUP_CYCLES not found in n2l_sdram_pkg.sv')
    return int(match.group(1))


def cycle_budget(startup):
    """Whole-test cycle budget: every program at its extended bound plus its load."""
    return PROGRAM_COUNT * (RETIRE_BOUND + startup + LOAD_OVERHEAD_CYCLES)


@cocotb.test()
async def cached_linux_extensions(dut):
    seed = int(os.environ.get('DV_SEED', '85'))
    limit = int(os.environ['DV_MAX_CYCLES'])
    startup = sdram_powerup_cycles() + STARTUP_MARGIN_CYCLES
    budget = cycle_budget(startup)
    dut._log.info('seed=%d programs=%d per_program_bound=%d (retained %d + startup %d) load_overhead=%d budget=%d max_cycles=%d clock=%dns',
                  seed, PROGRAM_COUNT, RETIRE_BOUND + startup, RETIRE_BOUND, startup, LOAD_OVERHEAD_CYCLES, budget, limit, CLOCK_NS)
    # The registry's max_cycles is the derived budget, not a tuned number; a
    # mismatch is a configuration error, never a reason to inflate the bound.
    assert limit == budget, (limit, budget)

    async def watchdog():
        await Timer(limit * CLOCK_NS, unit='ns')
        raise AssertionError(f'cached Linux extensions whole-test cycle watchdog ({limit} cycles)')

    cocotb.start_soon(watchdog())
    await initialize(dut)
    executed = await linux_extensions_vectors(dut, startup=startup)
    assert executed == PROGRAM_COUNT, (executed, PROGRAM_COUNT)
    cocotb.log.info('Linux AMO/LRSC, negative atomic, M/S/U delegation and Sv32 vectors PASS on the cached SoC (%d programs)', executed)
