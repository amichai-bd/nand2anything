"""Frozen donut slice on the cached SoC over the pin-level SDRAM model (#407, target n2l_donut_soc since #413).

The frozen 768-point donut baseline renderer (donut_baseline.c, the same
source as n2l_donut_cpu) is compiled for SDRAM at 0x80000000 and rendered
three times back to back on n2l_halt_fixture (public ports only): pass 0 is
cold, passes 1-2 are warm. Each pass stores a start/end marker and the FNV
digest of the rendered cells; the test checks the frozen digest and reports
cycles and retired instructions per pass in donut-soc.json.
"""
import json
import shutil
import subprocess
from pathlib import Path

import cocotb
from cocotb.triggers import ReadOnly, RisingEdge

from src.nand2linux.dv.platform.linux_driver import initialize, load_words, retire, tail
from .donut_program import renderer

HERE = Path(__file__).resolve().parent
MARK = 0x80300000
PASSES = 3
DIGEST = 0x3C07BAE3
START = r'''
.section .text.start
.global _start
_start:
  li sp, 0x80200000
  la t0, __bss_start
  la t1, _end
1: bgeu t0, t1, 2f
  sw zero, 0(t0)
  addi t0, t0, 4
  j 1b
2: call bench
.global stop
stop: j stop
'''
SUFFIX = r'''
static char cells[DEMO_ROWS][DEMO_COLS];
void bench(void) {
    volatile unsigned *mark = (volatile unsigned *)0x80300000;
    for (unsigned p = 0; p < 3; p++) {
        mark[0] = 0x100 + p;
        render(cells, 37, 91);
        mark[0] = 0x200 + p;
        unsigned digest = 2166136261u;
        for (unsigned i = 0; i < sizeof(cells); i++)
            digest = (digest ^ (unsigned char)((char *)cells)[i]) * 16777619u;
        mark[1] = digest;
    }
}
'''
PREFIX = '''#include <stdint.h>
#include <stddef.h>
#define DEMO_ROWS 30
#define DEMO_COLS 80
void *memset(void *p, int v, size_t n) {
    unsigned char *q=p; while(n--) *q++=(unsigned char)v; return p;
}
'''


def build():
    gcc = shutil.which('riscv64-unknown-elf-gcc')
    Path('donut_soc.c').write_text(PREFIX + renderer((HERE / 'donut_baseline.c').read_text()) + SUFFIX)
    Path('donut_soc_start.S').write_text(START)
    flags = ['-march=rv32im_zicsr_zifencei', '-mabi=ilp32', '-Os', '-ffreestanding', '-fno-builtin',
             '-fno-pic', '-mno-relax', '-msmall-data-limit=0', '-nostdlib', '-nostartfiles',
             '-Wl,--build-id=none', '-Wl,-Ttext=0x80000000']
    subprocess.run([gcc, *flags, 'donut_soc_start.S', 'donut_soc.c', '-lgcc', '-o', 'donut_soc.elf'], check=True)
    subprocess.run(['riscv64-unknown-elf-objcopy', '-O', 'binary', 'donut_soc.elf', 'donut_soc.bin'], check=True)
    nm = subprocess.run(['riscv64-unknown-elf-nm', 'donut_soc.elf'], check=True, capture_output=True, text=True).stdout
    stop = next(int(l.split()[0], 16) for l in nm.splitlines() if l.split()[-1] == 'stop')
    data = Path('donut_soc.bin').read_bytes()
    data += bytes((-len(data)) % 4)
    return [int.from_bytes(data[i:i + 4], 'little') for i in range(0, len(data), 4)], stop


@cocotb.test()
async def donut_soc(dut):
    words, stop = build()
    await initialize(dut)
    await load_words(dut, words)
    start = int(dut.cycles.value)
    retired = 0
    marks, digests = {}, []
    for _ in range(20_000_000):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.retire_valid.value):
            retired += 1
            r = retire(dut)
            if r['mem_valid'] and r['mem_write'] and r['mem_addr'] in (MARK, MARK + 4):
                if r['mem_addr'] == MARK:
                    marks[r['mem_wdata']] = (int(dut.cycles.value) - start, retired)
                else:
                    digests.append(r['mem_wdata'])
            if r['pc'] == stop:
                break
    else:
        raise AssertionError(f'donut soc timeout tail={tail(dut)}')
    assert digests == [DIGEST] * PASSES, [hex(d) for d in digests]
    passes = []
    for p in range(PASSES):
        (c0, r0), (c1, r1) = marks[0x100 + p], marks[0x200 + p]
        passes.append(dict(cycles=c1 - c0, retired=r1 - r0, ipc=(r1 - r0) / (c1 - c0)))
    Path('donut-soc.json').write_text(json.dumps(dict(points=768, passes=passes), indent=2) + '\n')
    dut._log.info('DONUT_SOC PASS %s', passes)
