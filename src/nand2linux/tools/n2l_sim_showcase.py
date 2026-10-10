#!/usr/bin/env python3
"""nand2linux simulation showcase (#435): prepare, run, render.

Verilator RTL simulation only; never board evidence. See
wiki/showcase/nand2linux/simulation/README.md for the labelled shortcuts.

  prepare --images DIR --cc RISCV32_MUSL_GCC   build donut, merge SDRAM image, write plan
  run     --verilator PATH                     background-friendly cocotb run
  render                                       events.json -> animated SVG per stage
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WORK = ROOT / 'workdir/n2l_sim_showcase'
DONUT_PHYS = 0x80100000          # unused low SDRAM window below OpenSBI (0x80200000)
DONUT_PAD = 24576                 # six 4 KiB blocks for dd; trailing zeros are ignored by the ELF loader
CLOCK = 25_000_000
OUT_MEDIA = ROOT / 'wiki/showcase/nand2linux/simulation'
BOOT_MARKERS = ['OpenSBI v1.3', 'Linux version 6.12.109-nand2linux',
                'Freeing unused kernel image', 'Run /init as init process', '# ']


def done(tag):
    # Typed text contains the split literal, only command output contains the joined one.
    return f'echo @@{tag[:2]}""{tag[2:]}@@', f'@@{tag}@@'


def steps(donut_sha):
    s = []
    for ident, cmd in (('pwd', 'pwd'),
                       ('echo', 'echo "Hello from nand2linux, an RV32 SoC simulated in Verilator"'),
                       ('top', 'top -b -n 1'),
                       ('donut', 'dd if=/dev/mem of=/tmp/donut bs=4096 skip=%d count=%d 2>/dev/null; '
                                 'sha256sum /tmp/donut; chmod +x /tmp/donut; /tmp/donut 4 1'
                        % (DONUT_PHYS // 4096, DONUT_PAD // 4096))):
        typed, marker = done(ident.upper() + 'END')
        s.append({'id': ident, 'command': cmd, 'type': f'{cmd}; {typed}', 'done': marker})
    return s


def prepare(args):
    WORK.mkdir(parents=True, exist_ok=True)
    images = Path(args.images).resolve()
    elf = WORK / 'donut'
    subprocess.run([args.cc, '-static', '-Os', '-s', '-o', str(elf),
                    str(ROOT / 'src/nand2linux/sw/demos/donut.c')], check=True)
    blob = elf.read_bytes()
    assert len(blob) <= DONUT_PAD
    blob += bytes(DONUT_PAD - len(blob))
    donut_sha = hashlib.sha256(blob).hexdigest()
    hexlines = [f'@{(DONUT_PHYS - 0x80000000) // 4:x}']
    hexlines += [f'{int.from_bytes(blob[i:i + 4], "little"):08x}' for i in range(0, len(blob), 4)]
    base = (images / 'memory.hex').read_text()
    merged = WORK / 'memory.hex'
    merged.write_text(base.rstrip('\n') + '\n' + '\n'.join(hexlines) + '\n')
    plan = {'memory_hex': str(merged), 'boot_markers': BOOT_MARKERS, 'steps': steps(donut_sha),
            'provenance': {'base_memory_sha256': hashlib.sha256(base.encode()).hexdigest(),
                           'base_manifest_sha256': hashlib.sha256((images / 'manifest.json').read_bytes()).hexdigest(),
                           'donut_padded_sha256': donut_sha, 'donut_elf_bytes': elf.stat().st_size,
                           'donut_phys': hex(DONUT_PHYS), 'merged_memory_sha256':
                           hashlib.sha256(merged.read_bytes()).hexdigest()}}
    (WORK / 'plan.json').write_text(json.dumps(plan, indent=1))
    print(json.dumps(plan['provenance'], indent=1))


def run(args):
    reg = json.loads((ROOT / 'src/nand2linux/cfg/targets.json').read_text())
    tgt = next(v for k, v in _targets(reg) if k == 'n2l_linux_shell_fast')
    test = WORK / 'test'; build = WORK / 'build'
    test.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, 'tools/build/cocotb_driver.py', '--action', 'test', '--top', tgt['top'],
           '--test-module', 'src.nand2linux.dv.platform.showcase_linux', '--testcase', 'showcase',
           '--seed', '85', '--clock-hz', str(CLOCK), '--max-cycles', str(args.max_cycles),
           '--verilator', args.verilator, '--build-dir', str(build), '--test-dir', str(test),
           '--results', str(test / 'results.xml'), '--build-log', str(WORK / 'build.log'),
           '--test-log', str(WORK / 'test.log'), '--public-depth', '1', '--timescale', '1ns/1ps',
           '--parameter', 'SDRAM_FAST=1']
    for src in tgt['sources']:
        cmd += ['--source', src]
    env = dict(**__import__('os').environ, N2L_SHOWCASE_PLAN=str(WORK / 'plan.json'),
               N2L_SHOWCASE_OUT=str(test))
    t0 = time.time()
    rc = subprocess.run(cmd, cwd=ROOT, env=env).returncode
    (WORK / 'wall.json').write_text(json.dumps({'rc': rc, 'wall_seconds': round(time.time() - t0, 1)}))
    print('rc', rc, 'wall', round(time.time() - t0, 1))
    return rc


def _targets(reg):
    t = reg.get('targets', reg)
    return t.items()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('prepare'); a.add_argument('--images', required=True); a.add_argument('--cc', required=True)
    b = sub.add_parser('run'); b.add_argument('--verilator', required=True)
    b.add_argument('--max-cycles', type=int, default=600_000_000)
    c = sub.add_parser('render'); c.add_argument('--out', default=str(OUT_MEDIA))
    args = p.parse_args()
    if args.cmd == 'prepare':
        prepare(args)
    elif args.cmd == 'run':
        sys.exit(run(args))
    else:
        from n2l_sim_showcase_render import render
        render(WORK, Path(args.out))


if __name__ == '__main__':
    main()
