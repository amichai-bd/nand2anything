"""Older accepted store fills survive a younger precise fault on real SoC."""
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer
from src.nand2linux.dv.platform.cpu_source import launch as launch_cpu_source
from src.nand2linux.dv.platform.linux_driver import initialize, load_hex, retire
from src.nand2linux.dv.platform.machine_model import Machine
from src.nand2linux.dv.platform.canonical_baremetal import check_commit
from .store_fault_program import build, check_readback
from .store_miss_program import BASE, DEST, image


@cocotb.test(timeout_time=30000*40, timeout_unit='ns')
async def pending_stores_fault(d):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25000000, 30000, 175)
    p = build()
    path = Path('store-fault.hex')
    path.write_text(image(p))
    await initialize(d)
    await load_hex(d,path)
    model = Machine(p['words'],base=BASE,size=0x10000)
    for address,value in p['initial'].items():
        model.memory[address//4] = value
    pending,records,requests,overlap = {},[],[],[]
    readback, fill_events, accepted_stores = [], [], []
    done = False
    try:
        for cycle in range(24000):
            if done:await launch_cpu_source(d,halt=1)
            await FallingEdge(d.clk)
            await Timer(1,unit='ns')
            await ReadOnly()
            # Old response leaves before a legal new acceptance at this edge.
            if int(d.dc_fill_return.value):
                ident = int(d.dc_return_id.value)
                assert ident in pending, ('unowned fill return',cycle,ident,pending)
                fill_events.append(dict(cycle=cycle,kind='return',owner=ident,line=pending[ident]))
                pending.pop(ident)
            if int(d.dc_fill_accept.value):
                ident = int(d.dc_fill_id.value)
                assert ident not in pending, ('reused fill owner',cycle,ident)
                pending[ident] = int(d.dc_fill_line.value)
                fill_events.append(dict(cycle=cycle,kind='accept',owner=ident,line=pending[ident]))
            if int(d.trap_accept.value) and int(d.execute_pc.value) == p['fault']:
                live = [line for line in pending.values() if DEST>>4 <= line < (DEST>>4)+4]
                if live:
                    overlap.append(dict(cycle=cycle,pending=list(live)))
            if int(d.core_accept.value):
                requests.append((int(d.slot_pc.value),int(d.core_address.value),int(d.core_write.value)))
                if int(d.core_write.value):
                    accepted_stores.append((int(d.slot_pc.value),int(d.core_address.value),
                                            int(d.core_mask.value),int(d.core_data.value)))
            raw = retire(d) if int(d.retire_valid.value) else None
            before,tail = int(d.retire_count.value),int(d.retire_tail.value)
            halted = int(d.halted.value)
            drained = int(d.dc_drained.value) and int(d.mc_drained.value)
            assert not halted or raw is None, ('retired while halted',cycle,raw)
            if raw:
                e = model.step()
                checks = dict(pc=e.pc,instruction=e.instruction,trap=e.trap,
                              rf_write_en=e.rd_write,mem_valid=e.memory_valid,priv=3)
                if e.trap:
                    checks['trap_cause'] = e.cause
                if e.rd_write:
                    checks.update(rf_rd=e.rd_address,rf_data=e.rd_write_data)
                if e.memory_valid:
                    checks.update(mem_addr=e.memory_address,mem_write=e.memory_write,
                                  mem_byte_en=e.memory_write_mask or e.memory_read_mask)
                    checks['mem_wdata' if e.memory_write else 'mem_rdata'] = e.memory_write_data if e.memory_write else e.memory_read_data
                csr = (e.instruction & 127) == 0x73 and ((e.instruction >> 12) & 7) != 0
                checks['csr_valid'] = int(csr)
                if csr:
                    checks.update(csr_addr=0x305,csr_write=1,csr_wdata=p['handler'])
                assert all(raw[k] == v for k,v in checks.items()), (cycle,checks,raw)
                records.append(dict(raw,cycle=cycle))
                if raw['pc'] == p['stop']:
                    done = True
            await RisingEdge(d.clk)
            await ReadOnly()
            check_commit(before,int(d.retire_count.value),tail,int(d.retire_tail.value),raw)
            if done and halted and drained:
                assert not pending
                break
        else:
            raise AssertionError(('fault/drain progress',pending,records[-16:]))
        assert overlap, 'trap never overlapped an unreturned accepted store fill'
        assert len([r for r in records if r['trap']]) == 1
        expected = [(pc,DEST+16*i,1) for i,pc in enumerate(p['store_pcs'])]
        expected += [(p['handler']+4*i,DEST+16*i,0) for i in range(5)]
        assert requests == expected, ('accepted effects',requests,expected)
        expected_stores = [(pc,DEST+16*i,15,p['values'][i]) for i,pc in enumerate(p['store_pcs'])]
        assert accepted_stores == expected_stores, ('accepted store bytes',accepted_stores,expected_stores)
        assert p['poison'] not in [r['pc'] for r in records]
        # Handler loads may have used early forwarding. Read every word again
        # only after fills have installed, including untouched words/sentinel.
        async def host_edge(address=None):
            nonlocal cycle
            updates={'host_cmd':int(address is not None)}
            if address is not None:updates.update(host_address=address,host_mask=15)
            await launch_cpu_source(d,**updates)
            await FallingEdge(d.clk)
            await Timer(1,unit='ns')
            await ReadOnly()
            assert int(d.halted.value) and not int(d.retire_valid.value), 'CPU resumed during readback'
            before,tail = int(d.retire_count.value),int(d.retire_tail.value)
            response = int(d.host_status.value),int(d.host_read_data.value)
            await RisingEdge(d.clk)
            await ReadOnly()
            check_commit(before,int(d.retire_count.value),tail,int(d.retire_tail.value),None)
            cycle += 1
            assert cycle < 30000, ('total progress bound',cycle)
            return response

        for address in sorted(p['expected']):
            for _ in range(256):
                status,value = await host_edge(address)
                assert status in (0,1), ('host read rejected',hex(address),status)
                if status == 1:
                    assert value == p['expected'][address], ('post-drain word',hex(address),value,p['expected'][address])
                    readback.append([address,value])
                    break
            else:
                raise AssertionError(('post-drain read timeout',hex(address)))
            await host_edge()  # deassert the held command before the next read
        check_readback(p,readback)
        d._log.info('PENDING_STORES_FAULT PASS cycles=%d overlaps=%d readback_words=%d',
                    cycle+1,len(overlap),len(readback))
    finally:
        Path('store-fault-soc.json').write_text(json.dumps(dict(records=records,requests=requests,
            overlap=overlap,pending=pending,fill_events=fill_events,readback=readback,
            accepted_stores=accepted_stores),indent=2)+'\n')
