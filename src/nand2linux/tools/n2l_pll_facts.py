"""Clock facts of the nand2linux board PLL, read from their altpll sources.

An altpll phase is a picosecond count. The controller c1 is four times
CPU/MC c0; device c2 is 100 MHz at -3000 ps. Pixel/DAC c3/c4 stay 25 MHz.
Both memory clocks share the PLL VCO and are timed synchronously.
"""
from __future__ import annotations

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[3]

PLL_SOURCES = {
    'de2_115': 'src/nand2linux/rtl/other/n2l_de2_115_pll.sv',
}
# altpll output indices of the SDRAM device and controller clocks
SDRAM_OUTPUT = 2
MEMORY_OUTPUT = 1
BOARD_CLOCK_HZ = {100_000_000: 'de2_115'}


def _parameter(text: str, name: str) -> int:
    match = re.search(r'\.' + re.escape(name) + r'\s*\(\s*"?(-?[0-9]+)"?\s*\)', text)
    if match is None:
        raise ValueError(f'altpll parameter {name} missing')
    return int(match.group(1))


def pll_outputs(text: str) -> dict[int, dict[str, int]]:
    """Each used output: period_ps, hz, phase_ps (as written) and phase_deg (0..359)."""
    inclk_ps = _parameter(text, 'inclk0_input_frequency')
    outputs = {}
    for index in range(int(_parameter(text, 'width_clock'))):
        used = re.search(r'\.port_clk' + str(index) + r'\s*\(\s*"PORT_USED"\s*\)', text)
        if used is None:
            continue
        period_ps = inclk_ps * _parameter(text, f'clk{index}_divide_by') // _parameter(text, f'clk{index}_multiply_by')
        phase_ps = _parameter(text, f'clk{index}_phase_shift')
        outputs[index] = dict(period_ps=period_ps, hz=10**12 // period_ps, phase_ps=phase_ps,
                              phase_deg=(phase_ps % period_ps) * 360 // period_ps)
    return outputs


def board_pll_outputs(board: str, root: Path = ROOT) -> dict[int, dict[str, int]]:
    return pll_outputs((root / PLL_SOURCES[board]).read_text())


def device_clock_shift_ps(board: str, root: Path = ROOT) -> int:
    """Device edge offset modulo its controller period, in ps."""
    output = board_pll_outputs(board, root)[SDRAM_OUTPUT]
    return output['phase_ps'] % output['period_ps']


def half_period_outputs(outputs: dict[int, dict[str, int]]) -> list[int]:
    """Outputs whose phase shift is exactly half their own period (180 degrees)."""
    return [index for index, output in outputs.items()
            if output['phase_ps'] * 2 == output['period_ps']]
