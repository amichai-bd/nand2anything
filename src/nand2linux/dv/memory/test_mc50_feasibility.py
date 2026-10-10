"""Independent pre-edge CPU25/MC50/controller100 abstract-boundary oracle.

HDL alone drives all three clocks. Stimulus is a labelled virtual CPU-register
launch at CPU rising+1ps, held through the next CPU sample. This test does not
model vendor PLL latency, physical SDRAM pins or qualify board reset recovery.
"""
import json
from pathlib import Path
import cocotb
from cocotb.triggers import Timer


class BoundaryMismatch(AssertionError):
    pass


async def exercise(d, *, wrong_phase=False, lost_pulse=False):
    source_fields = ('fetch_line_req', 'data_line_req', 'fill_line_req',
                     'fetch_req_id', 'fill_req_id', 'fill_req_demand',
                     'fill_promote_valid', 'fill_promote_line',
                     'wr_req_Q103H', 'wr_line_req')
    for n in source_fields + ('quiesce', 'commit_pending', 'reset_commit',
                             'backend_ready', 'backend_response', 'backend_line',
                             'backend_initialized', 'backend_engine_ready',
                             'backend_refresh_count', 'backend_safe', 'backend_done'):
        getattr(d, n).value = 0
    d.backend_idle.value = 1
    d.rst.value = 1
    lines = {0x12000: 0x0123456789abcdef1122334455667788,
             0x13000: 0x8877665544332211ffeeddccbbaa0099,
             0x14000: 0xabcdefabcdefabcdefabcdefabcdefab,
             0x15000: 0}
    write_line = 0x102030405060708090a0b0c0d0e0f001
    expected_write = (write_line & ~(0xffff << 32)) | (0xc3d4 << 32)
    final_write = (expected_write & ~(0xffff << 80)) | (0x1020 << 80)
    write_packets = []
    expected = {'fetch': [(0, lines[0x12000])],
                'fill': [(3, lines[0x13000])], 'data': [(0, lines[0x14000])]}
    delivered = {c: [] for c in expected}
    accepted = {'fetch': 0, 'fill': 0, 'data': 0, 'line': 0, 'word': 0}
    source = {n: 0 for n in source_fields}
    trace, physical, responses = [], [], []
    pending = None
    handoff = None
    handoffs = []
    busy_until = 0
    last_mc_response = None
    expected_mc_returns = []
    measured_edges = {'clk': [], 'clk_mem': [], 'clk_ctrl': []}
    checked_negative = False
    def prepare_backend(next_tick):
        # Abstract controller outputs launch at the preceding controller edge
        # +1ps and hold until this sampling edge; no pre-edge short pulse.
        d.backend_response.value = int(pending is not None and next_tick == pending['due'])
        if pending is not None:
            d.backend_line.value = pending['line']
        d.backend_idle.value = int(pending is None and next_tick >= busy_until)
        ready_start=61 if wrong_phase else 60
        d.backend_ready.value = int(next_tick >= ready_start and pending is None and next_tick >= busy_until)
        if next_tick == 66:
            d.backend_ready.value = 0  # Hold WRITE until the CPU-aligned68 edge.
        d.backend_initialized.value = int(next_tick >= 35)
        d.backend_engine_ready.value = int(next_tick >= 35)
    prepare_backend(1)
    try:
        for tick in range(1, 201):
            # sample one picosecond BEFORE the independently expected10ns edge
            await Timer(9998 if tick > 1 else 9999, unit='ps')
            mc_edge, cpu_edge = tick % 2 == 0, tick % 4 == 0
            reset = int(d.rst.value)
            row = {'tick': tick, 'mc_edge': mc_edge, 'cpu_edge': cpu_edge, 'rst': reset}
            for n in ('mem_last', 'cpu_phase_valid', 'ctrl_mc_last', 'ctrl_phase_valid',
                      'mc_fetch_accept', 'mc_fill_accept', 'mc_data_accept', 'mc_line_post',
                      'mc_word_post', 'fetch_req_ready', 'fill_req_ready', 'wr_ready',
                      'sdram_req_valid', 'sdram_req_ready', 'sdram_req_write', 'sdram_req_address',
                      'sdram_req_data', 'sdram_req_mask', 'physical_valid', 'physical_write',
                      'sdram_idle', 'writes_pending',
                      'mc_write_done', 'mc_inflight_write', 'mc_backend_drained',
                      'physical_address', 'physical_data', 'physical_mask', 'sdram_resp_valid',
                      'sdram_resp_data', 'fetch_late', 'fetch_late_id', 'fetch_late_line',
                      'fill_late', 'fill_late_id', 'fill_late_line', 'data_late', 'data_late_line',
                      'fetch_queue_count', 'fill_queue_count', 'drained', 'boundary_drained'):
                row[n] = int(getattr(d, n).value)
            trace.append(row)
            if not reset:
                if mc_edge and tick < busy_until:
                    assert not row['sdram_idle'], ('stale-idle-after-physical-WRITE',row,busy_until)
                    assert not row['mc_write_done'], ('early-MC-write-done',row,busy_until)
                    assert not row['mc_backend_drained'], ('early-MC-boundary-drain',row,busy_until)
                    assert row['mc_inflight_write'], ('lost-inflight-WRITE-before-backend-completion',row,busy_until)
                if row['ctrl_phase_valid'] and bool(row['ctrl_mc_last']) != mc_edge:
                    raise BoundaryMismatch(('controller-phase', row))
                if mc_edge and row['cpu_phase_valid'] and bool(row['mem_last']) != cpu_edge:
                    raise BoundaryMismatch(('CPU-phase', row))
                if mc_edge and row['cpu_phase_valid']:
                    wants = {'fetch': cpu_edge and bool(source['fetch_line_req'] >> 28) and row['fetch_req_ready'],
                             'fill': cpu_edge and bool(source['fill_line_req'] >> 28) and row['fill_req_ready'],
                             'data': cpu_edge and bool(source['data_line_req'] >> 28),
                             'line': cpu_edge and bool(source['wr_line_req'] >> 156),
                             'word': cpu_edge and bool(source['wr_req_Q103H'] >> 68 & 1)}
                    for c, want in wants.items():
                        port = 'mc_' + c + ('_post' if c in ('line', 'word') else '_accept')
                        if bool(row[port]) != bool(want):
                            raise BoundaryMismatch(('CPU-take-MC-enqueue', c, want, row))
                        accepted[c] += bool(row[port])
                # The MC hands one request to the MC50 request register at an MC
                # edge; the controller takes that snapshot at the first ready
                # controller edge AFTER the handoff, exactly once.
                ready_now = bool(int(d.backend_ready.value))
                phys_take = bool(row['physical_valid'] and ready_now)
                mc_take = bool(mc_edge and row['sdram_req_valid'] and row['sdram_req_ready'])
                take_error = None
                if phys_take:
                    packet = (row['physical_write'], row['physical_address'], row['physical_data'], row['physical_mask'])
                    if handoff is None or tick <= handoff['tick']:
                        take_error = ('physical-take-without-earlier-handoff', handoff, row)
                    elif packet != handoff['packet']:
                        take_error = ('physical-payload', packet, handoff, row)
                elif handoff is not None and tick > handoff['tick'] and ready_now and row['ctrl_phase_valid']:
                    take_error = ('late-physical-take', handoff, row)
                if take_error is not None:
                    if wrong_phase:
                        checked_negative = True
                        break
                    raise BoundaryMismatch(take_error)
                if phys_take:
                    handoffs.append({'handoff': handoff['tick'], 'take': tick})
                    handoff = None
                if mc_take:
                    if handoff is not None:
                        raise BoundaryMismatch(('handoff-while-pending', handoff, row))
                    handoff = {'tick': tick, 'packet': (row['sdram_req_write'], row['sdram_req_address'],
                                                        row['sdram_req_data'], row['sdram_req_mask'])}
                if phys_take:
                    physical.append({'tick': tick, 'packet': packet})
                    address = packet[1]
                    if packet[0]:
                        assert address == 0x15000
                        write_packets.append(packet)
                        if len(write_packets)==1:
                            assert handoffs[-1]=={'handoff':68,'take':69} and packet[3]==0xffff, handoffs
                            assert packet[2] == expected_write, ('preaccept-WB-growth', hex(packet[2]), hex(expected_write))
                        else:
                            assert len(write_packets)==2 and packet[3]==0x0c00, ('concurrent-post-WB-pop',write_packets)
                            assert packet[2] >> 80 & 0xffff == 0x1020, ('retained-selected-bytes',packet)
                        for b in range(16):
                            if packet[3] >> b & 1:
                                lines[address] = (lines[address] & ~(255 << (8*b))) | (packet[2] & (255 << (8*b)))
                        busy_until = tick + 5
                    else:
                        assert pending is None, 'two physical reads outstanding'
                        # Alternate responses on/off alignment, so a10ns pulse
                        # is independently checked across both MC sample phases.
                        due = tick + (3 if len(responses) % 2 == 0 else 4)
                        pending = {'due': due, 'line': lines[address], 'accept_tick': tick}
                if pending is not None and tick == pending['due']:
                    responses.append(dict(pending))
                    expected_mc_returns.append({'tick':((tick+1)//2)*2+2,'line':pending['line']})
                    pending = None
                if mc_edge:
                    want = bool(expected_mc_returns and expected_mc_returns[0]['tick'] == tick)
                    if bool(row['sdram_resp_valid']) != want:
                        if lost_pulse and want and not row['sdram_resp_valid']:
                            checked_negative = True
                            break
                        raise BoundaryMismatch(('missing-or-duplicate-controller-return',want,row))
                    if want:
                        assert row['sdram_resp_data']==expected_mc_returns.pop(0)['line'], ('held-MC-payload',row)
                if mc_edge and row['sdram_resp_valid']:
                    if last_mc_response is not None and last_mc_response[0] == tick-2:
                        raise BoundaryMismatch(('duplicate-MC-response', row))
                    last_mc_response = (tick, row['sdram_resp_data'])
                if cpu_edge:
                    for c in expected:
                        if row[c+'_late']:
                            owner = row.get(c+'_late_id', 0)
                            delivered[c].append((owner, row[c+'_late_line']))
                            assert delivered[c] == expected[c][:len(delivered[c])], ('CPU-payload-owner-order', c, delivered)
            await Timer(2, unit='ps')
            for name, period in [('clk', 4), ('clk_mem', 2), ('clk_ctrl', 1)]:
                if tick % period == 0:
                    assert int(getattr(d,name).value) == 1, ('missing-clock-edge', name,tick)
                    measured_edges[name].append(tick*10000)
            # virtual CPU registered-producer launch AFTER the settled rise;
            # complete bundle remains unchanged until another CPU edge.
            if cpu_edge:
                source = {n: 0 for n in source_fields}
                if tick == 8:
                    d.rst.value = 0
                if tick == 16:
                    source.update(fetch_line_req=(1<<28)|0x8001200, fetch_req_id=0)
                if tick == 20:
                    source.update(fill_line_req=(1<<28)|0x8001300, fill_req_id=3, fill_req_demand=1)
                if tick == 24:
                    source.update(data_line_req=(1<<28)|0x8001400)
                if tick == 28:
                    source.update(wr_line_req=(1<<156)|(0x8001500<<128)|write_line)
                if tick == 40:
                    source.update(wr_req_Q103H=(1<<68)|((0x80015004>>2)<<36)|(3<<32)|0xa1b2c3d4)
                if tick == 64:
                    source.update(wr_req_Q103H=(1<<68)|((0x80015008>>2)<<36)|(12<<32)|0x10203040)
                for name, value in source.items():
                    getattr(d,name).value = value
            prepare_backend(tick+1)
        if wrong_phase:
            assert checked_negative, 'wrong-phase physical mutant was not rejected'
        elif lost_pulse:
            assert checked_negative, 'missing10ns return mutant was not rejected'
            assert len(responses) == 1 and not any(delivered.values()), (responses,delivered)
            assert not int(d.drained.value), 'dropped read incorrectly drained'
        else:
            assert delivered == expected, ('missing CPU response', delivered, expected)
            assert accepted == {'fetch':1,'fill':1,'data':1,'line':1,'word':2}, accepted
            assert len(physical) == 5 and len(responses) == 3, (physical,responses)
            assert lines[0x15000]==final_write, ('lost-selected-byte-update',hex(lines[0x15000]),hex(final_write))
            assert int(d.drained.value) and int(d.boundary_drained.value), trace[-10:]
            for name, period in [('clk',40000),('clk_mem',20000),('clk_ctrl',10000)]:
                assert all(b-a==period for a,b in zip(measured_edges[name],measured_edges[name][1:])), name
    finally:
        Path('mc50-boundary.json').write_text(json.dumps({'trace':trace,'physical':physical,
            'responses':responses,'delivered':delivered,'accepted':accepted,'handoffs':handoffs,
            'measured_edges_ps':measured_edges,'negative_rejected':checked_negative},indent=2)+'\n')


@cocotb.test()
async def mc50_boundary(d):
    await exercise(d)


@cocotb.test()
async def wrong_phase_negative(d):
    await exercise(d,wrong_phase=True)


@cocotb.test()
async def lost_pulse_negative(d):
    await exercise(d,lost_pulse=True)
