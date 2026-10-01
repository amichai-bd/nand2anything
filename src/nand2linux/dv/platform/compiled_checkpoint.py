"""Compile only the owned checkpoint using the installed RV32 cross compiler."""
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess


def compile_checkpoint(*, canonical=False, strict_log=None):
    source = Path(__file__).resolve().parents[2] / 'sw'
    output = Path.cwd() / ('canonical_machine_checkpoint' if canonical else 'machine_checkpoint')
    startup = 'canonical_machine_checkpoint' if canonical else 'machine_checkpoint'
    output.mkdir(parents=True, exist_ok=True)
    gcc = shutil.which(os.environ.get('N2L_RISCV_GCC', 'riscv64-unknown-elf-gcc'))
    objcopy = shutil.which(os.environ.get('N2L_RISCV_OBJCOPY', 'riscv64-unknown-elf-objcopy'))
    if not gcc or not objcopy:
        raise RuntimeError('checkpoint requires RISC-V GCC/objcopy; set N2L_RISCV_GCC/N2L_RISCV_OBJCOPY')
    elf, binary = output / 'checkpoint.elf', output / 'checkpoint.bin'
    command = [gcc, '-march=rv32im_zicsr_zifencei', '-mabi=ilp32', '-Os',
               '-Wall', '-Wextra', '-Werror', '-ffreestanding', '-fno-builtin',
               '-fno-pic', '-mno-relax', '-msmall-data-limit=0', '-nostdlib',
               '-nostartfiles', '-Wl,--build-id=none',
               f'-Wl,-T,{source / (startup + ".ld")}',
               f'-Wl,-Map,{output / "checkpoint.map"}',
               str(source / (startup + '.S')), str(source / 'machine_checkpoint.c'),
               '-o', str(elf)]
    for args in (command, [objcopy, '-O', 'binary', str(elf), str(binary)]):
        result = subprocess.run(args, capture_output=True, text=True, timeout=20)
        if strict_log is not None:
            with Path(strict_log).open('a') as log:
                log.write(repr(args) + '\n' + result.stdout + result.stderr)
        if result.returncode or result.stderr:
            raise RuntimeError(f'compiler command={args} status={result.returncode}\n{result.stdout}{result.stderr}')
        if strict_log is not None and re.search(r'\b(?:warning|error):', result.stdout, re.I):
            raise RuntimeError('compiler diagnostics: see strict log')
    data = binary.read_bytes()
    assert 0 < len(data) <= 0x300 and len(data) % 4 == 0
    version = subprocess.run([gcc, '--version'], capture_output=True, text=True,
                             check=True, timeout=5).stdout.splitlines()[0]
    (output / 'manifest.json').write_text(json.dumps(dict(
        compiler=version, command=command, sha256=hashlib.sha256(data).hexdigest(),
        bytes=len(data)), indent=2)+'\n')
    return [int.from_bytes(data[i:i+4], 'little') for i in range(0, len(data), 4)]
