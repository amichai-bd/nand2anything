"""Independent architectural trace/count oracle for the shared benchmark ROI."""
import json
import time
from collections import deque
from pathlib import Path
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge
from src.nand2linux.dv.platform.machine_model import Machine
from .profile_program import compile_program, KERNELS


@cocotb.test(timeout_time=5_000_000, timeout_unit='ns')
async def cpu_profile(dut):
    words, metadata = compile_program()
    # Reuse the architectural decoder, replacing only its checkpoint RAM map.
    model = Machine([], size=131072)
    model.memory = words + [0]*(32768-len(words))
    dut.force_hold.value = 0
    dut.rst.value = 1
    for name in ['load_we','load_index','load_word','unit_req','unit_ready','unit_kill','unit_op','unit_a','unit_b']:
        getattr(dut,name).value = 0
    dut.unit_rst.value = 1
    cocotb.start_soon(Clock(dut.clk,40,unit='ns').start())
    await FallingEdge(dut.clk)
    dut.load_we.value = 1
    for index, word in enumerate(words):
        dut.load_index.value = index
        dut.load_word.value = word
        await FallingEdge(dut.clk)
    dut.load_we.value = 0
    dut.rst.value = 0
    csr_samples, bus_samples = deque(), deque()
    cycle_reads, inst_reads = [], []
    categories = dict.fromkeys(['load_hold','redirect','multiply_wait','divide_wait'],0)
    category_reads=[]
    results, case, n, kernel_trace = [], 0, 0, []
    observed_inst = observed_cycles = None
    start = time.monotonic()
    # Preserve the observed architectural sequence for baseline/A/B comparison.
    # Line buffering retains the first failing transaction when a run aborts.
    trace_file = Path('cpu-profile-retirement.jsonl').open('w', buffering=1)
    bus_file = Path('cpu-profile-access.jsonl').open('w', buffering=1)
    epilogue_file = Path('cpu-profile-epilogue.jsonl').open('w', buffering=1)
    completed = False
    for cycle in range(metadata['max_cycles']):
        await FallingEdge(dut.clk)
        for name in categories:
            categories[name] += int(getattr(dut,name).value)
        # Sample the real acceptance boundary before processing this edge's
        # retirement. Expected instret is decoded architectural order, not an
        # RTL count or a constant wall-clock lag across pipeline holds.
        if int(dut.csr_accept.value):
            csr_samples.append(dict(cycle=cycle, order=model.order,
                pc=int(dut.csr_pc.value), address=int(dut.csr_address.value),
                categories=dict(categories)))
        if int(dut.bus_valid.value):
            event = dict(cycle=cycle, address=int(dut.bus_address.value),
                write=int(dut.bus_write.value), data=int(dut.bus_wdata.value),
                mask=int(dut.bus_mask.value))
            bus_samples.append(event)
            bus_file.write(json.dumps(event)+'\n')
        if int(dut.trace_valid.value):
            pc, insn = int(dut.trace_pc.value), int(dut.trace_instruction.value)
            (epilogue_file if completed else trace_file).write(json.dumps(dict(cycle=cycle, order=model.order,
                pc=pc, instruction=insn,
                rf_write=int(dut.trace_write.value), rd=int(dut.trace_rd.value),
                data=int(dut.trace_data.value), memory_valid=int(dut.trace_mem_valid.value),
                memory_write=int(dut.trace_mem_write.value),
                address=int(dut.trace_addr.value), wdata=int(dut.trace_wdata.value)))+'\n')
            assert (pc,insn)==(model.pc,model.memory[model.pc//4]), (cycle,pc,model.pc,hex(insn))
            csr = insn>>20 if insn&127==0x73 else None
            sample = None
            if csr is not None:
                assert csr_samples, (cycle,pc,'retired CSR without acceptance')
                sample = csr_samples.popleft()
                assert (sample['pc'], sample['address']) == (pc,csr), (sample,pc,csr)
                assert cycle-sample['cycle'] >= 3, (cycle,sample)
                model.csr.update({0xc00:sample['cycle'], 0xc80:0,
                                  0xc02:sample['order'], 0xc82:0})
            expected = model.step()
            assert not expected.trap, (cycle,expected)
            data = int(dut.trace_data.value)
            if expected.rd_write:
                assert int(dut.trace_write.value) and int(dut.trace_rd.value)==expected.rd_address, (cycle,expected)
                # Cycle count has reset phase offset; exact deltas checked below.
                if csr==0xc00:
                    model.reg[expected.rd_address]=data
                else:
                    assert data==expected.rd_write_data, (cycle,expected,data,sample)
            assert int(dut.trace_mem_valid.value)==expected.memory_valid, (cycle,expected)
            if expected.memory_valid:
                assert bus_samples, (cycle,expected,'retired access without accepted request')
                access = bus_samples.popleft()
                assert (access['address'],access['write']) == (expected.memory_address,expected.memory_write), (cycle,access,expected)
                if expected.memory_write:
                    assert (access['data'],access['mask']) == (expected.memory_write_data,expected.memory_write_mask), (cycle,access,expected)
                assert int(dut.trace_addr.value)==expected.memory_address, (cycle,expected)
                assert int(dut.trace_mem_write.value)==expected.memory_write, (cycle,expected)
                if expected.memory_write:
                    assert int(dut.trace_wdata.value)==expected.memory_write_data, (cycle,expected)
            if csr==0xc02: inst_reads.append((model.order-1,sample['order'],data))
            if csr==0xc00:
                cycle_reads.append((sample['cycle'],data))
                category_reads.append(sample['categories'])
            lo, size = metadata['symbols'][KERNELS[case]]
            if lo<=pc<lo+size: kernel_trace.append((pc,insn))
            if expected.memory_write:
                address,value = expected.memory_address,expected.memory_write_data
                if address==0x1ffe0:
                    case=value; kernel_trace=[]; inst_reads=[]; cycle_reads=[]
                    category_reads=[]
                elif address==0x1ffdc: n=value
                elif address==0x1ffe4: observed_inst=value
                elif address==0x1ffe8: observed_cycles=value
                elif address==0x1fff4:
                    factor=[16,16,4,4,4,1,1,1,1,1234567*17,1234567//17,1234567%17,1,0][case]
                    checksum=(10+n*factor)&0xffffffff
                    assert value==checksum, (case,n,value,checksum)
                    assert len(inst_reads)==len(cycle_reads)==2, (inst_reads,cycle_reads)
                    expected_inst=inst_reads[1][1]-inst_reads[0][1]
                    assert observed_inst==expected_inst, (case,n,observed_inst,expected_inst)
                    assert observed_cycles==cycle_reads[1][0]-cycle_reads[0][0], (case,n,observed_cycles,cycle_reads)
                    # Independently check dynamic inner-loop count from branch target.
                    backwards=[(pc,insn) for pc,insn in kernel_trace if insn&127==0x63 and insn>>31]
                    if case!=13:
                        assert len(backwards)==n, (case,n,backwards)
                        branch_pc, branch_insn=backwards[0]
                        off=((branch_insn>>31)<<12)|(((branch_insn>>7)&1)<<11)|(((branch_insn>>25)&63)<<5)|(((branch_insn>>8)&15)<<1)
                        loop_pc=branch_pc+off-8192
                        inner=[item for item in kernel_trace if loop_pc<=item[0]<=branch_pc]
                        body=[18,18,7,7,7,5,5,4,4,4,4,4,6][case]
                        assert len(inner)==body*n, (case,n,len(inner),body*n)
                    results.append(dict(kernel=KERNELS[case],n=n,checksum=value,
                                        instret_observed=observed_inst,instret_expected=expected_inst,
                                        cycles=observed_cycles,kernel_retired=len(kernel_trace),
                                        categories={key:category_reads[1][key]-category_reads[0][key] for key in categories},
                                        category_scope='cycle low-read interval; overlapping observations', instret_reads=inst_reads))
                elif address==0x1fff0 and value==3:
                    assert len(results)==28
                    completed = True
            # The completion-marker store can retire before younger epilogue
            # loads. Continue the oracle to the startup's terminal j-self, and
            # preserve those records separately from the original comparison ROI.
            if completed and insn == 0x0000006f:
                assert not bus_samples and not csr_samples, (list(bus_samples),list(csr_samples))
                Path('cpu-profile.json').write_text(json.dumps(dict(metadata=metadata,
                    wall_seconds=time.monotonic()-start,results=results),indent=2)+'\n')
                dut._log.info('CPU_PROFILE seed=%d references=28 cycles=%d all exact retirement/checksum checks passed',metadata['seed'],cycle)
                trace_file.close()
                bus_file.close()
                epilogue_file.close()
                return
    raise AssertionError(f'100000 cycle bound pc={model.pc:08x}')
