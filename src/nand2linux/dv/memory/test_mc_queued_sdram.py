"""Queued MC owners through the real CL2 controller and SDRAM pin oracle."""
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

from .sdram_g3_oracle import Oracle, Operation, pattern, REFRESH


@cocotb.test(timeout_time=800, timeout_unit='us')
async def queued_sdram(d):
    pins = Oracle()
    cycle = 0
    expected = {}
    memory = {}
    physical = []
    responses = []
    max_owners = 0
    loaded_refreshes = 0
    d.clk.value = 0
    d.rst.value = 1
    d.mc_reset.value = 0
    for name in ('fetch_req','data_req','fill_req','word_req','line_req',
                 'fetch_req_id','fill_req_id','fill_req_demand','fill_promote_valid','fill_promote_line'):
        getattr(d,name).value = 0

    def value(name):
        return int(getattr(d,name).value)

    async def step(read=None, post=None, promote=None):
        nonlocal cycle, max_owners, loaded_refreshes
        for channel in ('fill','data','fetch'):
            getattr(d,channel+'_req').value = 0
        if read:
            channel,ident,address = read
            getattr(d,channel+'_req').value = (1 << 28) | ((0x80000000+address) >> 4)
            if channel != 'data':
                getattr(d,channel+'_req_id').value = ident
        d.line_req.value = 0 if post is None else (1 << 156) | (((0x80000000+post) >> 4) << 128) | pattern(post//16+1)
        d.fill_promote_valid.value = promote is not None
        d.fill_promote_line.value = 0 if promote is None else (0x80000000+promote) >> 4
        await Timer(19,unit='ns')
        if not value('rst'):
            if value('response_valid'):
                pins.response(value('response_data'))
            for channel in ('fill','data','fetch'):
                late = value(channel+'_late')
                payload = value(channel+'_line')
                assert value(channel+'_resp') == (late << 128) | payload
                if late:
                    ident = value(channel+'_late_id') if channel != 'data' else 0
                    key = channel,ident
                    assert key in expected, ('unowned late response',cycle,key)
                    address,begin,want = expected.pop(key)
                    assert payload == want, ('read bytes',cycle,key,hex(payload),hex(want))
                    if channel == 'fill':
                        assert value('fill_late_addr') == (0x80000000+address) >> 4
                    responses.append((cycle,channel,ident,address,cycle-begin))
            if read:
                assert value(read[0]+'_req_ready'), ('unexpected queue refusal',cycle,read)
                key = read[:2]
                assert key not in expected
                expected[key] = read[2],cycle,memory[read[2]]
            if post is not None:
                assert value('wr_ready'), ('posted write without credit',cycle)
                memory[post] = pattern(post//16+1)
            max_owners = max(max_owners,len(expected))
            if value('request_valid') and value('request_ready'):
                op = Operation(value('request_address'),bool(value('request_write')),
                               value('request_data'),value('request_mask'))
                pins.accept(op)
                physical.append((cycle,op.write,op.address))
            for key,(_,start,_) in expected.items():
                assert cycle-start < 6000, ('owner deadline',key,start,cycle)
        d.clk.value = 1
        await Timer(1,unit='ns')
        await Timer(19,unit='ns')
        d.clk.value = 0
        await Timer(1,unit='ns')
        if not value('rst'):
            cycle += 1
            command = value('dram_ras_n')*4+value('dram_cas_n')*2+value('dram_we_n')
            pins.pins(cycle,command,value('dram_addr'),value('dram_bank'),
                      value('dram_data'),value('dram_dqm'))
            if command == REFRESH and pins.mode_cycle is not None and expected:
                loaded_refreshes += 1
            assert cycle < 20000

    async def drain(bound=400):
        for _ in range(bound):
            await step()
            if not expected and not value('writes_pending') and value('idle') and not value('request_valid'):
                return
        raise AssertionError(('drain deadline',cycle,expected,physical[-12:]))

    try:
        for _ in range(4):
            await step()
        d.rst.value = 0
        # This line remains queued while SDRAM initializes. All three owners
        # must receive registered full-WB snapshots with no physical READ.
        await step(post=0)
        for channel in ('fill','data','fetch'):
            await step((channel,0,0))
        for _ in range(12):
            await step()
            if not expected:
                break
        assert not expected and len(responses) == 3 and not value('initialized')
        assert not physical, physical
        for _ in range(5100):
            await step()
            if value('initialized'):
                break
        else:
            raise AssertionError('SDRAM initialization deadline')
        await drain()
        assert physical == [(physical[0][0],True,0)]
        for address in range(16,144,16):
            await step(post=address)
            await drain()
        for iteration in range(16):
            # Start the eight-owner burst shortly before the earliest idle
            # refresh. With BL4, starting every batch just after drain could
            # put all refreshes in empty intervals and miss loaded coverage.
            # Use only the observed REFRESH edge, never controller age/state.
            while cycle - pins.last_refresh < 112:
                await step()
            begin = len(responses)
            physical_begin = len(physical)
            for ident in range(5):
                await step(('fill',ident,16*(ident+1)))
            for ident in range(2):
                await step(('fetch',ident,96+16*ident))
            await step(('data',0,128),promote=80)
            await drain()
            assert len(responses)-begin == 8
            assert all(r[4] < 240 for r in responses[begin:]), responses[begin:]
            operations = physical[physical_begin:]
            assert len(operations) == 8 and not any(write for _,write,_ in operations)
            assert sorted(address for _,_,address in operations) == list(range(16,144,16))
        for _ in range(20):
            await step()
        assert max_owners >= 8 and loaded_refreshes >= 3, (max_owners,loaded_refreshes)
        assert value('model_unwritten') == 0
        assert value('model_reads') == pins.accepted_reads == 128
        assert value('model_writes') == pins.accepted_writes == 9
        pins.finish()
        d._log.info('MC_QUEUED_SDRAM PASS cycles=%d responses=%d max_owners=%d loaded_refreshes=%d',
                    cycle,len(responses),max_owners,loaded_refreshes)
    finally:
        (Path(os.environ['COCOTB_RESULTS_RELATIVE_TO'])/'mc-queued-sdram.json').write_text(
            json.dumps(dict(cycle=cycle,physical=physical,responses=responses,max_owners=max_owners,
                            loaded_refreshes=loaded_refreshes),indent=2)+'\n')
