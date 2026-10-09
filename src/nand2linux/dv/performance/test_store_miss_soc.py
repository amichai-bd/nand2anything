"""Same fixed binaries on real CPU/caches/MC/SDRAM; no ideal-memory IPC claim."""
import hashlib
import json
import os
from collections import deque
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer
from src.nand2linux.dv.platform.cpu_source import launch as launch_cpu_source

from src.nand2linux.dv.platform.linux_driver import initialize, load_hex, retire
from src.nand2linux.dv.platform.machine_model import Machine
from src.nand2linux.dv.platform.canonical_baremetal import check_record, check_commit
from .store_miss_program import BASE, DEST, KINDS, build, image, profile_hashes

from .store_miss_events import EVENTS, observe, delta

MAX_CYCLES = 200000




class Run:
    def __init__(self, dut):
        self.d = dut
        self.cycles = 0
        self.events = dict.fromkeys(EVENTS, 0)
        self.trace = deque(maxlen=64)

    async def edge(self, halt=None, address=None):
        d = self.d
        updates={'host_cmd':int(address is not None)}
        if halt is not None:updates['halt']=halt
        if address is not None:updates.update(host_address=address,host_mask=15)
        await launch_cpu_source(d,**updates)
        await FallingEdge(d.clk)
        await Timer(1, unit='ns')
        await ReadOnly()
        before,tail = int(d.retire_count.value),int(d.retire_tail.value)
        raw = retire(d) if int(d.retire_valid.value) else None
        response = int(d.host_status.value),int(d.host_read_data.value)
        observe(self.events, int(d.perf_events.value))
        row = dict(events=dict(self.events), cycle=self.cycles, raw=raw, halted=int(d.halted.value),
                   drain=int(d.warm_drain_sample.value), reads=int(d.model_reads.value),
                   writes=int(d.model_writes.value), unwritten=int(d.model_unwritten.value))
        await RisingEdge(d.clk)
        await ReadOnly()
        check_commit(before,int(d.retire_count.value),tail,int(d.retire_tail.value),raw)
        if row['halted']:
            assert raw is None, row
        self.cycles += 1
        assert self.cycles < MAX_CYCLES, ('total bound', self.cycles, list(self.trace)[-16:])
        self.trace.append(row)
        return row,response


@cocotb.test(timeout_time=MAX_CYCLES*40, timeout_unit='ns')
async def store_miss_soc(d):
    assert (int(os.environ['DV_CLOCK_HZ']),int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25000000,MAX_CYCLES,175)
    run = Run(d)
    results = []
    try:
        for kind in KINDS:
            p = build(kind)
            text = image(p)
            path = Path(f'store-miss-{kind}.hex')
            path.write_text(text)
            await FallingEdge(d.clk)
            await initialize(d)
            await load_hex(d,path)
            model = Machine(p['words'],base=BASE,size=0x10000)
            for address,value in p['initial'].items():
                model.memory[address//4] = value
            start = end = None
            retired = 0
            architectural = []
            # Includes reset initialization and instruction/data cache misses.
            for _ in range(26000):
                row,_ = await run.edge()
                raw = row['raw']
                if raw is None:
                    continue
                event = model.step()
                assert not event.trap, event
                check_record(raw,event)
                architectural.append(dict(raw,cycle=row['cycle']))
                if raw['pc'] == p['roi_start']-4:
                    start = row  # last setup retirement precedes first store stall
                if p['roi_start'] <= raw['pc'] < p['roi_end']:
                    retired += 1
                if model.pc == p['stop']:
                    end = row
                    break
            else:
                raise AssertionError(('ROI progress',kind,list(run.trace)[-16:]))
            assert start is not None and retired == p['roi_instructions'], (kind,retired,p)
            # Only the terminal self-jump can be younger than the ROI. Stop
            # fetch, retain every architectural retirement through halt, then
            # require BOTH D and MC drain (sample bits2 and3 respectively).
            for _ in range(2000):
                row,_ = await run.edge(halt=1)
                if row['raw'] is not None:
                    check_record(row['raw'],model.step())
                    assert row['raw']['pc'] == p['stop'], row
                if row['halted'] and row['drain'] & 12 == 12:
                    drained = row
                    break
            else:
                raise AssertionError(('post-ROI drain',kind,list(run.trace)[-16:]))
            # Host coherent reads verify every destination word, including
            # untouched words in partially stored lines. These are outside ROI.
            readback = []
            for address in range(DEST,DEST+16*p['lines'],4):
                for _ in range(256):
                    row,response = await run.edge(address=address)
                    assert row['halted'] and row['raw'] is None
                    assert response[0] in (0,1), (kind,address,response)
                    if response[0] == 1:
                        assert response[1] == p['expected'][address], (kind,hex(address),response,p['expected'][address])
                        readback.append([address,response[1]])
                        break
                else:
                    raise AssertionError(('host read bound',kind,hex(address)))
                await run.edge()  # release held request before another admission
            assert int(d.model_unwritten.value) == 0, (kind,'uninitialized device read')
            cycles = end['cycle']-start['cycle']
            results.append(dict(kernel=kind,binary_sha256=p['binary_sha256'],
                image_sha256=hashlib.sha256(text.encode()).hexdigest(),lines=p['lines'],
                cycles=cycles,retired=retired,ipc=retired/cycles,
                drain_tail_cycles=drained['cycle']-end['cycle'],
                through_drain_cycles=drained['cycle']-start['cycle'],
                roi_events=delta(start['events'],end['events']),
                through_drain_events=delta(start['events'],drained['events']),
                roi_reads=end['reads']-start['reads'],roi_writes=end['writes']-start['writes'],
                through_drain_reads=drained['reads']-start['reads'],
                through_drain_writes=drained['writes']-start['writes'],
                roi_start_cycle=start['cycle'],roi_end_cycle=end['cycle'],
                drained_cycle=drained['cycle'],readback=readback,architectural=architectural))
            d._log.info('STORE_MISS_SOC %s cycles=%d retired=%d IPC=%.4f drain_tail=%d',
                        kind,cycles,retired,retired/cycles,drained['cycle']-end['cycle'])
    finally:
        Path('store-miss-soc.json').write_text(json.dumps(dict(clock_hz=25000000,seed=175,
            max_cycles=MAX_CYCLES,cache_set_bits=8,line_bytes=16,ways=4,
            environment='canonical cached SoC, 25MHz CL2 SDRAM model',
            profile_sha256=profile_hashes(),
            cycles=run.cycles,results=results),indent=2)+'\n')
        Path('store-miss-soc-tail.json').write_text(json.dumps(list(run.trace),indent=2)+'\n')
