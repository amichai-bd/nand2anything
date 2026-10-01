"""Cold reset is the sole reservation invalidation between the two LR/SC epochs."""
from .reset_reservation_program import BASE,DATA,images

def check_boundary(before,active,released):
    assert before['reservation']==1 and before['rst']==before['rst_func']==0
    assert before['count']==3
    assert len(active)==2
    for edge in active:
        assert edge['rst']==edge['rst_func']==1,edge
        assert edge['count']==edge['tail']==edge['reservation']==0,edge
    assert released['rst']==released['rst_func']==0,released
    assert released['count']==released['tail']==released['reservation']==0,released

def check_records(first,second):
    pair,n=images()
    assert [r['pc'] for _,r in first]==[BASE,BASE+4,n['lr_before']]
    assert [r['pc'] for _,r in second]==list(range(BASE,n['stop']+4,4))
    for records,words in zip((first,second),pair):
        assert [c for c,_ in records]==sorted(set(c for c,_ in records))
        for _,r in records:
            assert not r['trap'] and not r['csr_valid'],r
            assert r['instruction']==words[(r['pc']-BASE)//4],r
            if r['rf_write_en']:
                assert r['rf_rd']==((r['instruction']>>7)&31),r
    lr=first[-1][1]
    assert lr['rf_write_en'] and lr['rf_data']==7
    assert (lr['mem_valid'],lr['mem_write'],lr['mem_addr'],lr['mem_byte_en'])==(1,0,DATA,15)
    by_pc={r['pc']:r for _,r in second}
    failed=by_pc[n['sc_after']]
    assert failed['rf_write_en'] and failed['rf_data']!=0 and not failed['mem_valid'],failed
    for name,value in [('lr_fresh',7),('sc_fresh',0),('readback',27)]:
        r=by_pc[n[name]];assert r['rf_write_en'] and r['rf_data']==value,(name,r)
    for name in ('lr_fresh','readback'):
        r=by_pc[n[name]]
        assert (r['mem_valid'],r['mem_write'],r['mem_addr'],r['mem_byte_en'])==(1,0,DATA,15),(name,r)
    writes=[r for records in (first,second) for _,r in records if r['mem_valid'] and r['mem_write']]
    assert len(writes)==1 and writes[0]['pc']==n['sc_fresh']
    assert (writes[0]['mem_addr'],writes[0]['mem_wdata'],writes[0]['mem_byte_en'])==(DATA,27,15)
    assert not any(r['mem_valid'] for _,r in first[:-1])
    assert not any(r['mem_valid'] for _,r in second[:3])
    return dict(prior_lr=7,post_reset_sc_failed=True,fresh_lr=7,fresh_sc=0,readback=27,stores=1)
