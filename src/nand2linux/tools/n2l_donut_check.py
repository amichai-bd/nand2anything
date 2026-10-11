#!/usr/bin/env python3
"""Check donut's Linux perf path using a qualified SDK and unchanged shell snapshot.

Builds two standalone RV32 programs, restores the existing Verilator perf
fixture, and transfers the programs over its public UART. All output is below
workdir; there is no kernel/image rebuild, permission edit or physical action.
"""
from __future__ import annotations
import argparse
import base64
import gzip
import json
import os
from pathlib import Path
import re
import shlex
import struct
import sys

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src.nand2linux.dv.performance import perf_snapshot
from src.nand2linux.tools import n2l_perf as perf, n2l_workbench as host


POLICY_FILES = {
    'perf_event_paranoid': '/proc/sys/kernel/perf_event_paranoid',
    'perf_user_access': '/proc/sys/kernel/perf_user_access',
    'n2l_coherent': '/sys/bus/event_source/devices/cpu/n2l_coherent',
}
POLICY_COMMAND = '; '.join(f"printf '\\nN2L_POLICY:{name}='; cat {path}"
                           for name, path in POLICY_FILES.items())


class UARTFlow:
    """Public terminal XOFF/XON state; a paused sender has a finite deadline."""
    def __init__(self):
        self.paused = False
        self.since = 0
        self.pauses = self.resumes = 0

    def feed(self, text, now):
        for char in text:
            if char == '\x13' and not self.paused:
                self.paused, self.since = True, now
                self.pauses += 1
            elif char == '\x11' and self.paused:
                self.paused = False
                self.resumes += 1

    def can_send(self, now, timeout):
        if self.paused and now - self.since >= timeout:
            raise TimeoutError('UART XOFF without XON before pause deadline')
        return not self.paused


def uart_character_cycles(state, bit_clocks):
    """Mirror n2l_pkg::uart16550_char_bits_of; use the live public bit period.

    The qualified n2l SoC uses divisor prescale 16. Reject a disabled generator
    or a different live configuration instead of guessing a byte pacing rate.
    """
    divisor = (state['uart.dlm'] << 8) | state['uart.dll']
    frame = state['uart.lcr'] & 15
    bits = 1 + 5 + (frame & 3) + ((frame >> 3) & 1) + 1 + ((frame >> 2) & 1)
    if divisor <= 0 or bit_clocks != divisor * 16:
        raise ValueError('restored UART divisor/live bit period mismatch')
    return dict(divisor=divisor, lcr=state['uart.lcr'], bit_clocks=bit_clocks,
                character_bits=bits, character_cycles=bit_clocks * bits,
                reference_hz=25_000_000)


def check_uart_diagnostic(value, baseline):
    """UART +8 is a side-effect-free {RX-drop, PHY-frame-error} counter pair."""
    if value >> 16 != baseline >> 16:
        raise ValueError('UART RX FIFO drop observed')
    if value & 65535 != baseline & 65535:
        raise ValueError('UART PHY frame error observed')
    return dict(rx_drop=value >> 16, phy_error=value & 65535)


def stream_payload(data):
    encoded = base64.b64encode(gzip.compress(data, mtime=0)).decode('ascii')
    return '\n'.join(encoded[i:i+240] for i in range(0, len(encoded), 240)) + '\n'


def stream_receiver(destination, sequence):
    # Decode while bytes arrive instead of accumulating a large shell heredoc.
    # A final canonical VEOF follows the final newline, so only this reader
    # observes EOF; the interactive shell retains its terminal afterward.
    return (f"printf '\\nN2L_RX_READY_{sequence}\\n'; "
            f"base64 -d > {shlex.quote(destination + '.gz')}")


def check_upload_sha(reply, destination, expected):
    values = re.findall(rf'^([0-9a-f]{{64}})  {re.escape(destination)}\r?$', reply, re.M)
    if values != [expected]:
        raise ValueError('uploaded binary checksum missing, duplicate or different')


def guest_sha_command(destinations):
    """Put every digest on its own line, even if a late shell prompt arrives."""
    if not destinations:
        raise ValueError('at least one guest hash destination is required')
    return "printf '\\n' && sha256sum " + shlex.join(destinations)


def policy_values(reply):
    """Require one tagged integer for every policy field, despite shell prompts."""
    pairs = re.findall(r'^(?:# )?N2L_POLICY:([a-z0-9_]+)=(-?\d+)\r?$', reply, re.M)
    if len(pairs) != len(POLICY_FILES) or {p[0] for p in pairs} != set(POLICY_FILES):
        raise ValueError('missing, duplicate or unexpected policy value')
    return {name: int(value) for name, value in pairs}


def command_completion(reply, sequence):
    """Read a complete status line, never a marker in echoed shell source."""
    matches = list(re.finditer(rf'^N2L_DONE_{sequence}:(\d+)\r?\n', reply, re.M))
    if len(matches) > 1:
        raise ValueError('duplicate command completion')
    return (matches[0].end(), int(matches[0][1])) if matches else None


def startup_writes(data):
    """Decode CSRWI scounteren,2 from the fixture's 20-byte retire records.

    The packed 30-bit concatenation has two leading padding bits: privilege
    at29:28, trap27, memory-valid26, memory-write25, phase24:21, reserved20:0.
    """
    return [dict(cycle=c, pc=pc, instruction=insn, privilege=(flags >> 28) & 3)
            for c, pc, insn, flags, _addr in struct.iter_unpack('<IIIII', data)
            if insn == 0x10615073 and not (flags & (1 << 27))]


def snapshot_spec(directory, index, identity, phase="shell"):
    directory = Path(directory).resolve()
    meta = json.loads((directory / f'snap_{index}.json').read_text())
    catalog = json.loads((directory / 'index.json').read_text())
    if [m for m in catalog['snapshots'] if m['index'] == index] != [meta]:
        raise ValueError('snapshot metadata differs from the complete calibration index')
    perf_snapshot.check_identity(meta, {k: identity[k] for k in ('image', 'workload', 'phase_table')})
    if meta['phase_name'] != phase or not 0 <= meta['capture']['next_command'] < len(perf.COMMANDS):
        raise ValueError(f'requires a {phase} snapshot before a remaining canonical command')
    stem = directory / f'snap_{index}'
    state = perf_snapshot.parse_state(stem.with_suffix('.state'))
    if (state['pc'], state['priv'], state['cycle']) != (meta['pc'], meta['priv'], meta['cycle']):
        raise ValueError('snapshot state/metadata mismatch')
    if perf.sha256(stem.with_suffix('.mem')) != meta['mem_sha256']:
        raise ValueError('snapshot memory checksum mismatch')
    words, _table = perf_snapshot.build_stub(state)
    expected = struct.pack('<III', perf_snapshot.RUN_TAG, 0, len(words)) + struct.pack(f'<{len(words)}I', *words)
    if stem.with_suffix('.stub').read_bytes() != expected:
        raise ValueError('snapshot stub does not match current restore contract')
    return dict(kind='snapshot', mode='donut', snapshot_mem=str(stem.with_suffix('.mem')),
                snapshot_state=str(stem.with_suffix('.state')), stub_records=str(stem.with_suffix('.stub')),
                console_prefix=str(stem.with_suffix('.console')), priv=meta['priv'],
                phase=meta['capture']['phase'], next_command=meta['capture']['next_command'],
                commands=len(perf.COMMANDS), max_cycles=200_000_000)


def bounded_positive(value, maximum):
    """CLI bounds remain finite even for NaN/Inf, negative or enormous input."""
    try:
        result = int(value, 10)
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError(f'must be a decimal integer from 1 through {maximum}') from None
    if not 1 <= result <= maximum:
        raise argparse.ArgumentTypeError(f'must be a decimal integer from 1 through {maximum}')
    return result


def write_runtime_manifest(out, result):
    """Export only a completed full-proof capture, separate from calibration."""
    if result.get('passed') is not True:
        raise ValueError('runtime manifest requires full acceptance PASS')
    out = Path(out)
    guest = result['checks']['guest']['result']
    captures = [c for c in guest['captures'] if c['index'] == 241]
    if len(captures) != 1:
        raise ValueError('runtime manifest requires one authentic capture241')
    files = {}
    for suffix in ('mem', 'state', 'console'):
        path = out / 'guest/test' / f'snap_241.{suffix}'
        files[path.name] = dict(bytes=path.stat().st_size, sha256=perf.sha256(path))
    manifest = dict(source=result['identity']['git_sha'], passed=True,
        cycles=guest['cycles'], wall_seconds=guest['wall_seconds'], capture=captures[0],
        artifacts=result['artifacts'], files=files,
        receipts={'result.json': dict(bytes=(out / 'result.json').stat().st_size,
                                     sha256=perf.sha256(out / 'result.json'))})
    path = out / 'capture241-manifest.json'
    perf.write_json(path, manifest)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk', type=Path, required=True)
    parser.add_argument('--snapshots', type=Path, required=True)
    parser.add_argument('--index', type=int, default=255)
    parser.add_argument('--startup-index', type=int, default=15)
    parser.add_argument('--images', type=Path, required=True)
    parser.add_argument('--vmlinux', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--build-dir', type=Path, help='reuse only a matching n2l_perf_linux build stamp')
    parser.add_argument('--seed', type=int, default=212)
    parser.add_argument('--timeout', type=lambda value: bounded_positive(value, 21_600), default=7200,
                        help='wall-clock safety bound in seconds (1..21600)')
    parser.add_argument('--max-cycles', type=lambda value: bounded_positive(value, 400_000_000),
                        default=200_000_000, help='whole-guest modeled-cycle bound (1..400000000)')
    args = parser.parse_args(argv)
    out = args.out.resolve()
    if out.exists() or not out.is_relative_to(ROOT / 'workdir') or out == ROOT / 'workdir':
        parser.error('--out must be fresh and below this checkout workdir')
    config = perf.load_config()
    images, manifest, vmlinux = perf.resolve_inputs(args, config)
    identity = perf.identity(config, images, manifest, vmlinux, '16k', args.seed)
    spec = snapshot_spec(args.snapshots, args.index, identity)
    spec['max_cycles'] = args.max_cycles
    startup = snapshot_spec(args.snapshots, args.startup_index, identity, 'initramfs')
    startup.update(trace_retire=True, trace_limit=2_500_000, max_cycles=4_000_000)
    host.verify_sdk(args.sdk)
    out.mkdir(parents=True)
    spec['artifacts'] = {}
    for name, source in (
        ('donut', 'src/nand2linux/sw/demos/donut.c'),
        ('access', 'src/nand2linux/dv/pmon/counter_access.c'),
    ):
        plan = host.plan_build(ROOT / source, args.sdk, out / name)
        result = host.build(plan)
        spec['artifacts'][name] = dict(path=result['artifact'], sha256=perf.sha256(result['artifact']),
                                       source_sha256=result['source_sha256'], sdk_sha256=result['sdk_sha256'])
    target = config['profiles']['16k']['target']
    build_dir = args.build_dir
    if build_dir is None:
        perf.precompile(target, out / 'simulator')
        build_dir = out / 'simulator/build/cocotb' / target / 'build'
    stamp = perf.check_build(build_dir, target)
    results = {}
    for name, case, job_spec, result_name in (
        ('startup', 'counter_startup', startup, 'counter-startup.json'),
        ('guest', 'donut_linux', spec, 'donut-linux.json'),
    ):
        job = out / name
        job.mkdir()
        spec_path = job / 'spec.json'
        perf.write_json(spec_path, job_spec)
        command = [sys.executable, str(ROOT / 'src/nand2linux/tools/n2l_perf_job.py'),
                   '--build-dir', str(build_dir.resolve()), '--test-dir', str(job / 'test'),
                   '--top', 'n2l_perf_fixture', '--test-module', 'src.nand2linux.dv.pmon.test_donut_linux',
                   '--testcase', case, '--seed', str(args.seed),
                   '--max-cycles', str(job_spec['max_cycles']), '--spec', str(spec_path)]
        with (job / 'launch.log').open('x') as log:
            code, peak = perf.run_group(command, dict(os.environ), log, args.timeout)
        result_path = job / 'test' / result_name
        result = json.loads(result_path.read_text()) if result_path.exists() else {}
        results[name] = dict(returncode=code, peak_rss_mib=peak, result=result)
        if code != 0 or not result.get('passed'):
            break
    passed = len(results) == 2 and all(r['returncode'] == 0 and r['result'].get('passed') for r in results.values())
    result = dict(passed=passed,
                    identity=identity, snapshot_index_sha256=perf.sha256(args.snapshots / 'index.json'),
                    simulator=stamp, artifacts=spec['artifacts'], checks=results,
                    limits=dict(max_cycles=args.max_cycles, wall_seconds=args.timeout))
    perf.write_json(out / 'result.json', result)
    if passed:
        manifest_path = write_runtime_manifest(out, result)
        print(f'Accepted runtime capture: {manifest_path} SHA256 {perf.sha256(manifest_path)}')
    print(f'Donut Linux {"PASS" if passed else "FAIL"}: {out / "result.json"}')
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
