"""Actual boot write_done/drain versus independently accepted backend work."""
import json
from pathlib import Path
import cocotb
from cocotb.triggers import Timer


async def exercise_owner(d, negative=False):
    for n in ['rst','quiesce','warm_reset','verified_release','dma_valid','dma_write','dma_address',
              'dma_data','dma_mask','backend_ready','backend_response','backend_line']:
        getattr(d,n).value=0
    d.rst.value=1;d.backend_idle.value=1
    packets=[(1,0x12000,0x0123456789abcdef0123456789abcdef,0xffff),
             (1,0x13000,0x8877665544332211ffeeddccbbaa0099,0xffff),
             (0,0x12000,0,0xffff)]
    line=packets[0][2]
    index=0;physical=[];responses=[];done=[];trace=[]
    busy_until=0;pending_read=None;write_active=False
    old_offer=False;accepted=0;quiesced=False;release_tick=None;warm_tick=None;warm_clear=None
    warm_seen=False;abort_done=False;cold_clear=None;fresh_epoch=False
    negative_rejected=False
    def backend(next_tick):
        d.backend_ready.value=int(next_tick>=20 and next_tick>=busy_until and pending_read is None)
        d.backend_idle.value=int(next_tick>=busy_until and pending_read is None)
        d.backend_response.value=int(pending_read is not None and pending_read==next_tick)
        d.backend_line.value=line
    backend(1)
    try:
        for tick in range(1,501):
            await Timer(9999 if tick==1 else 9998,unit='ps')
            cpu=tick%4==0;mc=tick%2==0
            row={'tick':tick,'edge_ps':tick*10000,'sample_ps':tick*10000-1,'cpu_edge':cpu,'mc_edge':mc}
            for n in ['rst','quiesce','dma_ready','dma_response','dma_line','physical_valid','physical_write',
                      'physical_address','physical_data','physical_mask','owner_write_done','owner_pending',
                      'owner_read_pending','owner_drained','mailbox_idle','boundary_drained','drained',
                      'owner_cpu_run','cpu_run_view']:
                row[n]=int(getattr(d,n).value)
            trace.append(row)
            if not row['rst']:
                if mc and write_active and tick<busy_until:
                    assert row['owner_pending'] and not row['owner_read_pending'],('lost-DMA-write-owner',row)
                    if negative and row['owner_write_done']:
                        negative_rejected=True
                        break
                    assert not row['owner_write_done'] and not row['owner_drained'] and not row['drained'],('early-DMA-completion',row,busy_until)
                if mc and row['owner_write_done']:
                    assert write_active and tick>=busy_until,('write_done-without-physical-completion',row,busy_until)
                    done.append(tick);write_active=False
                if mc and pending_read is not None:
                    assert not row['boundary_drained'] and not row['drained'],('read-held-occupancy-missing',row)
                # The controller takes the registered handoff snapshot at its first
                # ready edge after the MC handoff (any controller edge); a request
                # already handed off still issues under quiesce.
                take=bool(row['physical_valid'] and int(d.backend_ready.value))
                if take:
                    packet=(row['physical_write'],row['physical_address'],row['physical_data'],row['physical_mask'])
                    expected=packets[len(physical)] if not fresh_epoch else packets[0]
                    assert packet==expected,('DMA-payload-order',packet,expected)
                    physical.append(packet)
                    if packet[0]:
                        busy_until=tick+5;write_active=True
                    else:
                        pending_read=tick+3
                if pending_read==tick:
                    pending_read=None
                if cpu and row['dma_response']:
                    assert row['dma_line']==line and not responses,('duplicate-or-stale-DMA-response',row,responses)
                    responses.append(tick)
                if cpu and old_offer and row['dma_ready']:
                    accepted+=1;index+=1;old_offer=False
            await Timer(2,unit='ps')
            if (not abort_done and fresh_epoch and write_active and tick%4==1 and tick<busy_until):
                # Cold abort mid-WRITE on a controller-only edge: mailbox/hold
                # async abort and owner synchronous reset stay distinct.
                d.rst.value=1;d.dma_valid.value=0;old_offer=False
                abort_done=True;write_active=False;busy_until=0;pending_read=None
                cold_clear=tick+7
            if cpu:
                if tick==8 or tick==cold_clear:
                    d.rst.value=0
                if len(physical)==1 and write_active and not quiesced:
                    d.quiesce.value=1;quiesced=True
                elif quiesced and not write_active:
                    d.quiesce.value=0
                if not old_offer and index<len(packets) and tick>=16 and not int(d.quiesce.value) and not fresh_epoch:
                    packet=packets[index]
                    d.dma_valid.value=1;d.dma_write.value=packet[0];d.dma_address.value=packet[1]
                    d.dma_data.value=packet[2];d.dma_mask.value=packet[3];old_offer=True
                elif not old_offer:
                    d.dma_valid.value=0
                if len(physical)==3 and responses and row['drained'] and release_tick is None:
                    assert len(done)==2
                    d.verified_release.value=1;release_tick=tick
                if release_tick is not None and row['cpu_run_view'] and warm_tick is None:
                    d.verified_release.value=0;d.warm_reset.value=1;warm_tick=tick;warm_clear=tick+8
                if tick==warm_clear:
                    d.warm_reset.value=0;warm_seen=True
                    assert not row['owner_cpu_run'] and not row['cpu_run_view'],('stale-boot-ownership-on-warm',row)
                    fresh_epoch=True;index=0
                    packet=packets[0];d.dma_valid.value=1;d.dma_write.value=1;d.dma_address.value=packet[1]
                    d.dma_data.value=packet[2];d.dma_mask.value=packet[3];old_offer=True
                if abort_done and tick>cold_clear+12 and not row['rst']:
                    assert not row['owner_cpu_run'] and not row['cpu_run_view'] and not row['dma_response']
                    assert row['drained'],('cold-abort-left-owned-work',row)
                    break
            backend(tick+1)
        if negative:
            assert negative_rejected,('stale-idle boot write_done mutant not rejected',trace[-5:])
        else:
            assert accepted==4 and len(physical)==4 and len(done)==2 and len(responses)==1 and warm_seen and abort_done, (
                accepted,physical,done,responses,warm_seen,abort_done)
    finally:
        Path('mc50-owner-completion.json').write_text(json.dumps({'trace':trace,'physical':physical,
            'write_completions':done,'CPU_read_deliveries':responses,'accepted':accepted,
            'warm_rearm':warm_seen,'cold_abort':abort_done,'negative_rejected':negative_rejected},indent=2)+'\n')


@cocotb.test()
async def owner_completion(d):
    await exercise_owner(d)


@cocotb.test()
async def stale_idle_negative(d):
    await exercise_owner(d,negative=True)
