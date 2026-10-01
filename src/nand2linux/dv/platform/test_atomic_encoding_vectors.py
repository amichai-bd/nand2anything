"""One separately compiled residual RV32A image on the canonical public fixture."""
import hashlib
import json
import os
from pathlib import Path
import cocotb
from .linux_driver import initialize, load_words
from .test_canonical_compiled_checkpoint import edge
from .atomic_encoding_vectors import (DATA, SEED, STARTUP, EXECUTION, HALT, READ,
                                      MAX_CYCLES, vectors, check_record, check_guard, check)


@cocotb.test(timeout_time=MAX_CYCLES * 40, timeout_unit='ns')
async def atomic_encoding_vectors(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25000000, MAX_CYCLES, SEED)
    data = Path(os.environ['N2L_ATOMIC_IMAGE']).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    assert digest == os.environ['N2L_ATOMIC_IMAGE_SHA256']
    wanted = vectors()
    assert data == b''.join(w.to_bytes(4, 'little') for w in wanted['words'])
    samples, drain, read_samples, reads = [], [], [], []
    cycles, first, witness = 0, None, None
    try:
        await initialize(dut)
        await load_words(dut, wanted['words'])
        for cycle in range(STARTUP + EXECUTION):
            sample = await edge(dut, first=cycle == 0)
            cycles += 1
            assert cycle < STARTUP if first is None else cycle - first < EXECUTION
            if sample['raw'] is None:
                continue
            if first is None:
                first = cycle
            check_record(sample['raw'], wanted['rows'][len(samples)])
            samples.append(dict(cycle=cycles, **sample))
            if len(samples) == len(wanted['rows']):
                break
        else:
            raise AssertionError('atomic encoding execution bound')
        for _ in range(HALT):
            sample = await edge(dut, halt=1)
            cycles += 1
            check_guard(sample['raw'])
            drain.append(dict(cycle=cycles, **sample))
            if sample['halted']:
                break
        else:
            raise AssertionError('atomic encoding halt bound')
        for index in range(5):
            for _ in range(READ):
                sample = await edge(dut, command=1, address=DATA + 4*index)
                cycles += 1
                assert sample['raw'] is None and sample['halted']
                assert sample['response'][0] in (0, 1)
                read_samples.append(dict(cycle=cycles, index=index, **sample))
                if sample['response'][0] == 1:
                    reads.append(sample['response'])
                    break
            else:
                raise AssertionError('atomic encoding coherent READ bound')
            sample = await edge(dut, command=0)
            cycles += 1
            assert sample['raw'] is None and sample['halted']
        assert cycles < MAX_CYCLES
        witness = check([s['raw'] for s in samples], reads)
        dut._log.info('ATOMIC_ENCODINGS PASS seed=85 atomics=32 x0_atomics=12 cycles=%d', cycles)
    finally:
        Path('atomic-encoding-vectors.json').write_text(json.dumps(dict(seed=SEED,
            max_cycles=MAX_CYCLES, cycles=cycles, first_retirement=first,
            image_sha256=digest, samples=samples, drain=drain,
            read_samples=read_samples, reads=reads, witness=witness), indent=2) + '\n')
