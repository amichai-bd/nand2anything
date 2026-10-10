"""Prepare the hash-pinned current loader ROM for existing simulation targets."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from tools.build import run_history
from src.nand2linux.tools.abi_regression import ROOT, fresh_path
from src.nand2linux.tools.n2l_boot import pinned_layout, render_linker, pack_rom
from src.nand2linux.dv.fpga.loader_oe_oracle import check_binary, ROM_SHA

TARGETS = ('n2l_loader_smoke', 'n2l_loader_new_rom_smoke', 'n2l_loader_r_observed_oe',
           'n2l_loader_w_observed_oe', 'n2l_loader_late_r_observed_oe',
           'n2l_warm_consumers_refresh', 'n2l_warm_consumers_response',
           'n2l_warm_rom_handshake')


def prepare(output):
    tools = {}
    for key, command in (('GCC', 'gcc'), ('OBJCOPY', 'objcopy'), ('NM', 'nm')):
        tools[key] = shutil.which(os.environ.get('N2L_RISCV_'+key, 'riscv64-unknown-elf-'+command))
        if tools[key] is None:
            raise ValueError('missing RISC-V '+key)
    (output/'loader.ld').write_text(render_linker(pinned_layout()))
    flags = ['-march=rv32ima_zicsr_zifencei', '-mabi=ilp32']
    common = flags + ['-ffreestanding', '-fno-builtin', '-Os', '-Wall', '-Wextra', '-Werror',
                      '-I'+str(ROOT/'src/nand2linux/sw/include')]
    elf, binary = output/'boot_loader.elf', output/'boot_loader.bin'
    commands = [
        [tools['GCC'], *common, '-c', str(ROOT/'src/nand2linux/sw/firmware/boot_loader_start.S'), '-o', str(output/'start.o')],
        [tools['GCC'], *common, '-c', str(ROOT/'src/nand2linux/sw/firmware/boot_loader.c'), '-o', str(output/'loader.o')],
        [tools['GCC'], *flags, '-nostdlib', '-nostartfiles', '-Wl,--build-id=none',
         '-T'+str(output/'loader.ld'), '-o', str(elf), str(output/'start.o'), str(output/'loader.o')],
        [tools['OBJCOPY'], '-O', 'binary', '--only-section=.text', str(elf), str(binary)],
        [tools['NM'], '-n', str(elf)]]
    for index, command in enumerate(commands):
        result = subprocess.run(command, cwd=output, capture_output=True, text=True, timeout=15)
        (output/f'command-{index}.json').write_text(json.dumps(dict(argv=command,
            returncode=result.returncode, stdout=result.stdout, stderr=result.stderr), indent=2)+'\n')
        if result.returncode or result.stderr or re.search(r'\b(?:warning|error):', result.stdout, re.I):
            raise ValueError('loader preparation failed or emitted diagnostics')
    data = binary.read_bytes()
    check_binary(data)  # Original binary SHA and architectural instruction anchors.
    packed = pack_rom(data)
    if hashlib.sha256(packed.encode()).hexdigest() != ROM_SHA:
        raise ValueError('packed loader ROM differs from original test pin')
    if b''.join(bytes.fromhex(line)[::-1] for line in packed.splitlines()) != data + bytes(4096-len(data)):
        raise ValueError('loader packing round trip failed')
    symbols = {parts[2]: int(parts[0], 16) for line in result.stdout.splitlines()
               if len(parts := line.split()) == 3}
    if (symbols['_start'] != 0x80000000 or symbols['__stack_top'] != 0x80110000
            or not 0x80100000 <= symbols['loader_overrun'] < symbols['__bss_end'] <= symbols['__stack_bottom']
            or 'n2l_loader_test_terminal' in symbols):
        raise ValueError('loader entry/BSS/stack layout differs from qualified contract')
    (output/'n2l_boot_rom.hex').write_text(packed)
    return 0


def validate_prepared_inputs(output):
    """Reject missing or changed inputs before launching the RTL builder."""
    for name in ('boot_loader.bin', 'n2l_boot_rom.hex'):
        path = output/name
        if path.is_symlink() or not path.is_file():
            raise ValueError('missing or non-regular prepared loader input: '+name)
    binary = (output/'boot_loader.bin').read_bytes()
    check_binary(binary)
    rom = (output/'n2l_boot_rom.hex').read_bytes()
    if len(rom) != 8448 or hashlib.sha256(rom).hexdigest() != ROM_SHA:
        raise ValueError('prepared loader ROM size/SHA256 mismatch')
    if rom != pack_rom(binary).encode():
        raise ValueError('prepared loader ROM does not pack the checked binary')
    return 0


def execute(target, output, workdir):
    if target not in TARGETS:
        raise ValueError('unsupported current-loader target')
    output, workdir = fresh_path(output), fresh_path(workdir)
    if output.is_relative_to(workdir) or workdir.is_relative_to(output):
        raise ValueError('preparation and simulator directories must be separate')
    original = json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets'][target]
    if original.get('runtime_inputs'):
        raise ValueError('target already declares runtime inputs; review composition')
    output.mkdir(parents=True)
    status = run_history.call_step('prepare', lambda: prepare(output))
    if status:
        return status
    run_history.call_step('validate-inputs', lambda: validate_prepared_inputs(output))
    # Only add the two freshly prepared files. All RTL, clock, seed, oracle,
    # cycle limit and timeout fields are copied from the owning registry.
    prepared = dict(original, runtime_inputs=[str((output/name).relative_to(ROOT))
                    for name in ('boot_loader.bin', 'n2l_boot_rom.hex')])
    registry = output/'registry.json'
    registry.write_text(json.dumps(dict(schema_version=2, targets={target: prepared}), indent=2)+'\n')
    return subprocess.run([sys.executable, '-B', 'tools/build/build.py',
        '--registry', str(registry), '--workdir', str(workdir), 'test', target],
        # The builder owns the original action deadline and its two-second
        # TERM/KILL cleanup. Do not race that deadline from the parent: allow
        # startup/recording and cleanup to finish and preserve its return code.
        cwd=ROOT, timeout=original['timeout_seconds'] + 5).returncode


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', choices=TARGETS, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--workdir', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        return run_history.record_action(ROOT, 'linux-loader-preparation',
            dict(target=args.target, output=str(args.output), workdir=str(args.workdir)),
            lambda: execute(args.target, args.output, args.workdir))
    except run_history.RecordingError as error:
        print(error, file=sys.stderr)
        return 75
    except (OSError, ValueError, KeyError, AssertionError, subprocess.SubprocessError) as error:
        print(error, file=sys.stderr)
        return 124 if isinstance(error, subprocess.TimeoutExpired) else 1


if __name__ == '__main__':
    raise SystemExit(main())
