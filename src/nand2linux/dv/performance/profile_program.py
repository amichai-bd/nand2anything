"""Compile the authoritative single-file benchmark, never copied kernel bodies."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
SOURCE = ROOT / 'src/nand2linux/sw/demos/cpu_benchmark.c'
KERNELS = ['alu_ind', 'alu_dep', 'load0', 'load1', 'load3', 'taken', 'untaken',
           'direct', 'indirect', 'multiply', 'divide', 'remain_op', 'alternating', 'empty']


def compile_program():
    prefix = os.environ['CPU_BENCH_TOOL_PREFIX']
    source = Path('profile.c').resolve()
    source.write_text('#define main unused_linux_main\n#include "' + str(SOURCE) + '''"
#undef main
void bench(void) {
    memory[0]=1;
    for (unsigned n=1;n<=7;n+=6) for (unsigned g=0;g<14;g++) {
        struct result r;
        counters=1;
        *(volatile unsigned *)0x1ffe0=g;
        *(volatile unsigned *)0x1ffdc=n;
        measured_work(g,0,n,&r);
        *(volatile unsigned *)0x1ffe4=(unsigned)r.instructions;
        *(volatile unsigned *)0x1ffe8=(unsigned)r.cycles;
        *(volatile unsigned *)0x1fff4=r.checksum;
    }
    *(volatile unsigned *)0x1fff0=3;
}
''')
    elf, binary = Path('profile.elf').resolve(), Path('profile.bin').resolve()
    command = [prefix+'gcc', '-march=rv32im_zicsr_zifencei', '-mabi=ilp32', '-Os',
               '-Wall', '-Wextra', '-Werror', '-ffunction-sections', '-fdata-sections',
               '-fno-stack-protector', '-fno-pic', '-fno-pie', '-mno-relax', '-msmall-data-limit=0',
               '-nostdlib', '-nostartfiles', '-static', '-Wl,--gc-sections',
               '-Wl,--build-id=none', '-Wl,-T,'+str(HERE/'donut.ld'),
               str(HERE/'donut_start.S'), str(source), '-lgcc', '-o', str(elf)]
    start = time.monotonic()
    def run(argv):
        result = subprocess.run(argv, capture_output=True, timeout=30)
        with Path('profile-compile.log').open('ab') as log:
            log.write((repr(argv)+'\n').encode()+result.stdout+result.stderr)
        assert result.returncode==0, result.stderr.decode()
        assert not result.stderr, result.stderr.decode()
        return result.stdout.decode()
    run(command)
    run([prefix+'objcopy', '-O', 'binary', str(elf), str(binary)])
    disassembly = run([prefix+'objdump', '-d', '-M', 'no-aliases', str(elf)])
    Path('profile.dis').write_text(disassembly)
    symbols = {}
    for line in run([prefix+'nm', '-S', str(elf)]).splitlines():
        fields = line.split()
        if len(fields)==4 and fields[-1] in KERNELS:
            symbols[fields[-1]] = [int(fields[0],16), int(fields[1],16)]
    assert set(symbols)==set(KERNELS), symbols
    data = binary.read_bytes()
    assert len(data)<0x10000
    data += bytes(-len(data)%4)
    metadata = dict(source_sha256=hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
                    binary_sha256=hashlib.sha256(data).hexdigest(), command=command,
                    compiler=run([prefix+'gcc','--version']).splitlines()[0],
                    compile_seconds=time.monotonic()-start, symbols=symbols,
                    seed=int(os.environ.get('DV_SEED','101')),
                    max_cycles=int(os.environ.get('DV_MAX_CYCLES','100000')), repetitions=[1,7],
                    environment='real product CPU; ideal memory; no OS/cache/MMU/SDRAM')
    Path('profile-program.json').write_text(json.dumps(metadata,indent=2)+'\n')
    return [int.from_bytes(data[i:i+4],'little') for i in range(0,len(data),4)], metadata
