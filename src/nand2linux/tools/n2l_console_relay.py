"""Build the guest relay (the Linux "screen" program) from the checked-in sources with the SDK.

Reproduces the recorded qualification build (`slot108hostfsrelaycompile02`): generated wire headers,
the fixed RV32 musl argv, `--strip-debug` into a separate ELF, and `validate_elf` of the result.
The result is cached below the repository's `workdir/console/relay/<key>/` where `<key>` hashes
the exact source bytes, the generated headers, the argv template and the SDK identity, so a
second Start screen is a cache hit. Nothing here touches the guest.
"""
from __future__ import annotations
import hashlib
import json
import os
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

from src.nand2linux.tools import n2l_live, n2l_workbench as host, n2l_workbench_child_wire, n2l_workbench_wire
from src.nand2linux.tools.n2l_console_sdk import repository_root

CHECKOUT = Path(__file__).resolve().parents[3]
SOURCES = ('src/nand2linux/sw/live/relay.c', 'src/nand2linux/sw/workbench/service.c',
           'src/nand2linux/sw/workbench/child_reaper.c', 'src/nand2linux/sw/workbench/worker_files.c',
           'src/nand2linux/sw/workbench/sha256.c', 'src/nand2linux/sw/workbench/wire_adapter.c',
           'src/nand2linux/sw/workbench/child_adapter.c',
           'src/nand2linux/sw/linux/buildroot/package/n2l-console/src/input.c')
HEADERS = ('src/nand2linux/sw/live/frame_codec.h', 'src/nand2linux/sw/live/abi.h', 'src/nand2linux/sw/live/diagnostic.h', 'src/nand2linux/sw/live/workbench_bridge.h',
           'src/nand2linux/sw/vga_text/text_window.h', 'src/nand2linux/sw/workbench/service.h',
           'src/nand2linux/sw/workbench/worker_files.h', 'src/nand2linux/sw/workbench/sha256.h',
           'src/nand2linux/sw/workbench/fd_close.h', 'src/nand2linux/sw/workbench/wire_adapter.h',
           'src/nand2linux/sw/workbench/child_adapter.h',
           'src/nand2linux/sw/linux/buildroot/package/n2l-console/src/input.h')
FLAGS = ('-march=rv32ima_zicsr_zifencei', '-mabi=ilp32', '-std=c11', '-Os', '-static', '-fno-pie', '-no-pie',
         '-mno-relax', '-Wl,--no-relax,--build-id=none,-z,noexecstack', '-Wall', '-Wextra', '-Werror',
         '-D_GNU_SOURCE', '-DN2L_LIVE_RV32', '-DN2L_LIVE_WORKBENCH', '-DN2L_LIVE_LOCAL_INPUT')
GUEST_PATH = '/tmp/n2lwb06/relay'   # distinct directory for the Files workspace relay ABI
IMAGE_PATH = '/usr/bin/n2l-relay'     # shipped by the n2l-relay Buildroot package (#160); inittab copies it to GUEST_PATH at boot
DEFAULT_ESTIMATE_S = 8
UPLOAD_ESTIMATE_MINUTES = 25   # shell-typed verified bootstrap of ~122 KB at 115200 (measured 24-26 min)


def generated_headers():
    return {'wire.h': n2l_live.c_definitions(),
            'workbench_wire_generated.h': n2l_workbench_wire.c_definitions(),
            'workbench_child_generated.h': n2l_workbench_child_wire.c_definitions()}


def cache_key(sdk_identity, checkout=CHECKOUT):
    h = hashlib.sha256()
    for rel in SOURCES + HEADERS:
        h.update(rel.encode()); h.update(host.regular_bytes(checkout / rel, host.SOURCE_LIMIT))
    for name, text in sorted(generated_headers().items()):
        h.update(name.encode()); h.update(text.encode())
    h.update(' '.join(FLAGS).encode()); h.update(sdk_identity.encode())
    return h.hexdigest()[:16]


def cache_dir(checkout=CHECKOUT):
    return repository_root(checkout) / 'workdir/console/relay'


def cached(manifest, checkout=CHECKOUT):
    """Existing validated build for the current sources and SDK, or None."""
    sdk = host.verify_sdk(manifest)
    out = cache_dir(checkout) / cache_key(sdk.identity, checkout)
    result = out / 'result.json'
    if result.is_file():
        data = json.loads(result.read_text())
        elf = out / 'relay.strip-debug.elf'
        if (data.get('status') == 'validated' and data.get('guest') == GUEST_PATH and
                elf.is_file() and host.digest(elf.read_bytes()) == data['sha256']):
            return data
    return None


def build(manifest, *, cancel=None, log=None, checkout=CHECKOUT, timeout=60):
    """Compile, strip and validate the relay; returns the result dict (also written next to the ELF).
    `log(line)` receives progress text; `cancel` (threading.Event) aborts between steps."""
    cancel = cancel or threading.Event()
    log = log or (lambda line: None)
    hit = cached(manifest, checkout)
    if hit:
        log('relay build cache hit: ' + hit['artifact']); return hit
    sdk = host.verify_sdk(manifest)
    out = cache_dir(checkout) / cache_key(sdk.identity, checkout)
    if out.exists():
        shutil.rmtree(out)  # a failed or interrupted build must never block the retry
    out.mkdir(parents=True, exist_ok=False)
    headers = out / 'headers'; headers.mkdir(exist_ok=True)
    for name, text in generated_headers().items():
        (headers / name).write_text(text)
    roles = sdk.roles
    argv = [str(roles['compiler']), '--sysroot=' + str(sdk.sysroot),
            '-B' + str(roles['linker'].parent) + '/', '-B' + str(roles['assembler'].parent) + '/',
            '-B' + str(roles['cc1'].parent) + '/', *FLAGS,
            '-I' + str(headers), '-I' + str(checkout / 'src/nand2linux/sw/workbench'),
            *[str(checkout / rel) for rel in SOURCES],
            '-Wl,-Map=' + str(out / 'relay.map'), '-o', str(out / 'relay.elf')]
    strip = roles['compiler'].with_name(roles['compiler'].name.replace('-gcc', '-strip'))
    env = {'PATH': str(roles['compiler'].parent) + ':/usr/bin:/bin', 'LC_ALL': 'C', 'SOURCE_DATE_EPOCH': '0', 'TMPDIR': str(out)}
    started = time.monotonic()
    steps = [('compile', argv), ('strip-debug', [str(strip), '--strip-debug', '-o', str(out / 'relay.strip-debug.elf'), str(out / 'relay.elf')])]
    with (out / 'build.log').open('w') as logfile:
        for name, cmd in steps:
            if cancel.is_set():
                raise host.WorkbenchError('relay build cancelled')
            log(f'{name}: {Path(cmd[0]).name} …')
            logfile.write(f'## {name}\n' + ' '.join(cmd) + '\n'); logfile.flush()
            proc = subprocess.Popen(cmd, cwd=out, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, start_new_session=True)
            try:
                stdout, _ = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)  # the whole cc1/ld process group, not just the driver
                proc.wait(timeout=5)
                (out / 'result.json').write_text(json.dumps({'status': 'failed', 'step': name, 'rc': 'timeout'}) + '\n')
                raise host.WorkbenchError(f'relay {name} timed out after {timeout} s; see {out / "build.log"}')
            text = stdout.decode('utf-8', 'replace')
            logfile.write(text + '\n'); logfile.flush()
            for line in text.splitlines()[-5:]:
                log(line)
            if proc.returncode:
                (out / 'result.json').write_text(json.dumps({'status': 'failed', 'step': name, 'rc': proc.returncode}) + '\n')
                raise host.WorkbenchError(f'relay {name} exited {proc.returncode}; see {out / "build.log"}')
    data = host.regular_bytes(out / 'relay.strip-debug.elf', host.ELF_LIMIT)
    result = host.validate_elf(data)
    result.update(status='validated', artifact=str(out / 'relay.strip-debug.elf'), sha256=host.digest(data),
                  bytes=len(data), guest=GUEST_PATH, sdk_sha256=sdk.identity, key=out.name,
                  seconds=round(time.monotonic() - started, 1), log=str(out / 'build.log'),
                  sources={rel: host.digest(host.regular_bytes(checkout / rel, host.SOURCE_LIMIT)) for rel in SOURCES + HEADERS})
    (out / 'result.json').write_text(json.dumps(result, indent=1) + '\n')
    log(f'relay validated: {result["bytes"]} bytes, sha256 {result["sha256"][:16]}…')
    return result
