"""Step(c) observable per-channel response capacity, with CPU-edge scoreboards."""
import json
from pathlib import Path
import cocotb
from cocotb.triggers import Timer


async def _forward_capacity(d, channel):
    trace, deliveries = [], []
    for name in ('clk', 'clk_mem', 'mem_last', 'fetch_line_req', 'data_line_req',
                 'fill_line_req', 'fetch_req_id', 'fill_req_id', 'fill_req_demand',
                 'fill_promote_valid', 'fill_promote_line', 'wr_req_Q103H', 'wr_line_req',
                 'quiesce', 'sdram_req_ready', 'sdram_resp_valid', 'sdram_resp_data',
                 'sdram_refresh_count'):
        getattr(d, name).value = 0
    d.rst.value = 1
    d.sdram_idle.value = 1
    d.sdram_initialized.value = 1
    fast_cycle = 0

    async def edge():
        nonlocal fast_cycle
        aligned = fast_cycle % 4 == 3
        d.clk.value = 0
        d.clk_mem.value = 0
        d.mem_last.value = int(aligned)
        await Timer(5, unit='ns')
        row = {'fast_cycle': fast_cycle, 'aligned': aligned}
        for name in ('sdram_req_valid', 'sdram_req_write', 'fetch_req_ready',
                     'fill_req_ready', 'fetch_late', 'fill_late', 'data_late',
                     'fetch_late_id', 'fill_late_id', 'fetch_late_line', 'fill_late_line',
                     'data_late_line', 'drained', 'writes_pending', 'mc_fetch_accept', 'mc_fill_accept',
                     'mc_data_accept', 'mc_word_post', 'mc_line_post', 'mc_promote_pulse'):
            row[name] = int(getattr(d, name).value)
        if not int(d.rst.value):
            # Independent common-edge protocol check uses CPU public inputs,
            # published ready and the MC's observable accepted pulse.
            expected = {
                'mc_fetch_accept': bool(int(d.fetch_line_req.value) >> 28) and bool(row['fetch_req_ready']),
                'mc_fill_accept': bool(int(d.fill_line_req.value) >> 28) and bool(row['fill_req_ready']),
                'mc_data_accept': bool(int(d.data_line_req.value) >> 28),
                'mc_word_post': bool(int(d.wr_req_Q103H.value) >> 68 & 1),
                'mc_line_post': bool(int(d.wr_line_req.value) >> 156),
                'mc_promote_pulse': bool(int(d.fill_promote_valid.value)),
            }
            # Word bit positions are independently defined by the package;
            # this case does not post words (the separate word test owns it).
            for name,want in expected.items():
                assert bool(row[name]) == (aligned and want), ('shared-edge handshake',name,want,row)
        trace.append(row)
        if aligned and not int(d.rst.value):
            for channel in ('fetch', 'fill', 'data'):
                if row[channel+'_late']:
                    deliveries.append((channel, row.get(channel+'_late_id', 0),
                                       row[channel+'_late_line'], fast_cycle))
        d.clk_mem.value = 1
        if aligned:
            d.clk.value = 1
        await Timer(5, unit='ns')
        fast_cycle += 1
        return row

    async def slow(**values):
        for name,value in values.items():
            getattr(d,name).value=value
        rows=[]
        for _ in range(4):
            rows.append(await edge())
        return rows[-1]

    try:
        await slow()
        d.rst.value = 0
        await slow()
        await slow()
        a, b = 0x8001200, 0x8001300
        la, lb = 0x8877665544332211FFEEDDCCBBAA0099, 0x102030405060708090A0B0C0D0E0F001
        await slow(wr_line_req=(1<<156)|(a<<128)|la)
        await slow(wr_line_req=(1<<156)|(b<<128)|lb)
        await slow(wr_line_req=0)
        await slow(quiesce=1)
        assert any(r['sdram_req_valid'] and r['sdram_req_write'] for r in trace), 'no stalled WRITE witness'
        # Both reads queue while the held WRITE cannot reach SDRAM; quiesce
        # pauses forwarding but never cancels that already-presented WRITE.
        for owner,line in ((0,a),(1,b)):
            for _ in range(20):
                if int(getattr(d,channel+'_req_ready').value):
                    break
                await slow()
            else:
                raise AssertionError(channel+' credit never available')
            await slow(**{channel+'_line_req':(1<<28)|line, channel+'_req_id':owner})
            await slow(**{channel+'_line_req':0})
        start=len(deliveries)
        d.quiesce.value=0
        for _ in range(24):
            await edge()
        got=deliveries[start:]
        assert [(c,i,line) for c,i,line,_ in got] == [(channel,0,la),(channel,1,lb)], (got,trace[-32:])
        assert got[1][3] > got[0][3], 'two deliveries at one CPU edge'
        assert all(r['writes_pending'] for r in trace[-24:]), 'forward removed buffered WRITE'
        # Writes must still progress once the refresh/backpressure ends.
        d.sdram_req_ready.value=1
        writes=0
        for _ in range(24):
            row=await edge()
            writes += bool(row['sdram_req_valid'] and row['sdram_req_write'])
        assert writes == 2, ('WRITE progress/order',writes,trace[-24:])
        assert int(d.drained.value), ('crossing failed to drain',trace[-16:])
    finally:
        Path('mc-cross-capacity.json').write_text(json.dumps({'trace':trace,'deliveries':deliveries},indent=2)+'\n')


@cocotb.test()
async def forward_capacity(d):
    await _forward_capacity(d,'fetch')


@cocotb.test()
async def forward_fill_capacity(d):
    await _forward_capacity(d,'fill')


@cocotb.test()
async def posted_word_credits(d):
    """Q102 admission at a CPU edge posts at the next CPU edge, even if ready drops."""
    for name in ('clk','clk_mem','mem_last','fetch_line_req','data_line_req','fill_line_req',
                 'fetch_req_id','fill_req_id','fill_req_demand','fill_promote_valid',
                 'fill_promote_line','wr_req_Q103H','wr_line_req','quiesce',
                 'sdram_req_ready','sdram_resp_valid','sdram_resp_data','sdram_refresh_count'):
        getattr(d,name).value=0
    d.sdram_initialized.value=1
    d.sdram_idle.value=1
    d.rst.value=1
    posted=[]
    pending=None
    tick=0
    trace=[]
    physical=[]
    prior_cpu_ready=False
    for period in range(18):
        if period==2:d.rst.value=0
        if period==12:d.sdram_req_ready.value=1
        d.wr_req_Q103H.value=0 if pending is None else (1<<68)|(pending[0]<<36)|(15<<32)|pending[1]
        ready_before=None
        for sub in range(4):
            d.clk.value=0;d.clk_mem.value=0;d.mem_last.value=int(sub==3)
            await Timer(5,unit='ns')
            if int(d.sdram_req_valid.value) and int(d.sdram_req_ready.value):
                assert int(d.sdram_req_write.value), 'unexpected read during word test'
                physical.append((int(d.sdram_req_address.value), int(d.sdram_req_mask.value),
                                 int(d.sdram_req_data.value)))
            if sub==3:
                ready_before=bool(int(d.wr_ready.value))
                if pending is not None:
                    assert prior_cpu_ready, ('post lacks exact preceding Q102 CPU grant',period,pending)
                    assert int(d.mc_word_post.value), ('posted write disappeared',period,pending)
                    posted.append(pending)
                trace.append(dict(period=period,ready=ready_before,prior_cpu_ready=prior_cpu_ready,pending=pending,
                                  free=int(d.wr_free.value),writes_pending=int(d.writes_pending.value)))
                # Persist the pre-edge CPU credit/post witness before an
                # intentional HDL assertion can terminate a negative run.
                Path('posted-word-credits.json').write_text(json.dumps(
                    dict(trace=trace,posted=posted,physical=physical),indent=2)+'\n')
            else:assert not int(d.mc_word_post.value), ('word post on wrong phase',sub)
            d.clk_mem.value=1
            if sub==3:d.clk.value=1
            await Timer(5,unit='ns');tick+=1
        # This models the public previous-cycle reservation rather than
        # reading the MC's fresh raw fast-domain ready after the edge.
        if period>=3 and ready_before and len(posted)<4:
            pending=((0x80012000+16*len(posted))>>2,0x11220000+len(posted))
        else:pending=None
        prior_cpu_ready=ready_before
    Path('posted-word-credits.json').write_text(json.dumps(dict(trace=trace,posted=posted,physical=physical),indent=2)+'\n')
    assert len(posted)==4, posted
    expected=[((addr<<2)-0x80000000,15,data) for addr,data in posted]
    # Only bytes selected by mask are meaningful on the 128-bit bus.
    # These aligned word stores select precisely bytes 0..3.
    selected=[(addr,mask,data & 0xFFFFFFFF) for addr,mask,data in physical]
    assert selected==expected, ('word selected bytes/mask/order',physical,expected)
    assert int(d.drained.value), 'posted word/return occupancy did not drain'


@cocotb.test()
async def held_write_merge_order(d):
    """Live pre-accept merge, old-value concurrent pop/post, exact byte ordering."""
    for name in ('clk','clk_mem','mem_last','fetch_line_req','data_line_req','fill_line_req',
                 'fetch_req_id','fill_req_id','fill_req_demand','fill_promote_valid',
                 'fill_promote_line','wr_req_Q103H','wr_line_req','quiesce',
                 'sdram_req_ready','sdram_resp_valid','sdram_resp_data','sdram_refresh_count'):
        getattr(d,name).value=0
    d.rst.value=1;d.sdram_idle.value=1;d.sdram_initialized.value=1
    line=0x8001200
    initial=0x8877665544332211FFEEDDCCBBAA0099
    first_word,second_word=0xA1B2C3D4,0x10203040
    trace=[];writes=[]
    held_identity=None
    for period in range(16):
        if period==2:d.rst.value=0
        d.wr_line_req.value=((1<<156)|(line<<128)|initial) if period==4 else 0
        word,offset,mask=(first_word,1,3) if period==7 else (second_word,2,12)
        d.wr_req_Q103H.value=((1<<68)|((line*4+offset)<<36)|(mask<<32)|word) if period in (7,10) else 0
        for sub in range(4):
            d.clk.value=0;d.clk_mem.value=0;d.mem_last.value=int(sub==3)
            # First acceptance coincides with a second same-line post. Later
            # accepts see the new partial entry, never a vanished merged update.
            d.sdram_req_ready.value=int(period>10 or (period==10 and sub==3))
            await Timer(5,unit='ns')
            row=dict(period=period,sub=sub,valid=int(d.sdram_req_valid.value),
                write=int(d.sdram_req_write.value),addr=int(d.sdram_req_address.value),
                data=int(d.sdram_req_data.value),mask=int(d.sdram_req_mask.value),
                ready=int(d.sdram_req_ready.value),post=int(d.mc_word_post.value))
            trace.append(row)
            if row['valid']:
                identity=(row['valid'],row['write'],row['addr'])
                if held_identity is not None:assert identity==held_identity
                held_identity=identity if not row['ready'] else None
                if row['ready']:writes.append((row['addr'],row['mask'],row['data'],period,sub))
            d.clk_mem.value=1
            if sub==3:d.clk.value=1
            await Timer(5,unit='ns')
    def merge(before,word,offset,mask):
        for byte in range(4):
            if mask & (1<<byte):
                shift=8*(4*offset+byte)
                before=(before & ~(255<<shift)) | (((word>>(8*byte))&255)<<shift)
        return before
    after_first=merge(initial,first_word,1,3)
    expected=merge(after_first,second_word,2,12)
    physical=0
    for addr,mask,data,_,_ in writes:
        for byte in range(16):
            if mask & (1<<byte):
                physical=(physical & ~(255<<(byte*8))) | (((data>>(byte*8))&255)<<(byte*8))
    Path('held-write-merge-order.json').write_text(json.dumps(dict(trace=trace,writes=writes,
        initial=initial,after_first=after_first,expected=expected,physical=physical),indent=2)+'\n')
    assert len(writes)==2 and writes[0][:3]==(0x12000,65535,after_first), writes
    assert writes[0][3:]==(10,3), 'concurrent acceptance/merge edge absent'
    assert writes[1][0]==0x12000 and writes[1][1]==(12<<8), writes
    assert physical==expected, 'concurrent post was lost or accepted into the old snapshot'
    assert any(row['period']<10 and row['valid'] and row['data']==after_first for row in trace)
    assert int(d.drained.value) and not int(d.writes_pending.value)


@cocotb.test()
async def word_without_prior_credit(d):
    """Intentional protocol error: post on the first release edge, with no CPU grant."""
    for name in ('clk','clk_mem','mem_last','fetch_line_req','data_line_req','fill_line_req',
                 'fetch_req_id','fill_req_id','fill_req_demand','fill_promote_valid',
                 'fill_promote_line','wr_req_Q103H','wr_line_req','quiesce',
                 'sdram_req_ready','sdram_resp_valid','sdram_resp_data','sdram_refresh_count'):
        getattr(d,name).value=0
    d.sdram_initialized.value=1;d.sdram_idle.value=1;d.rst.value=1
    for tick in range(16):
        if tick==8:
            d.rst.value=0
            d.wr_req_Q103H.value=(1<<68)|((0x80012000>>2)<<36)|(15<<32)|0x12345678
            assert int(d.wr_ready.value)==0, 'negative must have no previous CPU grant'
        d.clk.value=0;d.clk_mem.value=0;d.mem_last.value=int(tick%4==3)
        await Timer(5,unit='ns')
        d.clk_mem.value=1
        if tick%4==3:d.clk.value=1
        await Timer(5,unit='ns')
    raise AssertionError('uncredited word post did not trip mem_ctrl_wr_ready_honoured')


class LogicalTakeMismatch(AssertionError):
    def __init__(self, channel, row, expected, actual):
        self.channel, self.row = channel, row
        self.expected, self.actual = expected, actual
        super().__init__(('missing/duplicate/phase take',channel,row,expected,actual))


async def _preinit_queues_and_abort(d):
    """Logical takes precede initialization; backend and CPU completions cannot."""
    for name in ('clk','clk_mem','mem_last','fetch_line_req','data_line_req','fill_line_req',
                 'fetch_req_id','fill_req_id','fill_req_demand','fill_promote_valid',
                 'fill_promote_line','wr_req_Q103H','wr_line_req','quiesce',
                 'sdram_req_ready','sdram_resp_valid','sdram_resp_data','sdram_refresh_count'):
        getattr(d,name).value=0
    d.rst.value=1;d.sdram_initialized.value=0;d.sdram_idle.value=1
    tick=0
    trace=[];takes=[];physical=[];delivered=[]
    pending_response=None
    expected={}

    async def edge():
        nonlocal tick,pending_response
        aligned=tick%4==3
        d.clk.value=0;d.clk_mem.value=0;d.mem_last.value=int(aligned)
        # Independent backend: one response four fast edges after a grant.
        response_due=pending_response is not None and pending_response[0]==tick
        d.sdram_resp_valid.value=int(response_due)
        if response_due:
            d.sdram_resp_data.value=pending_response[1]
        await Timer(5,unit='ns')
        row=dict(tick=tick,aligned=aligned,initialized=int(d.sdram_initialized.value))
        for channel in ('fetch','fill','data'):
            take=int(getattr(d,'mc_'+channel+'_accept').value)
            request=int(getattr(d,channel+'_line_req').value)
            valid=bool(request>>28)
            ready=True if channel=='data' else bool(int(getattr(d,channel+'_req_ready').value))
            if not int(d.rst.value):
                expected_take=aligned and valid and ready
                if bool(take)!=expected_take:
                    raise LogicalTakeMismatch(channel,row,expected_take,bool(take))
            if take:
                owner=0 if channel=='data' else int(getattr(d,channel+'_req_id').value)
                takes.append((channel,owner,request&((1<<28)-1)))
            if aligned and not int(d.rst.value) and int(getattr(d,channel+'_late').value):
                owner=0 if channel=='data' else int(getattr(d,channel+'_late_id').value)
                delivered.append((channel,owner,int(getattr(d,channel+'_late_line').value)))
        grant=bool(int(d.sdram_req_valid.value) and int(d.sdram_req_ready.value))
        row['physical_take']=grant
        assert not grant or row['initialized'], ('premature physical take',row)
        # Completion and next grant may share an edge; retire the old
        # backend response before reserving the new operation.
        if int(d.sdram_resp_valid.value):pending_response=None
        if grant:
            assert not int(d.sdram_req_write.value)
            address=int(d.sdram_req_address.value)
            assert pending_response is None, 'overlapping physical operations'
            assert address in expected, ('wrong retained address',address,expected)
            physical.append(address)
            pending_response=(tick+4,expected[address])
        trace.append(row)
        d.clk_mem.value=1
        if aligned:d.clk.value=1
        await Timer(5,unit='ns')
        tick+=1

    async def slow(**values):
        for name,value in values.items():getattr(d,name).value=value
        for _ in range(4):await edge()

    try:
        await slow();await slow();d.rst.value=0
        await slow();await slow()
        # Preinit auxiliary has no ready handshake: preserve its serial pulse.
        await slow(data_line_req=(1<<28)|0x8000100)
        await slow(data_line_req=0)
        assert takes==[('data',0,0x8000100)]
        assert not physical and not delivered
        assert not int(d.drained.value), 'queued auxiliary omitted from drain'
        # Cold abort off the common edge, independently clearing occupancy.
        d.rst.value=1
        await Timer(1,unit='ns')
        for _ in range(8):await edge()
        d.rst.value=0
        for _ in range(8):await edge()
        takes.clear()
        assert not delivered and not physical, 'stale aborted completion'
        requests=[('fetch',3,0x8000200),('fill',5,0x8000300),('data',0,0x8000400)]
        for channel,owner,line in requests:
            if channel!='data':assert int(getattr(d,channel+'_req_ready').value)
            values={channel+'_line_req':(1<<28)|line}
            if channel!='data':values[channel+'_req_id']=owner
            await slow(**values);await slow(**{channel+'_line_req':0})
            expected[(line<<4)-0x80000000]=(line<<64)|0xFEDCBA9876543210
        for _ in range(24):await edge()
        assert takes==requests, ('preinit owner/payload/count',takes,requests)
        assert not physical and not delivered, 'preinit work escaped backend'
        assert not int(d.drained.value)
        d.sdram_initialized.value=1;d.sdram_req_ready.value=1
        for _ in range(100):await edge()
        want=[(channel,owner,expected[(line<<4)-0x80000000]) for channel,owner,line in requests]
        assert sorted(delivered)==sorted(want), ('lost/duplicate/stale response',delivered,want)
        assert sorted(physical)==sorted(expected), ('lost/duplicate physical take',physical,expected)
        assert int(d.drained.value), 'post-delivery crossing occupancy remains'
    finally:
        Path('preinit-queues.json').write_text(json.dumps(dict(trace=trace,takes=takes,physical=physical,delivered=delivered),indent=2)+'\n')


@cocotb.test()
async def preinit_queues_and_abort(d):
    await _preinit_queues_and_abort(d)


@cocotb.test()
async def preinit_lost_aux_negative(d):
    """The public-port checker must reject a gated-away serial auxiliary pulse."""
    try:
        await _preinit_queues_and_abort(d)
    except LogicalTakeMismatch as error:
        assert error.channel=='data' and error.expected and not error.actual, error
        assert error.row==dict(tick=19,aligned=True,initialized=0), error
        d._log.info('qualified negative: lost preinit auxiliary rejected by shared-edge scoreboard')
        return
    raise AssertionError('lost-aux mutant escaped independent checker')


@cocotb.test()
async def premature_physical_take(d):
    """Intentional illegal backend ready before init trips canonical ERROR."""
    for name in ('clk','clk_mem','mem_last','fetch_line_req','data_line_req','fill_line_req',
                 'fetch_req_id','fill_req_id','fill_req_demand','fill_promote_valid',
                 'fill_promote_line','wr_req_Q103H','wr_line_req','quiesce',
                 'sdram_req_ready','sdram_resp_valid','sdram_resp_data','sdram_refresh_count'):
        getattr(d,name).value=0
    d.sdram_initialized.value=0;d.sdram_idle.value=1;d.rst.value=1
    for tick in range(32):
        if tick==8:d.rst.value=0
        if tick==16:
            d.data_line_req.value=(1<<28)|0x8000100
            d.sdram_req_ready.value=1
        if tick==20:d.data_line_req.value=0
        d.clk.value=0;d.clk_mem.value=0;d.mem_last.value=int(tick%4==3)
        await Timer(5,unit='ns')
        d.clk_mem.value=1
        if tick%4==3:d.clk.value=1
        await Timer(5,unit='ns')
    raise AssertionError('illegal physical take did not trip initialized assertion')


@cocotb.test()
async def independent_forward_channels(d):
    """Three return channels forward while a WRITE remains refresh-held."""
    from collections import Counter
    for name in ('clk','clk_mem','mem_last','fetch_line_req','data_line_req','fill_line_req',
                 'fetch_req_id','fill_req_id','fill_req_demand','fill_promote_valid',
                 'fill_promote_line','wr_req_Q103H','wr_line_req','quiesce',
                 'sdram_req_ready','sdram_resp_valid','sdram_resp_data','sdram_refresh_count'):
        getattr(d,name).value=0
    d.rst.value=1;d.sdram_initialized.value=1;d.sdram_idle.value=1
    tick=0
    deliveries=[];logical=[];writes=[];trace=[]
    held=None

    async def edge():
        nonlocal tick,held
        aligned=tick%4==3
        d.clk.value=0;d.clk_mem.value=0;d.mem_last.value=int(aligned)
        await Timer(5,unit='ns')
        row=dict(tick=tick,aligned=aligned)
        for channel in ('fetch','fill','data'):
            request=int(getattr(d,channel+'_line_req').value)
            expected=bool(request>>28) and (channel=='data' or bool(int(getattr(d,channel+'_req_ready').value)))
            actual=bool(int(getattr(d,'mc_'+channel+'_accept').value))
            if not int(d.rst.value):assert actual==(aligned and expected), ('channel shared take',channel,row)
            if actual:logical.append((channel,request&((1<<28)-1)))
            if aligned and not int(d.rst.value) and int(getattr(d,channel+'_late').value):
                owner=0 if channel=='data' else int(getattr(d,channel+'_late_id').value)
                deliveries.append((channel,owner,int(getattr(d,channel+'_late_line').value),tick))
            row[channel+'_late']=int(getattr(d,channel+'_late').value)
        if int(d.sdram_req_valid.value):
            payload=(int(d.sdram_req_write.value),int(d.sdram_req_address.value),
                     int(d.sdram_req_mask.value),int(d.sdram_req_data.value))
            assert payload[0], ('forwarded read escaped to device',payload)
            if not int(d.sdram_req_ready.value):
                if held is not None:assert payload==held, ('stalled WRITE withdrawn/changed',payload,held)
                held=payload
            else:
                writes.append(payload);held=None
        trace.append(row)
        d.clk_mem.value=1
        if aligned:d.clk.value=1
        await Timer(5,unit='ns');tick+=1

    async def slow(**values):
        for name,value in values.items():getattr(d,name).value=value
        for _ in range(4):await edge()

    try:
        await slow();await slow();d.rst.value=0
        await slow();await slow()
        a,b=0x8001200,0x8001300
        la,lb=0x112233445566778899AABBCCDDEEFF00,0xFFEEDDCCBBAA99887766554433221100
        await slow(wr_line_req=(1<<156)|(a<<128)|la)
        await slow(wr_line_req=(1<<156)|(b<<128)|lb)
        await slow(wr_line_req=0,quiesce=1)
        assert held is not None, 'no held WRITE witness'
        # Independent channel slots can all be owed at the same common edge.
        await slow(fetch_line_req=(1<<28)|a,fetch_req_id=3,
                   fill_line_req=(1<<28)|b,fill_req_id=5,fill_req_demand=1,
                   data_line_req=(1<<28)|a)
        await slow(fetch_line_req=0,fill_line_req=0,data_line_req=0)
        assert Counter(logical)==Counter([('fetch',a),('fill',b),('data',a)])
        d.quiesce.value=0
        for _ in range(40):await edge()
        expected=[('fetch',3,la),('fill',5,lb),('data',0,la)]
        assert Counter((c,i,line) for c,i,line,_ in deliveries)==Counter(expected), deliveries
        assert not writes and int(d.writes_pending.value), 'forward consumed blocked write'
        d.sdram_req_ready.value=1
        for _ in range(24):await edge()
        assert writes==[(1,(a<<4)-0x80000000,0xFFFF,la),
                        (1,(b<<4)-0x80000000,0xFFFF,lb)], writes
        assert int(d.drained.value), 'return or write occupancy remains'
    finally:
        Path('independent-forward-channels.json').write_text(json.dumps(
            dict(logical=logical,deliveries=deliveries,writes=writes,trace=trace),indent=2)+'\n')


async def _device_forward_phase(d, response_phase):
    """A device fetch and independent fill forwarding overlap one held return."""
    for name in ('clk','clk_mem','mem_last','fetch_line_req','data_line_req','fill_line_req',
                 'fetch_req_id','fill_req_id','fill_req_demand','fill_promote_valid',
                 'fill_promote_line','wr_req_Q103H','wr_line_req','quiesce',
                 'sdram_req_ready','sdram_resp_valid','sdram_resp_data','sdram_refresh_count'):
        getattr(d,name).value=0
    d.rst.value=1;d.sdram_initialized.value=1;d.sdram_idle.value=1
    tick=0;trace=[];delivered=[];reads=[];writes=[]
    held=None;scheduled=None
    a,b=0x8002100,0x8002200
    la,lb=0xAABBCCDD1122334455667788FFEEDDCC,0x0123456789ABCDEF0FEDCBA9876543210
    first_delivered_tick=None
    write_while_return_held=False

    async def edge():
        nonlocal tick,held,scheduled,first_delivered_tick,write_while_return_held
        aligned=tick%4==3
        d.clk.value=0;d.clk_mem.value=0;d.mem_last.value=int(aligned)
        auto_response=scheduled is not None and tick==scheduled
        if auto_response:
            d.sdram_resp_valid.value=1;d.sdram_resp_data.value=lb
        await Timer(5,unit='ns')
        row=dict(tick=tick,phase=tick%4)
        if aligned and not int(d.rst.value):
            for channel in ('fetch','fill'):
                if int(getattr(d,channel+'_late').value):
                    owner=int(getattr(d,channel+'_late_id').value)
                    line=int(getattr(d,channel+'_late_line').value)
                    delivered.append((channel,owner,line,tick))
                    if channel=='fetch' and owner==0:first_delivered_tick=tick
        grant=bool(int(d.sdram_req_valid.value) and int(d.sdram_req_ready.value))
        valid=bool(int(d.sdram_req_valid.value))
        payload=(int(d.sdram_req_write.value),int(d.sdram_req_address.value),
                 int(d.sdram_req_mask.value),int(d.sdram_req_data.value))
        if held is not None:
            assert valid and payload==held, ('presented request withdrawn',held,payload,row)
        if valid and not grant:held=payload
        if grant:
            held=None
            if payload[0]:
                writes.append((payload,tick))
                write_while_return_held |= first_delivered_tick is None and bool(int(d.fetch_late.value))
            else:
                reads.append((payload[1],tick))
                if payload[1]==(a<<4)-0x80000000:
                    assert len(reads)==1, ('duplicate A physical take',reads)
                elif payload[1]==(b<<4)-0x80000000:
                    assert first_delivered_tick is not None and tick>first_delivered_tick, ('return slot reused before/at CPU delivery',reads,delivered)
                    assert scheduled is None
                    scheduled=tick+4
                else:raise AssertionError(('wrong physical payload',payload))
        row.update(grant=grant,write=payload[0],address=payload[1],
                   fetch_late=int(d.fetch_late.value),fill_late=int(d.fill_late.value))
        trace.append(row)
        d.clk_mem.value=1
        if aligned:d.clk.value=1
        await Timer(5,unit='ns')
        if grant and not payload[0] and payload[1]==(a<<4)-0x80000000:
            d.sdram_req_ready.value=0;d.sdram_idle.value=0
        if auto_response:
            d.sdram_resp_valid.value=0;scheduled=None
        tick+=1

    async def slow(**values):
        for name,value in values.items():getattr(d,name).value=value
        for _ in range(4):await edge()

    try:
        await slow();await slow();d.rst.value=0
        await slow();await slow()
        await slow(fetch_line_req=(1<<28)|a,fetch_req_id=0,sdram_req_ready=1)
        await slow(fetch_line_req=0)
        assert len(reads)==1, ('device A did not start',reads)
        await slow(wr_line_req=(1<<156)|(b<<128)|lb)
        await slow(wr_line_req=0)
        assert int(d.fetch_req_ready.value) and int(d.fill_req_ready.value)
        await slow(fetch_line_req=(1<<28)|b,fetch_req_id=1,
                   fill_line_req=(1<<28)|b,fill_req_id=5,fill_req_demand=1)
        await slow(fetch_line_req=0,fill_line_req=0)
        while tick%4!=response_phase:await edge()
        d.sdram_resp_valid.value=1;d.sdram_resp_data.value=la
        await edge()
        d.sdram_resp_valid.value=0;d.sdram_idle.value=1
        # Make WRITE progress while the first fetch return is held but not
        # CPU-consumed. The popped WB entry then forces the later fetch to
        # device, checking live forwarding-tag revalidation as well.
        opened=False
        for _ in range(100):
            if not opened and int(d.fetch_late.value) and first_delivered_tick is None:
                d.sdram_req_ready.value=1;opened=True
            await edge()
        assert opened and write_while_return_held, ('write blocked by busy read return',trace)
        expected=[('fetch',0,la),('fetch',1,lb),('fill',5,lb)]
        assert [(c,i,line) for c,i,line,_ in delivered if c=='fetch']==expected[:2], delivered
        assert [(c,i,line) for c,i,line,_ in delivered if c=='fill']==expected[2:], delivered
        assert [addr for addr,_ in reads]==[(a<<4)-0x80000000,(b<<4)-0x80000000], reads
        assert [payload for payload,_ in writes]==[(1,(b<<4)-0x80000000,0xFFFF,lb)], writes
        assert int(d.drained.value), 'device/forward occupancy did not drain'
    finally:
        Path(f'device-forward-phase{response_phase}.json').write_text(json.dumps(
            dict(trace=trace,deliveries=delivered,reads=reads,writes=writes),indent=2)+'\n')


@cocotb.test()
async def device_forward_overlap(d):
    for phase in (2,3,0):  # immediately before, at, after common alignment
        await _device_forward_phase(d,phase)


@cocotb.test()
async def wrong_enable_checker_rejects(d):
    """Independent phase oracle observes an actual off-edge queue capture."""
    for name in ('clk','clk_mem','mem_last','fetch_line_req','data_line_req','fill_line_req',
                 'fetch_req_id','fill_req_id','fill_req_demand','fill_promote_valid',
                 'fill_promote_line','wr_req_Q103H','wr_line_req','quiesce',
                 'sdram_req_ready','sdram_resp_valid','sdram_resp_data','sdram_refresh_count'):
        getattr(d,name).value=0
    d.rst.value=1;d.sdram_initialized.value=1;d.sdram_idle.value=1
    for tick in range(8):
        if tick==4:d.rst.value=0
        d.clk.value=0;d.clk_mem.value=0;d.mem_last.value=int(tick%4==3)
        await Timer(5,unit='ns')
        d.clk_mem.value=1
        if tick%4==3:d.clk.value=1
        await Timer(5,unit='ns')
    assert int(d.fetch_req_ready.value), 'mutant must have a real published slot'
    assert int(d.fetch_queue_count.value)==0
    # Model a slow producer updating after the common edge. The next fast
    # edge is phase0, so BOTH CPU take and any queue capture must be absent.
    d.fetch_line_req.value=(1<<28)|0x8001200;d.fetch_req_id.value=3
    d.clk.value=0;d.clk_mem.value=0;d.mem_last.value=0
    await Timer(5,unit='ns')
    offered=int(d.mc_fetch_accept.value)
    expected_cpu_take=False
    old_count=int(d.fetch_queue_count.value)
    d.clk_mem.value=1
    await Timer(5,unit='ns')
    new_count=int(d.fetch_queue_count.value)
    rejected=(bool(offered)!=expected_cpu_take or new_count!=old_count)
    assert offered==1 and new_count==old_count+1, ('actual wrong-phase mutation not exercised',offered,old_count,new_count)
    assert rejected, 'independent phase/occupancy checker admitted illegal enqueue'
    Path('wrong-enable-rejected.json').write_text(json.dumps(dict(phase=0,
        cpu_take=expected_cpu_take,mc_offer=offered,count_before=old_count,
        count_after=new_count,rejected=rejected),indent=2)+'\n')
