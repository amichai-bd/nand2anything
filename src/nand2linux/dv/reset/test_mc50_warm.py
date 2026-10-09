"""Real three-clock reset recurrence; exact old-value safe-offer scoreboard."""
import json
from pathlib import Path
import cocotb
from cocotb.triggers import Timer


async def recurrence(d, negative=False):
    d.rst.value=1
    d.host_req.value=0
    d.hold_safe.value=1
    trace=[]
    cases=[]
    case=None
    release_ages=[752,756,760,764]
    held_safe=0
    commits=0
    rejected=False
    host_clear_tick=None
    previous_busy=0
    earliest_request=0
    aborted=[]
    cold_release_tick=None
    stale_offer_seen=False
    negative_reason=None
    try:
        for tick in range(1,60001):
            await Timer(9999 if tick==1 else 9998,unit='ps')
            cpu=tick%4==0
            row={'tick':tick,'ps':tick*10000,'cpu_edge':cpu}
            for n in ['rst','controller_age','controller_phase','safe_source','safe_to_mailbox',
                      'cpu_safe','commit_pending','reset_commit','physical_commit','physical_pending',
                      'mem_quiesce','warm_busy','warm_failed','rst_warm','epoch_blocked','cpu_done',
                      'cpu_ready','cpu_mem_last','ctrl_mc_last','ctrl_phase_valid','dram_cke',
                      'dram_cs_n','dram_ras_n','dram_cas_n','dram_we_n']:
                row[n]=int(getattr(d,n).value)
            if not row['rst']:
                if tick%2==0 and row['cpu_ready']:
                    assert bool(row['cpu_mem_last'])==cpu,('mailbox-phase',row)
                if row['ctrl_phase_valid']:
                    assert bool(row['ctrl_mc_last'])==(tick%2==0),('physical-phase',row)
                if cpu:
                    if not negative:
                        assert row['safe_to_mailbox']==row['safe_source'],('registered-source-control-capture',row)
                    if row['safe_to_mailbox'] and not row['safe_source']:
                        stale_offer_seen=True
                    assert bool(row['cpu_safe'])==bool(held_safe and row['commit_pending']),('old-CPU-safe',held_safe,row)
                    held_safe=row['safe_to_mailbox']
                if row['physical_commit']:
                    # The controller's inherited unsafe-commit assertion is
                    # preserved. Reject independently one ps BEFORE its edge.
                    legal=(cpu and row['controller_phase']==13 and row['controller_age']<772 and
                           row['mem_quiesce'] and not row['physical_pending']==0)
                    if not legal:
                        if negative and stale_offer_seen and (row['controller_age']>=772 or row['controller_phase']!=13):
                            rejected=True;negative_reason=('stale-safe-offer-unsafe-controller-commit',row)
                            trace.append(row);break
                        raise AssertionError(('unsafe-physical-commit',row))
                    commits+=1
                    assert case is not None and not case.get('commit'),('duplicate-commit',row,cases)
                    case['commit']=row.copy()
                if row['warm_failed']:
                    raise AssertionError(('warm-fault',row,case))
                if row['warm_busy'] and not previous_busy:
                    assert case is not None
                    case['busy_tick']=tick
                if previous_busy and not row['warm_busy']:
                    assert case is not None and case.get('commit'), ('warm-release-without-commit',row,case)
                    case['finish_tick']=tick
                    cases.append(case);case=None
                    earliest_request=tick+8
                    if len(cases)==len(release_ages):
                        break
                previous_busy=row['warm_busy']
                if row['cpu_ready'] and row['dram_cke']!=1:
                    raise AssertionError(('warm-CKE-drop',row))
            if case is not None or row['physical_commit'] or row['safe_source'] or row['rst_warm']:
                trace.append(row)
            await Timer(2,unit='ps')
            if (not negative and not aborted and case is not None and case.get('busy_tick')
                and not case.get('commit') and row['controller_age']>=600 and tick%4==1):
                # Off-MC/CPU-edge asynchronous abort (PLL-lock-loss class).
                # No ordinary stimulus field receives an off-phase exception.
                aborted.append({'case':case,'cold_assert_ps':tick*10000+1,
                                'class':'off-MC-edge cold/PLL-lock-loss-class abort'})
                d.rst.value=1;d.host_req.value=0;d.hold_safe.value=1
                case=None;previous_busy=0;held_safe=0;host_clear_tick=None
                cold_release_tick=tick+7
                earliest_request=cold_release_tick+8
            if cpu:
                if tick==8 or tick==cold_release_tick:
                    d.rst.value=0
                    if tick==cold_release_tick:
                        aborted[-1]['release_ps']=tick*10000+1
                if host_clear_tick==tick:
                    d.host_req.value=0
                    host_clear_tick=None
                if case is None and len(cases)<len(release_ages) and tick>=earliest_request and row['cpu_ready'] and row['controller_age']>=440 and not row['warm_busy']:
                    case={'release_age_target':release_ages[len(cases)],'launch_tick':tick}
                    d.hold_safe.value=1
                    d.host_req.value=(1<<68)|(2<<36)|(15<<32)|0x5741524d
                    host_clear_tick=tick+4
                if case is not None and case.get('busy_tick') and not case.get('offer_released') and row['controller_age']>=case['release_age_target']:
                    d.hold_safe.value=0
                    case['offer_released']=row.copy()
        if negative:
            assert rejected,('delayed-safe mutant NOT rejected',cases,case)
        else:
            assert len(cases)==4 and commits==4,('missing warm recurrence',commits,cases,case)
            assert len(aborted)==1,('missing off-edge cold abort',aborted)
    finally:
        Path('mc50-warm-recurrence.json').write_text(json.dumps({'cases':cases,'unfinished':case,
            'trace':trace,'negative_rejected':rejected,'commits':commits,
            'aborted':aborted,'stale_offer_seen':stale_offer_seen,'negative_reason':negative_reason,
            'clock_source':'common HDL schedule; no vendor PLL model/physical reset qualification',
            'safe_offer_margin':10},indent=2)+'\n')


@cocotb.test()
async def warm_recurrence(d):
    await recurrence(d)


@cocotb.test()
async def delayed_safe_negative(d):
    await recurrence(d,negative=True)
