"""FENCE.I, atomics, Sv32 remap and debug halt behind pending store fills.

Every retirement is checked against store_maint_program.Oracle. Each phase
must observe an accepted, unreturned store fill of its own lines while the
ordered operation is in execute; the halt phase must still own a store fill
when the first coherent host read is issued. Host reads then check every
touched word (including untouched words of affected lines) before and after
the final drain.
"""
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer
from src.nand2linux.dv.platform.cpu_source import launch as launch_cpu_source
from src.nand2linux.dv.platform.linux_driver import initialize, load_hex, retire
from src.nand2linux.dv.platform.canonical_baremetal import check_commit
from .store_maint_program import Oracle, build
from .store_miss_program import image

BOUND = 30000


@cocotb.test(timeout_time=BOUND*40, timeout_unit='ns')
async def pending_stores_maintenance(d):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25000000, BOUND, 175)
    p = build()
    path = Path('store-maint.hex')
    path.write_text(image(p))
    await initialize(d)
    await load_hex(d, path)
    model = Oracle(p)
    executing = {p['marks'][op]: phase for phase, (op, _) in p['phases'].items()}
    lines = {phase: set(owned) for phase, (_, owned) in p['phases'].items()}
    pending, records, fill_events, accepted_stores = {}, [], [], []
    overlap = {phase: [] for phase in p['phases']}
    retired = {}
    # MPRV loads: the record's address view is not part of this oracle.
    translated = {p['marks']['load_old'], p['marks']['load_new']}
    readback, halt_overlap = [], []
    state = dict(cycle=0, done=False)

    def observe_fills():
        cycle = state['cycle']
        # An old response leaves before a legal new acceptance at this edge.
        if int(d.dc_fill_return.value):
            ident = int(d.dc_return_id.value)
            assert ident in pending, ('unowned fill return', cycle, ident, pending)
            fill_events.append(dict(cycle=cycle, kind='return', owner=ident, line=pending.pop(ident)))
        if int(d.dc_fill_accept.value):
            ident = int(d.dc_fill_id.value)
            assert ident not in pending, ('reused fill owner', cycle, ident)
            pending[ident] = int(d.dc_fill_line.value)
            fill_events.append(dict(cycle=cycle, kind='accept', owner=ident, line=pending[ident]))

    async def edge(host_address=None):
        """One clock: fills, retirement oracle and commit check."""
        updates={'host_cmd':int(host_address is not None)}
        if state['done']:updates['halt']=1
        if host_address is not None:updates.update(host_address=host_address,host_mask=15)
        await launch_cpu_source(d,**updates)
        await FallingEdge(d.clk)
        await Timer(1, unit='ns')
        await ReadOnly()
        observe_fills()
        phase = executing.get(int(d.execute_pc.value))
        if phase:
            live = sorted(set(pending.values()) & lines[phase])
            if live:
                overlap[phase].append(dict(cycle=state['cycle'], lines=live))
        if int(d.core_accept.value) and int(d.core_write.value):
            accepted_stores.append((int(d.slot_pc.value), int(d.core_address.value),
                                    int(d.core_mask.value), int(d.core_data.value)))
        raw = retire(d) if int(d.retire_valid.value) else None
        before, tail = int(d.retire_count.value), int(d.retire_tail.value)
        halted = int(d.halted.value)
        assert not halted or raw is None, ('retired while halted', state['cycle'], raw)
        response = int(d.host_status.value), int(d.host_read_data.value)
        if raw:
            e = model.step()
            plain = (e.instruction & 127) in (0x03, 0x23) and e.pc not in translated
            checks = dict(pc=e.pc, instruction=e.instruction, trap=0, rf_write_en=e.rd_write, priv=3)
            if e.rd_write:
                checks.update(rf_rd=e.rd_address, rf_data=e.rd_write_data)
            if plain:
                checks.update(mem_valid=1, mem_write=e.memory_write, mem_addr=e.memory_address,
                              mem_byte_en=15)
                checks['mem_wdata' if e.memory_write else 'mem_rdata'] = (
                    e.memory_write_data if e.memory_write else e.memory_read_data)
            csr = (e.instruction & 127) == 0x73 and ((e.instruction >> 12) & 7) != 0
            checks['csr_valid'] = int(csr)
            if csr:
                checks['csr_addr'] = e.instruction >> 20
            assert all(raw[k] == v for k, v in checks.items()), (state['cycle'], checks, raw)
            records.append(dict(raw, cycle=state['cycle']))
            retired.setdefault(raw['pc'], []).append(raw)
            if raw['pc'] == p['marks']['stop']:
                state['done'] = True
        await RisingEdge(d.clk)
        await ReadOnly()
        check_commit(before, int(d.retire_count.value), tail, int(d.retire_tail.value), raw)
        state['cycle'] += 1
        assert state['cycle'] < BOUND, ('total progress bound', state['cycle'], pending, records[-8:])
        return halted, response

    async def coherent_read(address):
        for _ in range(256):
            _, (status, value) = await edge(address)
            assert status in (0, 1), ('host read rejected', hex(address), status)
            if status == 1:
                await edge()  # deassert the held command before the next read
                return value
        raise AssertionError(('host read timeout', hex(address)))

    try:
        while True:
            halted, _ = await edge()
            if halted:
                break
        # Halt arrives right behind four cold stores: their fills are still owed.
        halt_overlap = sorted(set(pending.values()) & set(p['halt_lines']))
        assert halt_overlap, ('halt drained every halt-phase fill', pending, fill_events[-8:])
        for address in sorted(p['expected']):
            value = await coherent_read(address)
            assert value == p['expected'][address], ('halted coherent word', hex(address),
                                                    hex(value), hex(p['expected'][address]))
            readback.append([address, value])
        while pending or not (int(d.dc_drained.value) and int(d.mc_drained.value)):
            await edge()
        for address in sorted(p['expected']):
            value = await coherent_read(address)
            assert value == p['expected'][address], ('drained word', hex(address), hex(value))
        assert not [r for r in records if r['trap']], 'unexpected trap'
        for mark, occurrence, register, value in p['results']:
            got = retired[p['marks'][mark]][occurrence]
            assert (got['rf_rd'], got['rf_data']) == (register, value), (mark, occurrence, got)
        assert all(overlap.values()), ('ordered operation without a pending store fill', overlap)
        expected_stores = [(p['marks'][f'store_{i}'], address, 15, value)
                           for i, (address, value) in enumerate(p['stores'])]
        store_pcs = {pc for pc, _, _, _ in expected_stores}
        assert [s for s in accepted_stores if s[0] in store_pcs] == expected_stores, (
            'accepted store bytes', accepted_stores, expected_stores)
        d._log.info('PENDING_STORES_MAINTENANCE PASS cycles=%d overlaps=%s halt_lines=%d words=%d',
                    state['cycle'], {k: len(v) for k, v in overlap.items()},
                    len(halt_overlap), len(readback))
    finally:
        Path('store-maint-soc.json').write_text(json.dumps(dict(
            records=records, overlap=overlap, halt_overlap=halt_overlap, pending=pending,
            fill_events=fill_events, readback=readback, accepted_stores=accepted_stores), indent=2) + '\n')
