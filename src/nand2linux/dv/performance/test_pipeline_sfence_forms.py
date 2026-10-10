"""Every sfence.vma form on the actual CPU, caches, MMU and SDRAM model:
after each remap and fence the reload sees the new frame."""
import json
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly

from src.nand2linux.dv.platform.linux_driver import initialize, load_words, retire
from .sfence_forms_program import (EXPECTED, F1_PTE, F2_PTE, MEGA_B, SIGNATURE,
                                   sfence_forms_program)


@cocotb.test(timeout_time=2400, timeout_unit='us')
async def sfence_forms(dut):
    words, names = sfence_forms_program()
    await initialize(dut)
    await load_words(dut, words)
    records = []
    try:
        for cycle in range(39900):
            await FallingEdge(dut.clk)
            await ReadOnly()
            record = retire(dut) if int(dut.retire_valid.value) else None
            await RisingEdge(dut.clk)
            if record:
                records.append((cycle, record))
                if record['pc'] == names['stop']:
                    break
        else:
            raise AssertionError('sfence forms completion bound')
        traps = [r for _, r in records if r['trap']]
        assert not traps, traps
        stores = [(r['mem_addr'], r['mem_wdata']) for _, r in records
                  if r['mem_valid'] and r['mem_write']]
        signature = [d for a, d in stores if SIGNATURE <= a < SIGNATURE + 32]
        assert signature == EXPECTED, [hex(v) for v in signature]
        remaps = [(a, d) for a, d in stores if a in (names['pte'], names['mega_pte'])]
        assert remaps == [(names['pte'], F2_PTE), (names['pte'], F1_PTE), (names['pte'], F2_PTE),
                          (names['pte'], F1_PTE), (names['mega_pte'], MEGA_B)], remaps
        fences = [r for _, r in records if (r['instruction'] & 0xfe007fff) == 0x12000073]
        assert len(fences) == 6, len(fences)  # M-mode setup, four page forms, megapage
        dut._log.info('SFENCE_FORMS_PASS retired=%d last_cycle=%d', len(records), records[-1][0])
    finally:
        Path('sfence-forms.json').write_text(json.dumps(dict(
            records=records, names=names), indent=2) + '\n')
