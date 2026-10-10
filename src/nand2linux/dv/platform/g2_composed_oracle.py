"""Composed G2 public acceptance/architectural-effect checker."""
from .g2_composed_program import BASE, DATA, STORES, SIGNATURE, STORE_VALUE, program

FIELDS=('lookup_atomic','data_ready','atomic_start','atomic_request','cache_accept',
        'cache_write','cache_ready','memory_hold','redirect','data_busy',
        'reservation_clear','execute_pc','slot_pc','request_address','request_data','request_mask')

def check(samples,records):
    words,n=program()
    assert samples and len(samples)<26500
    assert [s['cycle'] for s in samples]==list(range(len(samples)))
    by_pc={}
    for cycle,r in records:
        assert not r['trap'],r
        assert BASE <= r['pc'] <= n['stop'] and r['pc'] % 4 == 0,r
        by_pc.setdefault(r['pc'],[]).append((cycle,r))
        assert r['instruction']==words[(r['pc']-BASE)//4],r
        if r['rf_write_en']:
            assert r['rf_rd']==((r['instruction']>>7)&31),r
    expected_pcs=set(range(BASE,n['stop']+4,4))-{n['poison']}
    assert set(by_pc)==expected_pcs
    assert [r['pc'] for _,r in records]==sorted(expected_pcs)
    assert [cycle for cycle,_ in records]==sorted(set(cycle for cycle,_ in records))
    assert all(len(rows)==1 for rows in by_pc.values()),by_pc
    def rec(name):return by_pc[n[name]][0]
    for name,value in [('cold_amo',7),('atomic_readback',16),('separator',1),
                       ('stores_readback',STORE_VALUE),('lr',16),('after_failed_sc',16)]:
        _,r=rec(name);assert r['rf_write_en'] and r['rf_data']==value,(name,r)
    _,sc=rec('sc_after_store')
    assert sc['rf_write_en'] and sc['rf_data']!=0 and not sc['mem_valid'],sc
    for name,address,value in [('cold_amo',DATA,16),('store_a',STORES,STORE_VALUE),
            ('store_b',STORES,STORE_VALUE),('clear_store',STORES+4,STORE_VALUE),
            ('signature',SIGNATURE,0x600d0060)]:
        _,r=rec(name)
        assert (r['mem_valid'],r['mem_write'],r['mem_addr'],r['mem_wdata'],r['mem_byte_en'])==(1,1,address,value,15),(name,r)
    for name,address in [('atomic_readback',DATA),('stores_readback',STORES),
                         ('lr',DATA),('after_failed_sc',DATA)]:
        _,r=rec(name)
        assert (r['mem_valid'],r['mem_write'],r['mem_addr'],r['mem_byte_en'])==(1,0,address,15),(name,r)
    wants=[('cold_amo',False,DATA,None),('cold_amo',True,DATA,16),
           ('atomic_readback',False,DATA,None),('store_a',True,STORES,STORE_VALUE),
           ('store_b',True,STORES,STORE_VALUE),('stores_readback',False,STORES,None),
           ('lr',False,DATA,None),('clear_store',True,STORES+4,STORE_VALUE),
           ('after_failed_sc',False,DATA,None),('signature',True,SIGNATURE,0x600d0060)]
    accepted=[s for s in samples if s['cache_accept']]
    assert len(accepted)==len(wants),(accepted,wants)
    for s,(name,write,address,data) in zip(accepted,wants):
        owner=s['execute_pc'] if s['atomic_request'] else s['slot_pc']
        assert s['cache_ready'] and not s['memory_hold']
        assert bool(s['atomic_request']) == (name in ('cold_amo','lr'))
        assert (owner,bool(s['cache_write']),s['request_address'])==(n[name],write,address),(name,s)
        assert s['cycle']<rec(name)[0],(name,s)
        if write:assert (s['request_data'],s['request_mask'])==(data,15),(name,s)
    starts=[s for s in samples if s['atomic_start']]
    assert [s['execute_pc'] for s in starts]==[n['cold_amo'],n['lr'],n['sc_after_store']]
    assert all(s['data_ready'] and not s['memory_hold'] for s in starts)
    wait=[s for s in samples if s['execute_pc']==n['cold_amo'] and s['lookup_atomic'] and not s['data_ready']]
    assert wait and max(s['cycle'] for s in wait)<starts[0]['cycle']<accepted[0]['cycle']
    assert all(not s['atomic_start'] and not s['atomic_request'] for s in wait)
    redirects=[s for s in samples if s['redirect'] and s['execute_pc']==n['redirect']]
    assert len(redirects)==1 and redirects[0]['data_busy'],redirects
    assert rec('store_a')[0]<rec('separator')[0]<rec('redirect')[0]<rec('store_b')[0]
    clear=[s for s in accepted if s['slot_pc']==n['clear_store'] and not s['atomic_request']]
    assert len(clear)==1 and clear[0]['reservation_clear']
    # The younger store's Q103H clear may share the LR's retirement (commit)
    # edge but never precede it; the LR's reservation request is accepted
    # before its retirement (checked above).
    assert rec('lr')[0]<=clear[0]['cycle'],(rec('lr')[0],clear)
    assert clear[0]['cycle']<starts[-1]['cycle']<rec('sc_after_store')[0]
    return dict(cold_wait_cycles=len(wait),atomic_starts=len(starts),
                accepted=len(accepted),identical_store_owners=[n['store_a'],n['store_b']],
                busy_redirect_cycle=redirects[0]['cycle'],same_hart_clear=True)
