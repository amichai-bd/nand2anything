"""Actual CPU/cache/MMU permission checks on a previously executed physical line."""
import json
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer

from src.nand2linux.dv.platform.linux_driver import initialize, load_words, retire
from .pipeline_fetch_context_program import BASE, warm_permission_program


@cocotb.test(timeout_time=2400, timeout_unit='us')
async def warm_permission(dut):
    words,names = warm_permission_program()
    await initialize(dut)
    await load_words(dut,words)
    rows,records = [],[]
    fields = ('fetch_pc','ibuffer_valid','ibuffer_lines','fetch_translation_ready',
              'fetch_translation_page_fault','instruction_lookup','instruction_read',
              'instruction_invalidate')
    try:
        for cycle in range(59900):
            await FallingEdge(dut.clk)
            await Timer(1,unit='ns')
            await ReadOnly()
            rows.append(dict(cycle=cycle,**{name:int(getattr(dut,name).value) for name in fields}))
            record = retire(dut) if int(dut.retire_valid.value) else None
            await RisingEdge(dut.clk)
            await ReadOnly()
            if record:
                records.append((cycle,record))
                if record['pc'] == names['stop']:
                    break
        else:
            raise AssertionError('warm permission completion bound')
        expected = (list(range(BASE,names['main_end'],4))+
                    [names['virtual'],names['virtual']+4]+
                    list(range(names['handler'],names['handler']+20,4))+
                    [names['virtual']]+
                    list(range(names['fault_handler'],names['stop']+4,4)))
        assert [r['pc'] for _,r in records] == expected, records
        traps = [(c,r) for c,r in records if r['trap']]
        assert [(r['pc'],r['trap_cause'],r['priv']) for _,r in traps] == [
            (names['virtual']+4,9,1),(names['virtual'],12,1)], traps
        warm = [(c,r) for c,r in records if r['pc'] == names['virtual'] and not r['trap']]
        assert len(warm) == 1 and warm[0][1]['rf_write_en'] and warm[0][1]['rf_data'] == 42, warm
        csr = {r['csr_addr']:r['csr_rdata'] for _,r in records if r['csr_valid'] and not r['csr_write']}
        assert {addr:csr[addr] for addr in (0x342,0x343,0x341)} == {
            0x342:12,0x343:names['virtual'],0x341:names['virtual']}, csr
        stores = [r for _,r in records if r['mem_valid'] and r['mem_write']]
        assert [(r['mem_addr'],r['mem_wdata'],r['mem_byte_en']) for r in stores] == [
            (names['pte'],0x200000cf,15),(names['pte'],0x200000c7,15),
            (names['signature'],0x600d0060,15)], stores
        for _,r in records:
            if not r['trap']:
                physical = r['pc']-0x40000000 if r['priv'] == 1 else r['pc']
                assert r['instruction'] == words[(physical-BASE)//4], r
        # Stronger than a fresh denied page: the originally executed physical
        # line must still be resident during the later translation rejection.
        denied = [r for r in rows if warm[0][0] < r['cycle'] < traps[1][0] and
                  r['fetch_pc'] == names['virtual'] and r['fetch_translation_ready'] and
                  r['fetch_translation_page_fault']]
        assert denied, 'no denied revisit observed'
        for r in denied:
            assert not r['instruction_lookup'] and not r['instruction_read'], r
        resident = [r for r in denied if any(r['ibuffer_valid'] & (1<<slot) and
                    (r['ibuffer_lines'] >> (28*slot)) & ((1<<28)-1) == names['warm'] >> 4
                    for slot in range(len(dut.ibuffer_valid)))]
        assert resident, 'denied revisit did not retain the previously executed physical line'
        assert not any(r['instruction_invalidate'] for r in rows), 'sfence unexpectedly invalidated I-cache'
        Path('warm-permission-result.json').write_text(json.dumps(dict(
            first_retire=warm[0][0],fault_retire=traps[1][0],
            denied_resident_cycles=[r['cycle'] for r in resident],stores=stores),indent=2)+'\n')
    finally:
        Path('warm-permission.json').write_text(json.dumps(dict(
            rows=rows,records=records,names=names,words=words),indent=2)+'\n')
