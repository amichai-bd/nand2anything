"""Execute a separately compiled/pinned owned C image; never compile in HDL DV."""
import hashlib
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer
from src.nand2linux.dv.platform.cpu_source import launch as launch_cpu_source

from .linux_driver import initialize, load_words, retire
from .canonical_baremetal import check_commit
from .canonical_compiled_checkpoint import (SIGNATURE, STARTUP, EXECUTION, HALT,
    READ, MAX_CYCLES, SEED, expected, check_record, check_guard, check)


async def edge(dut, *, first=False, halt=None, command=None, address=SIGNATURE):
    updates={}
    if halt is not None:updates['halt']=halt
    if command is not None:updates.update(host_cmd=command,host_address=address,host_mask=15,host_data=0)
    if updates:await launch_cpu_source(dut,**updates)
    if not first:await FallingEdge(dut.clk)
    await Timer(1, unit='ns')
    await ReadOnly()
    before, old_tail = int(dut.retire_count.value), int(dut.retire_tail.value)
    raw = retire(dut) if int(dut.retire_valid.value) else None
    response = (int(dut.host_status.value), int(dut.host_read_data.value))
    if first:
        assert before == old_tail == int(dut.cycles.value) == 0 and raw is None
    if int(dut.halted.value):
        assert raw is None
    await RisingEdge(dut.clk)
    await ReadOnly()
    after, new_tail = int(dut.retire_count.value), int(dut.retire_tail.value)
    check_commit(before, after, old_tail, new_tail, raw)
    return dict(raw=raw, response=response, halted=int(dut.halted.value),
                counts=[before, after], tails=[old_tail, new_tail])


@cocotb.test(timeout_time=MAX_CYCLES * 40, timeout_unit='ns')
async def canonical_compiled_checkpoint(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25000000, MAX_CYCLES, SEED)
    data = Path(os.environ['N2L_ABI_IMAGE']).read_bytes()
    assert hashlib.sha256(data).hexdigest() == os.environ['N2L_ABI_IMAGE_SHA256']
    assert 0 < len(data) <= 768 and len(data) % 4 == 0
    words = [int.from_bytes(data[i:i+4], 'little') for i in range(0, len(data), 4)]
    wanted, _, guard = expected(words)
    samples, drain, read_samples, reads = [], [], [], []
    cycles, first, result = 0, None, None
    try:
        await initialize(dut)
        await load_words(dut, words + [0] * (256 - len(words)))
        for cycle in range(STARTUP + EXECUTION):
            sample = await edge(dut, first=cycle == 0)
            cycles += 1
            if first is None:
                assert cycle < STARTUP
            else:
                assert cycle - first < EXECUTION
            if sample['raw'] is None:
                continue
            if first is None:
                first = cycle
            check_record(sample['raw'], wanted[len(samples)])
            samples.append(dict(cycle=cycles, **sample))
            if len(samples) == len(wanted):
                break
        else:
            raise AssertionError('ABI instruction completion bound')
        for _ in range(HALT):
            sample = await edge(dut, halt=1)
            cycles += 1
            check_guard(sample['raw'], guard)
            drain.append(dict(cycle=cycles, **sample))
            if sample['halted']:
                break
        else:
            raise AssertionError('ABI acknowledged halt bound')
        for index in range(8):
            for _ in range(READ):
                sample = await edge(dut, command=1, address=SIGNATURE + index*4)
                cycles += 1
                assert sample['raw'] is None and sample['halted']
                assert sample['response'][0] in (0, 1)
                read_samples.append(dict(cycle=cycles, index=index, **sample))
                if sample['response'][0] == 1:
                    reads.append(sample['response'])
                    break
            else:
                raise AssertionError('ABI coherent held READ bound')
            sample = await edge(dut, command=0)
            cycles += 1
            assert sample['raw'] is None and sample['halted']
        assert cycles < MAX_CYCLES
        result = check([s['raw'] for s in samples], reads, words)
        dut._log.info('C6_COMPILED_ABI PASS seed=85 cycles=%d retirements=%d', cycles, len(samples))
    finally:
        Path('canonical-compiled-checkpoint.json').write_text(json.dumps(dict(
            seed=SEED, cycles=cycles, max_cycles=MAX_CYCLES, first_retirement=first,
            image_sha256=hashlib.sha256(data).hexdigest(), samples=samples,
            drain=drain, read_samples=read_samples, reads=reads, witness=result), indent=2) + '\n')
