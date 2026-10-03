"""Independent instruction/retirement and fixed/programmed counter epochs."""
from collections import deque
import cocotb
from cocotb.triggers import Timer
from src.nand2doom.dv.core.rv32im_model import encode_i as I, encode_r as R, encode_csr as C, encode_b as B, encode_j as J
from src.nand2linux.dv.platform.linux_driver import retire


@cocotb.test()
async def pmon_core(dut):
    dut.data_ready.value=1;dut.timer_irq.value=0
    words=[]
    def emit(w):
        pc=4*len(words);words.append(w);return pc
    emit(I(0x7d,0,0,1));emit(C(0x320,1,1,0))
    for slot,event in ((3,1),(4,2),(5,9),(6,5)):
        emit(I(event,0,0,2));emit(C(0x320+slot,2,1,0))
    for addr in (0xb00,0xb80,0xb02,0xb82,0xb03,0xb83,0xb04,0xb84,0xb05,0xb85,0xb06,0xb86):
        emit(C(addr,0,1,0))
    resume=emit(C(0x320,0,1,0))
    emit(I(7,0,0,3));emit(I(3,0,0,4));emit(R(1,4,3,0,5));emit(R(1,4,5,4,6))
    # Known initialized data at0x800, followed immediately by its dependent add.
    emit(I(0x400,0,0,7));emit(I(0x400,7,0,7))
    emit(I(0,7,2,8,0x03));emit(I(1,8,0,9))
    emit(B(8,0,0,0));skipped=emit(I(99,0,0,9))
    emit(J(8,0));skipped2=emit(I(88,0,0,9))
    stop=emit(C(0x320,1,1,0))
    for rd,addr in enumerate((0xb00,0xb02,0xb03,0xb04,0xb05,0xb06),10):emit(C(addr,0,2,rd))
    done=emit(J(0,0))
    expected=[(4*i,w) for i,w in enumerate(words) if 4*i not in (skipped,skipped2)]
    dut.rst.value=1;dut.clk.value=0;dut.load_we.value=0
    async def edge():
        dut.clk.value=0;await Timer(20,unit='ns');dut.clk.value=1;await Timer(20,unit='ns')
    for index,w in list(enumerate(words))+[(0x200,0x55)]:
        dut.load_we.value=1;dut.load_index.value=index;dut.load_word.value=w;await edge()
    dut.clk.value=0;dut.load_we.value=0;dut.rst.value=0
    counts={i:0 for i in (0,2,3,4,5,6)};inhibit=0;selectors={i:0 for i in (3,4,5,6)}
    csr_samples=deque()
    history=[];trace=[];readback={};holds=0;control_counts={5:0,6:0,9:0}
    for cycle in range(2000):
        dut.clk.value=0;await Timer(20,unit='ns')
        r=retire(dut) if int(dut.retire_valid.value) else None
        events=int(dut.events.value)
        for e in control_counts:control_counts[e]+=(events>>(35-e))&1
        history.append(counts.copy())
        if int(dut.csr_accept.value):
            csr_samples.append((cycle, int(dut.csr_pc.value), int(dut.csr_address.value), counts.copy()))
        if r:
            assert not r['trap'],r
            assert (r['pc'],r['instruction'])==expected[len(trace)],r
            trace.append(r)
            if r['csr_valid']:
                assert csr_samples, r
                sample_cycle, sample_pc, sample_address, expected_counts = csr_samples.popleft()
                assert (sample_pc, sample_address) == (r['pc'],r['csr_addr'])
                # Public EX acceptance anchors the snapshot, including admission stalls.
                assert cycle-sample_cycle == 3, (cycle,sample_cycle,r)
                if r['csr_addr'] in (0xb00,0xb02,0xb03,0xb04):
                    i=r['csr_addr']&31
                    assert r['csr_rdata']==(expected_counts[i]&0xffffffff),(cycle,r,expected_counts)
            if r['rf_write_en'] and 10<=r['rf_rd']<=15:readback[r['rf_rd']]=r['rf_data']
        for i in counts:
            active=not (inhibit&(1<<i))
            occurrence = i in (0,3) or (i in (2,4) and r is not None)
            if i==3 and selectors[3]!=1:occurrence=False
            if i==4 and selectors[4]!=2:occurrence=False
            if i in (5,6):occurrence=False # independently check final known events below
            if active and occurrence:counts[i]=(counts[i]+1)&((1<<64)-1)
        if r and r['csr_write']:
            a,v=r['csr_addr'],r['csr_wdata']
            if a==0x320:inhibit=v
            elif 0x323<=a<=0x326:selectors[a-0x320]=v
            elif (a&0xf60)==0xb00 and (a&31) in counts:
                i=a&31;shift=32 if a&0x80 else 0
                counts[i]=(history[-1][i]&~(0xffffffff<<shift))|(v<<shift)
        dut.clk.value=1;await Timer(20,unit='ns')
        if r and r['pc']==done:break
    else:assert False,'core completion bound'
    assert len(trace)==len(expected)
    assert readback[10]==readback[12],readback
    assert readback[11]==readback[13],readback
    # Immediate LW->ADDI holds Execute while the older load occupies MA1
    # (Q103) and MA2 (Q104); WB105 forwards on the following cycle.
    assert readback[14]==2 and readback[15]==2,readback
    assert control_counts[5]==2 and control_counts[6]>0 and control_counts[9]>=2,control_counts
    assert next(r['rf_data'] for r in trace if r['rf_write_en'] and r['rf_rd']==9)==0x56
    dut._log.info('PMON_CORE PASS cycles=%d retired=%d snapshot=%s holds=%s',cycle+1,len(trace),readback,control_counts)


@cocotb.test()
async def pmon_control_events(dut):
    """Known atomic, refused admission, synchronous trap and timer interrupt."""
    dut.data_ready.value=0;dut.timer_irq.value=0
    words=[]
    def emit(w):
        pc=4*len(words);words.append(w);return pc
    emit(I(0x180,0,0,1));emit(C(0x305,1,1,0))
    emit(I(0x400,0,0,7));emit(I(0x400,7,0,7))
    load_pc=emit(I(0,7,2,8,0x03))
    emit(I(1,0,0,4))
    # amoadd.w x9,x4,(x7): load old word, add one, write it exactly once.
    atomic_pc=emit((4<<20)|(7<<15)|(2<<12)|(9<<7)|0x2f)
    emit(I(0,7,2,10,0x03))
    ecall_pc=emit(0x00000073)
    emit(I(128,0,0,1));emit(C(0x304,1,1,0))
    emit(I(8,0,0,1));enable_pc=emit(C(0x300,1,2,0))
    for _ in range(8):emit(I(1,11,0,11))
    done=emit(J(0,0))
    while len(words)<0x180//4:emit(I(0,0,0,0))
    # Interrupt returns to its unchanged EPC; ecall advances past faulting insn.
    emit(C(0x342,0,2,20));emit(B(16,0,20,4))
    emit(C(0x341,0,2,21));emit(I(4,21,0,21));emit(C(0x341,21,1,0))
    emit(0x30200073)
    dut.rst.value=1;dut.clk.value=0;dut.load_we.value=0
    async def edge():
        dut.clk.value=0;await Timer(20,unit='ns');dut.clk.value=1;await Timer(20,unit='ns')
    for idx,w in list(enumerate(words))+[(0x200,0x55)]:
        dut.load_we.value=1;dut.load_index.value=idx;dut.load_word.value=w;await edge()
    dut.clk.value=0;dut.load_we.value=0;dut.rst.value=0
    refused=0;traps=[];observed={i:0 for i in (7,8,10,11)};values={};irq_sent=False
    for cycle in range(1000):
        dut.clk.value=0;await Timer(20,unit='ns')
        ev=int(dut.events.value)
        for i in observed:observed[i]+=(ev>>(35-i))&1
        # An ordinary load/store lookup carries no address (it is translated
        # in Q103H, platform MAS "Data-side VIPT and late faults"): a refused
        # lookup is counted, its address is not observable here
        if int(dut.data_lookup.value) and not int(dut.data_ready.value):
            refused+=1
        r=retire(dut) if int(dut.retire_valid.value) else None
        next_irq=int(dut.timer_irq.value)
        if r:
            if r['trap']:
                traps.append((r['pc'],r['trap_cause']))
                if r['trap_cause']==0x80000007:next_irq=0
            elif r['rf_write_en']:values[r['rf_rd']]=r['rf_data']
            if r['pc']==enable_pc and not r['trap']:
                next_irq=1;irq_sent=True
        dut.clk.value=1;await Timer(20,unit='ns')
        dut.timer_irq.value=next_irq
        if refused==5:dut.data_ready.value=1
        if r and r['pc']==done and not r['trap']:break
    else:assert False,'control completion bound'
    assert irq_sent and refused==5
    assert observed[8]==refused,(observed,refused)
    assert observed[7]>0,observed
    assert observed[10]==len(traps)==2 and observed[11]==1,(observed,traps)
    assert traps[0]==(ecall_pc,11) and traps[1][1]==0x80000007,traps
    assert values[8]==values[9]==0x55 and values[10]==0x56 and values[11]==8,values
    dut._log.info('PMON_CONTROL PASS cycles=%d observed=%s traps=%s',cycle+1,observed,traps)
