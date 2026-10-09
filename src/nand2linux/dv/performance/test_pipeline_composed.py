"""Real CPU/cache/SDRAM and simulated UART: ordered effects and admission cost."""

import json
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer
from src.nand2linux.dv.platform.cpu_source import launch as launch_cpu_source

from src.nand2linux.dv.platform.linux_driver import host, initialize, load_words, retire
from .pipeline_composed_program import BASE, HOT, COLD, UART, program, trap_program

FIELDS = ('core_accept','device_wait','core_write','core_address','core_data','core_mask',
          'uart_read','uart_pop','uart_push','uart_push_byte','uart_resident',
          'uart_head_byte','execute_pc','slot_pc','ma2_pc','wb_pc','memory_hold',
          'data_ready','cache_accept','request_address','cache_write','halted',
          'fetch_accept','fetch_pc','decode_valid','decode_pc',
          'ma2_valid','wb_valid','trap_accept','trap_cause','redirect')


def check(samples, records, words, names, effects):
    expected_pcs = list(range(BASE,names['stop']+4,4))
    assert [r['pc'] for _,r in records] == expected_pcs, records
    by_pc = {r['pc']:(cycle,r) for cycle,r in records}
    for _,r in records:
        assert not r['trap'] and r['instruction'] == words[(r['pc']-BASE)//4], r
        if r['rf_write_en']:
            assert r['rf_rd'] == ((r['instruction'] >> 7) & 31), r
    # A device access presented in Q103H behind an unresolved older RAM
    # access waits (no device request) and is replayed (#304): only its
    # executed presentation is the accepted request
    waited = [s for s in samples if s['core_accept'] and s['device_wait']]
    accepted = [s for s in samples if s['core_accept'] and not s['device_wait']]
    assert len(accepted) == len(effects), (accepted,effects)
    for request, effect in zip(accepted,effects):
        assert not request['memory_hold'], request
        assert (request['slot_pc'],request['core_address'],request['core_write'],request['core_mask']) == (
            effect['pc'],effect['address'],effect['write'],effect['mask']), (request,effect)
        cycle, r = by_pc[effect['pc']]
        assert cycle > request['cycle'], (request,r)
        assert (r['mem_valid'],r['mem_addr'],r['mem_write'],r['mem_byte_en']) == (
            1,effect['address'],effect['write'],effect['mask']), (effect,r)
        if effect['write']:
            assert request['core_data'] == r['mem_wdata'] == effect['value'], (request,r,effect)
        else:
            assert r['rf_write_en'] and r['rf_data'] == effect['value'], (effect,r)
    pops = [s for s in samples if s['uart_read']]
    assert [s['slot_pc'] for s in pops] == [names['uart_first'],names['uart_second']], pops
    consumed = [s for s in samples if s['uart_pop']]
    assert [s['cycle'] for s in consumed] == [s['cycle'] for s in pops], (consumed,pops)
    pushes = [s for s in samples if s['uart_push']]
    assert [s['uart_push_byte'] for s in pushes] == [0x5a,0xa6], pushes
    second_push = pushes[1]
    # The second sentinel enters only after the first read popped (the
    # receiver holds one byte with its FIFO disabled) and stays resident
    # until the second read: a repeated pop would have destroyed it
    assert pops[0]['cycle'] < second_push['cycle'] < pops[1]['cycle'], (pops, second_push)
    # (inclusive of the popping read's own edge: with back-to-back admission,
    # #304, the second read can pop the cycle after the push)
    resident_held = [s for s in samples if second_push['cycle'] < s['cycle'] <= pops[1]['cycle'] and
                     s['uart_resident'] and s['uart_head_byte'] == 0xa6]
    assert resident_held, 'second sentinel never resided in the UART receiver'
    # The destructive UART read is admitted like any ordinary access (its
    # physical address is known only in Q103H, platform MAS "Data-side VIPT
    # and late faults"), so it cannot overlap the older RAM miss: it issues
    # only after that miss has left the hold, never during it
    cold_held = [s['cycle'] for s in samples if s['memory_hold'] and s['wb_pc'] == names['cold']]
    assert cold_held, 'the cold load never held the pipeline'
    assert not any(s['uart_read'] or s['core_accept'] for s in samples if s['memory_hold'])
    held_mmio = [s for s in samples if s['uart_read'] and s['cycle'] <= max(cold_held)]
    assert not held_mmio and pops[0]['cycle'] > max(cold_held), (pops, max(cold_held))
    intervals = {}
    for kind,count in [('hot_load',8),('hot_store',4)]:
        group = [s for s in accepted if s['slot_pc'] in [names[f'{kind}_{i}'] for i in range(count)]]
        intervals[kind] = [b['cycle']-a['cycle'] for a,b in zip(group,group[1:])]
        assert all(value >= 1 for value in intervals[kind]), intervals
        # Back-to-back admission (#304): adjacent hits within a fetched line
        # must witness II1.
        assert 1 in intervals[kind], ('no back-to-back throughput witness',kind,intervals)
    # Ready buffered fetch crosses one edge into actual Decode. Exclude an
    # instruction killed by a redirect; this program has none before stop.
    buffered_edges = 0
    for previous,current in zip(samples,samples[1:]):
        if previous['fetch_accept'] and not previous['halted']:
            assert current['decode_valid'] and current['decode_pc'] == previous['fetch_pc'], (previous,current)
            buffered_edges += 1
    assert buffered_edges
    # Every waited presentation is a device access that later executes,
    # raising no device strobe while it waits
    for s in waited:
        assert s['core_address'] >= UART and s['core_address'] < UART+0x100, s
        assert not s['uart_read'] and not s['uart_pop'], ('device strobe while waiting', s)
        assert any(a['slot_pc'] == s['slot_pc'] and a['cycle'] > s['cycle'] for a in accepted), s
    # Positive retry witness: the first UART read directly behind the cold
    # miss is presented while that miss is unresolved, waits exactly once and
    # executes exactly once (its single pop is checked above)
    first = names['uart_first']
    assert [s['slot_pc'] for s in waited] == [first], ('MMIO retry behind an unresolved RAM access', waited)
    assert len([a for a in accepted if a['slot_pc'] == first]) == 1, accepted
    assert len([s for s in pops if s['slot_pc'] == first]) == 1, pops
    return dict(initiation_intervals=intervals, device_waits=[s['cycle'] for s in waited],
        admission_blocked_cycles=sum(not s['data_ready'] for s in samples
            if any(s['execute_pc'] == effect['pc'] and effect['address'] != UART for effect in effects)),
        mmio_held_cycles=len(held_mmio), uart_read_requests=len(pops), uart_consumed_bytes=len(consumed),
        uart_second_push_cycle=second_push['cycle'], uart_second_resident_edges=len(resident_held),
        accepted_requests=len(accepted), fetch_decode_edges=buffered_edges)


async def check_uart_plic_irq(dut):
    """Exercise the real SoC UART input and PLIC source after the CPU halts."""
    await launch_cpu_source(dut,halt=1)
    for _ in range(1000):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.halted.value):
            break
    else:
        raise AssertionError('CPU did not halt before UART/PLIC witness')

    assert int(dut.uart_irq_pin.value) == int(dut.plic_uart_source.value) == 0
    status, _ = await host(dut, UART + 1, 1, mask=1)  # IER: receive data
    assert status == 1
    status, ier = await host(dut, UART + 1, mask=1)
    assert status == 1 and ((ier >> 8) & 0xff) == 1, (status, ier)
    assert int(dut.plic_uart_source.value) == 0

    await FallingEdge(dut.clk)
    dut.rx_valid.value = 1
    dut.rx_byte.value = 0x3c
    for cycle in range(32):
        await Timer(1, unit='ns')
        await ReadOnly()
        accepted = int(dut.uart_push.value)
        if accepted:
            assert int(dut.uart_irq_pin.value) == int(dut.plic_uart_source.value) == 0
        await RisingEdge(dut.clk)
        await ReadOnly()
        if accepted:
            assert int(dut.uart_irq_pin.value) == int(dut.plic_uart_source.value) == 1
            break
        await FallingEdge(dut.clk)
        dut.rx_valid.value = 0
    else:
        raise AssertionError('RX byte did not reach the composed UART')

    await FallingEdge(dut.clk)
    dut.rx_valid.value = 0
    status, value = await host(dut, UART, mask=1)  # RBR pop
    assert status == 1 and (value & 0xff) == 0x3c, (status, value)
    assert int(dut.uart_irq_pin.value) == int(dut.plic_uart_source.value) == 0
    return dict(received=0x3c, raised=1, cleared=1)


@cocotb.test(timeout_time=2400, timeout_unit='us')
async def pipeline_composed(dut):
    words,names,effects = program()
    await initialize(dut)
    await load_words(dut,words)
    samples, records = [], []
    injected = False
    second_injected = False
    second_injection_cycle = None
    try:
        for cycle in range(59900):
            await FallingEdge(dut.clk)
            # One byte arrives through the public simulated console path. The
            # first named UART read must consume it exactly once despite hold.
            send = not injected and records and records[-1][1]['pc'] == names['warmup']
            # Refill the receiver after the first read popped. An erroneous
            # repeated pop would destroy this distinct sentinel
            send_second = not second_injected and any(s['uart_pop'] for s in samples)
            dut.rx_valid.value = int(bool(send or send_second))
            dut.rx_byte.value = 0xa6 if send_second else 0x5a
            if send:
                injected = True
            if send_second:
                second_injected = True
                second_injection_cycle = cycle
            await Timer(1,unit='ns')
            await ReadOnly()
            row = dict(cycle=cycle, **{name:int(getattr(dut,name).value) for name in FIELDS})
            samples.append(row)
            record = retire(dut) if int(dut.retire_valid.value) else None
            before = int(dut.retire_count.value)
            await RisingEdge(dut.clk)
            await ReadOnly()
            assert int(dut.retire_count.value) == before+(record is not None)
            if record:
                records.append((cycle,record))
                assert not record['trap'], record
                if record['pc'] == names['stop']:
                    break
        else:
            raise AssertionError('composed pipeline cycle bound')
        assert injected and second_injected
        result = check(samples,records,words,names,effects)
        result['uart_plic_irq'] = await check_uart_plic_irq(dut)
        result['second_rx_during_hold_cycle'] = second_injection_cycle
        Path('pipeline-composed-result.json').write_text(json.dumps(result,indent=2)+'\n')
    finally:
        Path('pipeline-composed.json').write_text(json.dumps(dict(
            samples=samples,records=records,names=names,effects=effects),indent=2)+'\n')


@cocotb.test(timeout_time=2400, timeout_unit='us')
async def pipeline_trap(dut):
    """An older MA2 load must finish before the younger Execute trap retires."""
    words,names = trap_program()
    await initialize(dut)
    await load_words(dut,words)
    samples,records = [],[]
    try:
        for cycle in range(59900):
            await FallingEdge(dut.clk)
            await Timer(1,unit='ns')
            await ReadOnly()
            samples.append(dict(cycle=cycle, **{name:int(getattr(dut,name).value) for name in FIELDS}))
            record = retire(dut) if int(dut.retire_valid.value) else None
            await RisingEdge(dut.clk)
            await ReadOnly()
            if record:
                records.append((cycle,record))
                if record['pc'] == names['stop']:
                    break
        else:
            raise AssertionError('older-load trap completion bound')
        expected = (list(range(BASE,names['trap']+4,4)) +
                    list(range(names['handler'],names['handler']+16,4)) +
                    list(range(names['trap']+4,names['stop']+4,4)))
        assert [r['pc'] for _,r in records] == expected, records
        for _,r in records:
            assert r['instruction'] == words[(r['pc']-BASE)//4], r
        traps = [(cycle,r) for cycle,r in records if r['trap']]
        assert len(traps) == 1 and traps[0][1]['pc'] == names['trap'] and traps[0][1]['trap_cause'] == 11, traps
        loaded = next((cycle,r) for cycle,r in records if r['pc'] == names['load'])
        assert loaded[0] < traps[0][0] and loaded[1]['rf_data'] == 0x66778899
        stored = next(r for _,r in records if r['pc'] == names['store'])
        assert stored['mem_write'] and stored['mem_addr'] == HOT and stored['mem_wdata'] == 0x6677889a
        requests = [s for s in samples if s['core_accept'] and not s['device_wait']]
        assert [(s['slot_pc'],s['core_address'],s['core_write']) for s in requests] == [
            (names['load'],COLD,0),(names['store'],HOT,1)], requests
        assert all(not s['memory_hold'] for s in requests)
        overlap = [s for s in samples if s['ma2_pc'] == names['load'] and
                   s['ma2_valid'] and s['execute_pc'] == names['trap'] and
                   s['trap_accept'] and s['redirect'] and s['trap_cause'] == 11 and
                   not s['memory_hold']]
        assert overlap, 'no MA2 older-load/Execute younger-trap boundary exercised'
        assert any(s['memory_hold'] and s['wb_pc'] == names['load'] for s in samples)
        Path('pipeline-trap-result.json').write_text(json.dumps(dict(
            pre_hold_overlap_cycles=[s['cycle'] for s in overlap],load_retire=loaded[0],
            trap_retire=traps[0][0],requests=len(requests)),indent=2)+'\n')
    finally:
        Path('pipeline-trap.json').write_text(json.dumps(dict(
            samples=samples,records=records,names=names),indent=2)+'\n')
