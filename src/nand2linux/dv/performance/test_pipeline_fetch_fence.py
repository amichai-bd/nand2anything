"""A dirty D line, fence.i (D-cache clean), then fetch refills the new code from RAM; fence with owed I-cache terminal effects."""
import json
from copy import deepcopy
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer

from src.nand2linux.dv.cache.cache_geometry import CacheGeometry
from src.nand2linux.dv.platform.linux_driver import initialize, load_words, retire
from .pipeline_fetch_fence_program import BASE, dirty_fence_program


def require_original_prefetch_effect(owed,effects,fence_cycle,sweep_cycle):
    original={line for line,owner in owed.items() if owner['tag']==6 and not owner['ahead']}
    assert original, 'fence lacks an original speculative memory-prefetch owner'
    matched=[r for r in effects if fence_cycle <= r['cycle'] < sweep_cycle and
             r['ic_terminal'] and r['ic_terminal_line'] in original and r['ic_array_write'] and
             not (r['ic_cancel'] and r['ic_cancel_line']==r['ic_terminal_line']) and
             not (r['ic_hit_terminal'] and r['ic_hit_line']==r['ic_terminal_line'])]
    assert matched, 'fence lacks its original speculative owner full-line array effect'
    return matched


@cocotb.test(timeout_time=2400, timeout_unit='us')
async def dirty_probe_fence(dut):
    words,names,replacement,expected_line = dirty_fence_program()
    await initialize(dut)
    await load_words(dut,words)
    fields = ('instruction_invalidate','ic_accept','ic_accept_line',
              'ic_accept_tag','ic_accept_ahead','ic_cancel','ic_cancel_line','ic_terminal','ic_terminal_line','ic_hit_terminal','ic_hit_line',
              'ic_drained','ic_owners_drained','ic_invalidating','ic_clear_tags','ic_buffer_write','ic_array_write',
              'ic_array_address','ic_array_data','ic_far_request','ic_far_line',
              'dc_writeback','dc_writeback_line','core_accept','core_write',
              'core_address','core_data','core_mask','slot_pc')
    rows,records = [],[]
    owners = {}
    stopped = False
    try:
        for cycle in range(59900):
            await FallingEdge(dut.clk)
            await Timer(1,unit='ns')
            await ReadOnly()
            r = dict(cycle=cycle,**{name:int(getattr(dut,name).value) for name in fields})
            r['owners_before'] = deepcopy(owners)
            rows.append(r)
            if r['ic_accept']:
                assert r['ic_accept_line'] not in owners and len(owners)<2, r
                owners[r['ic_accept_line']] = dict(tag=r['ic_accept_tag'],ahead=bool(r['ic_accept_ahead']),stage='lookup')
            if r['ic_drained'] or r['ic_owners_drained']:
                assert not r['owners_before'] and not r['ic_array_write'] and not r['ic_terminal'], r
                if r['ic_drained']:assert not r['ic_accept'], r
            if r['ic_far_request']:
                assert r['ic_far_line'] in owners, r
                owners[r['ic_far_line']]['stage']='memory'
            completed = set()
            if r['ic_cancel']:
                line=r['ic_cancel_line']
                assert line in owners and owners[line]==dict(tag=6,ahead=True,stage='lookup'),r
                assert not (r['ic_far_request'] and r['ic_far_line']==line),r
                assert not (r['ic_hit_terminal'] and r['ic_hit_line']==line),r
                completed.add(line)
            if r['ic_hit_terminal']:completed.add(r['ic_hit_line'])
            if r['ic_terminal']:completed.add(r['ic_terminal_line'])
            for line in completed:
                assert owners.pop(line,None) is not None, r
            record = retire(dut) if int(dut.retire_valid.value) else None
            await RisingEdge(dut.clk)
            await ReadOnly()
            if record:
                if stopped:
                    assert record['pc'] == names['stop'] and not record['trap'] and not record['mem_valid'], record
                else:
                    records.append((cycle,record))
                    stopped = record['pc'] == names['stop']
            if stopped and r['ic_drained']:
                break
        else:
            raise AssertionError('dirty probe/fence completion bound')
        expected_pcs = (list(range(BASE,names['main_end'],4))+
                        list(range(names['landing'],names['fence']+8,4))+
                        list(range(names['target'],names['stop']+4,4)))
        assert [r['pc'] for _,r in records] == expected_pcs, records
        for _,r in records:
            assert not r['trap'], r
            expected = replacement if r['pc'] == names['target'] else words[(r['pc']-BASE)//4]
            assert r['instruction'] == expected, r
        stores = [r for _,r in records if r['mem_valid'] and r['mem_write']]
        expected_stores = [(names['target'],replacement,15),(names['signature'],42,15)]
        assert [(r['mem_addr'],r['mem_wdata'],r['mem_byte_en']) for r in stores] == expected_stores, stores
        accepted = [r for r in rows if r['core_accept']]
        assert [(r['core_address'],r['core_data'],r['core_mask']) for r in accepted] == expected_stores, accepted
        assert all(r['core_write'] for r in accepted)
        target = names['target'] >> 4
        target_retire = next(c for c,r in records if r['pc'] == names['target'])
        # The modified word differs from the loaded far-memory image. There is
        # no D-cache probe (#242): fence.i cleans the D-cache (#241), writing
        # the dirty line back exactly once, and only then does the I-cache's
        # refill of that line read RAM; the line it installs carries the store
        assert words[(names['target']-BASE)//4] != replacement
        cleaned = [r['cycle'] for r in rows if r['dc_writeback'] and r['dc_writeback_line']==target]
        assert len(cleaned) == 1 and accepted[0]['cycle'] < cleaned[0], (cleaned, accepted)
        refills = [r['cycle'] for r in rows if r['ic_far_request'] and r['ic_far_line']==target]
        assert refills and min(refills) > cleaned[0], ('fetch refill before the clean', refills, cleaned)
        writes = [r for r in rows if r['ic_array_write'] and r['ic_array_data']==expected_line]
        assert writes and cleaned[0] < min(r['cycle'] for r in writes) < target_retire, (writes, cleaned)
        fences = [r for r in rows if r['instruction_invalidate']]
        assert len(fences)==1, fences
        fence = fences[0]
        owed = {int(line):tag for line,tag in fence['owners_before'].items()}
        assert any(o['tag']==6 and not o['ahead'] for o in owed.values()), 'fence did not overlap an original speculative memory-prefetch owner'
        sweep = next(r for r in rows if r['cycle'] > fence['cycle'] and r['ic_clear_tags'])
        assert not sweep['owners_before'] and sweep['ic_owners_drained'], sweep
        resumed = next(r['cycle'] for r in rows if r['cycle'] > sweep['cycle'] and not r['ic_invalidating'])
        window = [r for r in rows if fence['cycle'] <= r['cycle'] < resumed]
        assert all(r['ic_invalidating'] and not r['ic_buffer_write'] for r in window)
        terminal = []
        effects = []
        for line in owed:
            done = [r for r in rows if fence['cycle'] <= r['cycle'] < sweep['cycle'] and
                    ((r['ic_terminal'] and r['ic_terminal_line']==line) or
                     (r['ic_hit_terminal'] and r['ic_hit_line']==line) or
                     (r['ic_cancel'] and r['ic_cancel_line']==line))]
            assert len(done)==1, ('owed owner must finish exactly once before sweep',line,done)
            r = done[0]
            terminal.append(r)
            if not ((r['ic_hit_terminal'] and r['ic_hit_line']==line) or
                    (r['ic_cancel'] and r['ic_cancel_line']==line)):
                # A fill terminal consumes its own physical full-line write on
                # this edge. Neither another line's write nor a later write
                # proves the owed effect. Expected bytes come from the image.
                offset = ((line<<4)-BASE)//4
                expected = sum(words[offset+i] << (32*i) for i in range(4))
                if line == target:expected = expected_line
                geometry = CacheGeometry.from_port(dut.ic_set_bits, dut.ic_way_bits, data_side=False)
                assert r['ic_array_write'] and r['ic_array_address'] >> geometry.way_bits == geometry.set_of(line << 4), (line,r)
                assert r['ic_array_data'] == expected, (line,r,expected)
                assert not r['ic_owners_drained'] and not r['ic_drained'], r
                effects.append(r)
        original_effects=require_original_prefetch_effect(owed,effects,fence['cycle'],sweep['cycle'])
        eventual_idle = next(r['cycle'] for r in rows if r['cycle'] >= resumed and r['ic_drained'])
        Path('dirty-probe-fence-result.json').write_text(json.dumps(dict(
            cleaned=cleaned[0],refill=min(refills),fence=fence['cycle'],owed=owed,
            terminal_cycles=[r['cycle'] for r in terminal],
            array_effect_cycles=[r['cycle'] for r in effects],
            original_prefetch_effect_lines=[r['ic_terminal_line'] for r in original_effects],sweep=sweep['cycle'],
            invalidation_ends=resumed,drained=eventual_idle,target_retire=target_retire),indent=2)+'\n')
    finally:
        Path('dirty-probe-fence.json').write_text(json.dumps(dict(
            rows=rows,records=records,names=names,words=words),indent=2)+'\n')
