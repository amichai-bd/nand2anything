#!/usr/bin/env python3
"""Recheck actual Donut counters from a hash-pinned accepted runtime capture.

This supported diagnostic is separate from the full UART-upload acceptance
and from the canonical calibration catalog. It never edits input snapshots.
The current perf build qualification admits this entrypoint and its DV module.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src.nand2linux.dv.performance import perf_snapshot
from src.nand2linux.tools import n2l_perf as perf
from src.nand2linux.tools.n2l_donut_check import bounded_positive

MASKS = {'csr.mcounteren': 0x7f, 'csr.scounteren': 2, 'csr.mcountinhibit': 0x7d}
POLICY = {'perf_event_paranoid': 2, 'perf_user_access': 1, 'n2l_coherent': 1}
DRIVER = 'src/nand2linux/dv/pmon/test_counter_integration.py'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pinned_file(path, expected):
    path = Path(path).resolve()
    require(isinstance(expected, str) and re.fullmatch(r'[0-9a-f]{64}', expected), 'invalid SHA256')
    require(path.is_file() and perf.sha256(path) == expected, f'input checksum mismatch: {path}')
    return dict(path=str(path), sha256=expected)


def accepted_inputs(directory, manifest_path, manifest_sha, *, root=ROOT):
    """Verify a caller-pinned manifest, full PASS, capture and exact ELF sources.

    The manifest is a run artifact, not authority to admit runtime source.
    The source closure remains independently derived by perf.check_build.
    """
    directory, root = Path(directory).resolve(), Path(root).resolve()
    pinned = {'capture_manifest': pinned_file(manifest_path, manifest_sha)}
    manifest = json.loads(Path(pinned['capture_manifest']['path']).read_text())
    result = directory / 'result.json'
    pinned['original_full_result'] = pinned_file(result, manifest['receipts']['result.json']['sha256'])
    full = json.loads(result.read_text())
    require(full['passed'] is True and manifest['passed'] is True, 'original full acceptance did not pass')
    require(full['identity']['source_dirty'] is False, 'original source was dirty')
    source = full['identity']['git_sha']
    require(isinstance(source, str) and re.fullmatch(r'[0-9a-f]{40}', source), 'invalid original source')
    require(source == manifest['source'], 'original source/manifest mismatch')
    require(set(full['checks']) == {'startup', 'guest'}, 'missing original acceptance stage')
    require(all(c['returncode'] == 0 and c['result']['passed'] is True for c in full['checks'].values()),
            'original acceptance stage failed')
    guest = full['checks']['guest']['result']
    readings = guest['render_ipc']
    require(len(readings) == 3 and readings[0] == 'N/A' and all(
        isinstance(x, str) and re.fullmatch(r'[0-9]+\.[0-9]{2}', x) and float(x) > 0
        for x in readings[1:]), 'original numeric renderer evidence missing')
    require(guest['policy_values'] == POLICY and guest['counter_policy'] == [MASKS, MASKS],
            'original policy/mask evidence differs')
    require(guest['uart_before'] == guest['uart_after'] == {'rx_drop': 0, 'phy_error': 0},
            'original transport error')
    require(len(guest['uploads']) == 2 and all(u['verified'] is True for u in guest['uploads']),
            'original uploads were not accepted')
    captures = [c for c in guest['captures'] if c['index'] == 241]
    require(len(captures) == 1 and captures[0] == manifest['capture'] and captures[0]['next_command'] == 7,
            'runtime capture provenance mismatch')
    original = directory / 'guest/test'
    require(set(manifest['files']) == {'snap_241.mem', 'snap_241.state', 'snap_241.console'},
            'unexpected runtime capture files')
    for name, entry in manifest['files'].items():
        path = original / name
        pinned[name] = pinned_file(path, entry['sha256'])
        require(path.stat().st_size == entry['bytes'], 'runtime capture size mismatch')
    state = perf_snapshot.parse_state(original / 'snap_241.state')
    require(state['cycle'] == captures[0]['cycle'] and {k: state[k] for k in MASKS} == MASKS,
            'runtime capture state differs')
    require(state['priv'] in (0, 1), 'runtime capture privilege is not restorable')
    require(full['artifacts'] == manifest['artifacts'] and set(full['artifacts']) == {'donut', 'access'},
            'artifact manifest mismatch')
    for name, source_path in [('donut', 'src/nand2linux/sw/demos/donut.c'),
                              ('access', 'src/nand2linux/dv/pmon/counter_access.c')]:
        artifact = full['artifacts'][name]
        pinned['elf_' + name] = pinned_file(artifact['path'], artifact['sha256'])
        require(Path(artifact['path']).resolve().is_relative_to(directory), 'ELF outside accepted run')
        pinned['source_' + name] = pinned_file(root / source_path, artifact['source_sha256'])
    return full, manifest, state, pinned


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--accepted-run', type=Path, required=True)
    parser.add_argument('--capture-manifest', type=Path, required=True)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--build-dir', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--seed', type=int, default=212)
    parser.add_argument('--max-cycles', type=lambda x: bounded_positive(x, 120_000_000), default=120_000_000)
    parser.add_argument('--timeout', type=lambda x: bounded_positive(x, 7200), default=7200)
    args = parser.parse_args(argv)
    out = args.out.resolve()
    if out.exists() or not out.is_relative_to(ROOT / 'workdir') or out == ROOT / 'workdir':
        parser.error('--out must be fresh and below this checkout workdir')
    git = lambda *cmd: subprocess.check_output(['git', *cmd], cwd=ROOT, text=True).strip()
    require(not git('status', '--porcelain'), 'source must be clean')
    # This entrypoint is explicitly in RUNTIME. Never suppress module discovery
    # or use a preflight subprocess to evade the loaded-module identity guard.
    model = perf.check_build(args.build_dir.resolve(), 'n2l_perf_linux')
    full, manifest, state, pinned = accepted_inputs(args.accepted_run, args.capture_manifest, args.manifest_sha256, root=ROOT)
    pinned['driver'] = pinned_file(ROOT / DRIVER, perf.sha256(ROOT / DRIVER))
    pinned['entrypoint'] = pinned_file(Path(__file__), perf.sha256(Path(__file__)))
    out.mkdir(parents=True)
    stub = out / 'snap_241.stub'
    words, _ = perf_snapshot.build_stub(state)
    perf_snapshot.write_records(stub, words)
    pinned['restore_stub'] = pinned_file(stub, perf.sha256(stub))
    original = args.accepted_run.resolve() / 'guest/test'
    provenance = dict(original_source=full['identity']['git_sha'],
        original_result_sha256=pinned['original_full_result']['sha256'],
        integration_source=git('rev-parse', 'HEAD'), integration_tree=git('rev-parse', 'HEAD^{tree}'),
        model=model, capture=manifest['capture'],
        limitation='Separate integration proof; original full-upload acceptance retains its original source.',
        tty_boundary='Capture241 precedes original final policy readback/TTY restore; saved n2l_tty is retained.')
    spec = dict(kind='snapshot', mode='counter-integration', snapshot_mem=str(original / 'snap_241.mem'),
        snapshot_state=str(original / 'snap_241.state'), stub_records=str(stub),
        console_prefix=str(original / 'snap_241.console'), priv=state['priv'], phase=manifest['capture']['phase'],
        next_command=7, commands=7, max_cycles=args.max_cycles,
        limits=dict(max_cycles=args.max_cycles, wall_seconds=args.timeout), original_full_pass=True,
        artifacts=full['artifacts'], provenance=provenance, pinned_inputs=pinned)
    spec_path = out / 'spec.json'
    perf.write_json(spec_path, spec)
    spec_sha256 = perf.sha256(spec_path)
    command = [sys.executable, str(ROOT / 'src/nand2linux/tools/n2l_perf_job.py'),
        '--build-dir', str(args.build_dir.resolve()), '--test-dir', str(out / 'test'),
        '--top', 'n2l_perf_fixture', '--test-module', 'src.nand2linux.dv.pmon.test_counter_integration',
        '--testcase', 'counter_integration', '--seed', str(args.seed),
        '--max-cycles', str(args.max_cycles), '--spec', str(spec_path)]
    with (out / 'launch.log').open('x') as log:
        code, peak = perf.run_group(command, dict(os.environ), log, args.timeout)
    path = out / 'test/counter-integration.json'
    result = json.loads(path.read_text()) if path.exists() else {}
    # Bind the end of the execution to the same source/model and runtime bytes.
    identity_error, spec_sha256_after = None, None
    try:
        spec_sha256_after = perf.sha256(spec_path)
        unchanged = perf.check_build(args.build_dir.resolve(), 'n2l_perf_linux') == model
        unchanged = unchanged and spec_sha256_after == spec_sha256
        unchanged = unchanged and not git('status', '--porcelain') and git('rev-parse', 'HEAD') == provenance['integration_source']
        unchanged = unchanged and all(perf.sha256(v['path']) == v['sha256'] for v in pinned.values())
    except (OSError, ValueError, SystemExit) as exc:
        unchanged, identity_error = False, str(exc)
    passed = code == 0 and result.get('passed') is True and unchanged
    perf.write_json(out / 'result.json', dict(passed=passed, provenance=provenance, limits=spec['limits'],
        command=command, spec_sha256=spec_sha256, spec_sha256_after=spec_sha256_after,
        returncode=code, peak_rss_mib=peak,
        source_inputs_unchanged=unchanged, identity_error=identity_error, result=result))
    print(f'Counter integration {"PASS" if passed else "FAIL"}: {out / "result.json"}')
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
