"""Small stagedSoC proof: pre-edge takes, actual owner/data, abort and phase."""
import json
from pathlib import Path
import cocotb
from cocotb.triggers import Timer

NAMES=('fixture_cold_reset','fixture_mc_clk','fixture_cpu_clk','rst_func','dma_req_ready',
       'dma_resp_valid','dma_resp_data','dma_drained','dma_fault','cpu_run','retire_valid',
       'warm_busy','warm_failed','warm_reset_active','warm_request_accept','observe_memory_last',
       'observe_cpu_fetch_valid','observe_fetch_ready','observe_fast_fetch_valid',
       'observe_physical_valid','observe_physical_ready','observe_physical_write',
       'observe_physical_address','observe_physical_data','observe_physical_mask',
       'observe_mem_quiesce','observe_boundary_drained','observe_owner_response',
       'observe_cpu_request','observe_engine_hold','observe_engine_pending')
PUB_NAMES=('pub_owner_reset', 'pub_warm_control', 'pub_rst_warm', 'pub_raw_pending', 'pub_raw_drained', 'pub_raw_cpu_run', 'pub_mailbox_idle', 'pub_mailbox_ready', 'pub_held_mailbox_idle', 'pub_held_mailbox_ready', 'pub_cold_ready', 'pub_epoch_control', 'pub_epoch_blocked', 'pub_verified_q', 'pub_verified_allowed', 'pub_owner_release', 'pub_raw_owner', 'pub_boot_view_d', 'pub_boot_view_q')
DIAG_NAMES=('diag_warm_commit', 'diag_reset_commit_q', 'diag_mc_drained', 'diag_view_drained', 'diag_fast_drained', 'diag_engine_idle', 'diag_engine_request', 'diag_read_active', 'diag_pending_response', 'diag_held_response', 'diag_sdram_request', 'diag_sdram_response', 'diag_mailbox_commit', 'diag_mailbox_pending', 'diag_mailbox_last', 'diag_mailbox_phase', 'diag_ctrl_commit', 'diag_ctrl_last', 'diag_phase_valid', 'diag_cpu_phase_valid', 'diag_ctrl_idle', 'diag_ctrl_response', 'diag_ctrl_safe', 'diag_ctrl_done', 'diag_ctrl_pending', 'diag_ctrl_ready', 'diag_reinit', 'diag_functional', 'diag_cold', 'diag_mc_reset', 'diag_epoch', 'diag_owner_reset', 'diag_commit_pending', 'diag_memory_safe', 'diag_controller_phase', 'warm_phase')
LINE=int.from_bytes(b''.join(x.to_bytes(4,'little')for x in(0x13,0x6f,0x13,0x13)),'little')


def old_view_check(row):
    if row['mc_edge'] and not(row['observe_engine_hold']>>164)&1 and(row['engine_hold_after']>>164)&1:
        assert not row['observe_owner_response'],('new-publication-used-at-same-edge',row)


def completion_check(row, owed):
    if row['cpu_edge'] and row['dma_resp_valid']:
        assert owed,('stale-or-duplicate-response',row)
        assert row['dma_resp_data']==LINE,('wrong-DMA-return-payload',row)



class RearmVisibilityError(AssertionError):
    pass


def rearm_visibility_check(row, first_ready_tick):
    # One CPU warm-control source FF followed by common-edge boot publication.
    # From FIRST CPU PRE observation of READY the latest CPU PRE visibility is
    # exactly its next CPU edge; no input/architectural period is inserted.
    if row['cpu_run'] or not row['rst_func'] or row['dma_fault'] or row['dma_resp_valid']:
        raise RearmVisibilityError(('unsafe-rearm-gap',row))
    coherent=(row['dma_drained'] and row['pub_mailbox_idle'] and
              row['pub_held_mailbox_ready'] and row['pub_cold_ready'] and
              not row['pub_owner_reset'] and not row['pub_warm_control'] and
              row['pub_raw_owner']==0 and not row['pub_raw_pending'] and
              row['pub_raw_drained'] and not row['pub_raw_cpu_run'] and
              row['pub_boot_view_q']==2 and not row['pub_epoch_control'] and
              not row['pub_owner_release'] and not row['pub_verified_q'])
    if not coherent and row['tick']>=first_ready_tick+4:
        raise RearmVisibilityError(('missing-owner-publication-at-next-CPU-PRE',first_ready_tick,row))
    return bool(coherent)

async def run(d, cold=False, phase_negative=False):
    for n in ('clk','dma_req_valid','dma_req_write','dma_req_address','dma_req_data','dma_req_mask',
              'verified_release','boot_record_valid','boot_record_generation','boot_record_entry',
              'boot_record_dtb','warm_request','stall_engine_ready','stall_producers_stopped'):
        getattr(d,n).value=0
    d.rst.value=1;d.boot_serial_rx.value=1
    await Timer(1,unit='ps')
    assert int(d.fixture_mc_hz.value)==50000000
    state='reset';trace=[];physical=[];logical=[];responses=[];publications=[]
    read_owed=False;abort=False;epoch=0;post_reset_tick=None;warm_seen=False;request_seen=False
    first_ready_tick=None;publication_negative=False;release_negative=False
    old_mutant=False;stale_mutant=False;phase_rejected=False;fetch_takes=0;stable=None;delay=9998
    def offer(write):
        d.dma_req_valid.value=1;d.dma_req_write.value=int(write);d.dma_req_address.value=0
        d.dma_req_data.value=LINE;d.dma_req_mask.value=0xffff
    diagnostic=Path('mc50-commit-passive-edges.jsonl').open('w')
    def capture(label,tick):
        if 211000 <= tick*10 <= 212100:
            diagnostic.write(json.dumps(dict(label=label, edge_ns=tick*10, values={n:int(getattr(d,n).value) for n in NAMES+DIAG_NAMES}))+ '\n')
            diagnostic.flush()
    try:
        for tick in range(1,40001):
            await Timer(delay,unit='ps')
            cpu=tick%4==2;mc=tick%2==0
            row={'tick':tick,'edge_ps':tick*10000,'sample_ps':tick*10000-1,'cpu_edge':cpu,'mc_edge':mc,'epoch':epoch,'state':state}
            row.update({n:int(getattr(d,n).value)for n in NAMES+PUB_NAMES})
            capture('PRE-edge-minus-1ps',tick)
            if cpu and not row['fixture_cold_reset']:
                assert bool(row['observe_fast_fetch_valid'])==bool(row['observe_cpu_fetch_valid']and row['observe_fetch_ready']),('TQ-take-vs-MC-enqueue',row)
                fetch_takes+=int(bool(row['observe_fast_fetch_valid']))
            if not row['fixture_cold_reset']:
                completion_check(row,read_owed)
                if cpu and row['dma_resp_valid']:
                    responses.append((epoch,tick,row['dma_resp_data']));read_owed=False
                # The controller takes the MC50 handoff snapshot at its first ready
                # edge after the handoff (any controller edge); a request handed off
                # before quiesce still issues.
                take=row['observe_physical_valid']and row['observe_physical_ready']
                if take:
                    packet=(row['observe_physical_write'],row['observe_physical_address'],row['observe_physical_data'],row['observe_physical_mask'])
                    if not row['cpu_run'] and packet[0]:assert packet==(1,0,LINE,0xffff),('wrong-held-DMA-write',row)
                    physical.append((epoch,tick,packet,row['cpu_run']))
                    if cold and not abort and packet[0]:state='abort-now'
                if cpu and int(d.dma_req_valid.value)and row['dma_req_ready']:
                    logical.append((epoch,tick,int(d.dma_req_write.value)))
                    if int(d.dma_req_write.value):state='write-drain'
                    else:state='read-wait';read_owed=True
                if stable is not None and not cpu and not int(d.rst.value):
                    assert row['observe_cpu_request']==stable,('CPU-bundle-changed-off-slow-edge',row)
            await Timer(2,unit='ps')
            capture('settled-edge-plus-1ps-before-stimulus',tick)
            row['engine_hold_after']=int(d.observe_engine_hold.value)
            row['mc_clock_after']=int(d.fixture_mc_clk.value)
            row['cpu_clock_after']=int(d.fixture_cpu_clk.value)
            # Independently observe the actual HDL schedule, not phase counter
            # assertion success. WrongMC clock must reject actual mismatched edge.
            aligned=(not cpu)or(row['fixture_mc_clk']==0 and row['mc_clock_after']==1)
            if phase_negative and cpu and not aligned:
                phase_rejected=True;trace.append(row);break
            if not phase_negative and cpu:assert aligned,('actual-clock-common-edge-mismatch',row)
            old_view_check(row)
            if mc and not(row['observe_engine_hold']>>164)&1 and(row['engine_hold_after']>>164)&1:
                publications.append((epoch,tick))
                mutant=dict(row,observe_owner_response=1)
                try:old_view_check(mutant)
                except AssertionError:old_mutant=True
                else:raise AssertionError('old-value checker accepted new-publication mutant')
            trace.append(row)
            if state=='abort-now':
                # Off-edge cold abort, preserving the model's sparse contents;
                # sourcecold async paths vs synchronousMC/owner reset differ.
                d.rst.value=1;d.dma_req_valid.value=0;abort=True;epoch+=1;read_owed=False
                post_reset_tick=tick+12;state='cold-hold';stable=None
            if cpu:
                if tick==6 or(state=='cold-hold'and tick>=post_reset_tick):
                    d.rst.value=0;state='wait-release';stable=None
                elif state=='wait-release'and not int(d.fixture_cold_reset.value):
                    offer(True);state='write-offer'
                elif state in ('write-drain','read-wait'):d.dma_req_valid.value=0
                if state=='write-drain'and row['dma_drained']and any(p[0]==epoch and p[2][0]for p in physical):
                    offer(False);state='read-offer'
                if state=='read-wait'and not read_owed and any(r[0]==epoch for r in responses)and row['dma_drained']:
                    if cold:
                        mutant=dict(row,dma_resp_valid=1)
                        try:completion_check(mutant,False)
                        except AssertionError:stale_mutant=True
                        else:raise AssertionError('reset-epoch checker accepted stale response')
                        break
                    d.verified_release.value=1;state='release'
                elif state=='release'and row['cpu_run']:
                    d.verified_release.value=0;state='cpu'
                elif state=='cpu'and fetch_takes and int(d.unused_platform_ready.value):
                    d.warm_request.value=1;state='warm-offer'
                elif state=='warm-offer'and row['warm_request_accept']:
                    d.warm_request.value=0;request_seen=True;state='warm-wait'
                if state=='warm-wait':
                    warm_seen|=bool(row['warm_reset_active'])
                    assert not row['warm_failed'],('warm-supervisor-failed',row)
                    if warm_seen:
                        assert not row['cpu_run'] and row['rst_func'] and not row['dma_fault'],('unsafe-warm-owner-release',row)
                        assert not row['dma_resp_valid'] and not row['observe_physical_valid'],('unexpected-warm-gap-event',row)
                    if warm_seen and not row['warm_busy']:
                        if first_ready_tick is None:first_ready_tick=tick
                        if rearm_visibility_check(row,first_ready_tick):
                            # Missing/delayed publication must fail at precisely
                            # the derived deadline, even with healthy backend.
                            mutant=dict(row,tick=first_ready_tick+4,dma_drained=0,pub_boot_view_q=0)
                            try:rearm_visibility_check(mutant,first_ready_tick)
                            except RearmVisibilityError:publication_negative=True
                            else:raise AssertionError('missing publication accepted at exact bound')
                            try:rearm_visibility_check(dict(row,cpu_run=1),first_ready_tick)
                            except RearmVisibilityError:release_negative=True
                            else:raise AssertionError('early CPU release accepted')
                            break
                # Stimulus launches at CPUrise+1ps; observe its combinational
                # cone only after a defined settle phase, with no added period.
                await Timer(1,unit='ps')
                stable=int(d.observe_cpu_request.value) if not int(d.rst.value) else None
                delay=9997
            else:delay=9998
        if phase_negative:assert phase_rejected,'wrong-phase negative did not reject actual edge'
        elif cold:assert abort and stale_mutant and responses and old_mutant,(abort,stale_mutant,responses,old_mutant)
        else:assert publication_negative and release_negative and request_seen and warm_seen and fetch_takes and len(responses)==1 and old_mutant,(request_seen,warm_seen,fetch_takes,responses,old_mutant,state)
    finally:
        diagnostic.close()
        Path('mc50-staged-composed-trace.json').write_text(json.dumps({'state':state,'trace':trace,'physical':physical,'logical':logical,'CPU_returns':responses,'publications':publications,'fetch_takes':fetch_takes,'warm_seen':warm_seen,'cold_abort':abort,'oldvalue_negative':old_mutant,'stale_epoch_negative':stale_mutant,'phase_negative':phase_rejected,'first_ready_tick':first_ready_tick,'publication_bound_cpu_periods':1,'missing_publication_negative':publication_negative,'early_release_negative':release_negative},indent=2)+'\n')


@cocotb.test()
async def handoff_warm_oldvalue(d):await run(d)


@cocotb.test()
async def cold_abort_stale_negative(d):await run(d,cold=True)


@cocotb.test()
async def wrong_common_edge_negative(d):await run(d,phase_negative=True)
