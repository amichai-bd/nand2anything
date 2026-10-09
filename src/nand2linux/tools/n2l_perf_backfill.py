#!/usr/bin/env python3
"""Retroactive n2l simulation-IPC backfill (issue #401).

Measures one merged commit in a detached worktree with two existing targets:
``n2l_donut_cpu`` (real core, ideal memory) and ``n2l_vipt_ipc`` (cached SoC
over the pin-level SDRAM model). Historical RTL is never changed. For trees
whose ``test_vipt_ipc.py`` predates the ``retired`` field, a DV-only overlay
adds it: the test already appends every retirement to ``records``, so the
overlay writes ``len(records)`` (total) and per-section retirement counts
next to the existing cycle counts.

    n2l_perf_backfill.py measure --sha <sha> --pr <N> --out <dir>
    n2l_perf_backfill.py table <results.json>   # print the markdown table

A run appends/replaces its row in ``<out>/results.json`` (resumable).
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = 'amichai-bd/nand2anything'
VIPT_TEST = Path('src/nand2linux/dv/platform/test_vipt_ipc.py')
OLD_LINE = ("    Path('vipt-ipc.json').write_text(json.dumps(dict(cycles=cycles, "
            "total=by_pc[stop]), indent=2) + '\\n')")
NEW_LINE = ("    index = {}\n"
            "    for position, record in enumerate(records):\n"
            "        index.setdefault(record['pc'], position)\n"
            "    retired = {name: index[table[f'{name}_e']] - index[table[f'{name}_b']] for name in SECTIONS}\n"
            "    Path('vipt-ipc.json').write_text(json.dumps(dict(cycles=cycles, total=by_pc[stop], "
            "retired=retired, total_retired=index[stop] + 1), indent=2) + '\\n')")
PRODUCT_HZ = 25_000_000


def sh(cmd, cwd, log, timeout):
    with open(log, 'a') as handle:
        handle.write(f'$ {" ".join(cmd)}\n')
        handle.flush()
        return subprocess.run(cmd, cwd=cwd, stdout=handle, stderr=subprocess.STDOUT,
                              timeout=timeout).returncode


def overlay(tree: Path) -> str:
    path = tree / VIPT_TEST
    if not path.exists():
        return 'absent'
    text = path.read_text()
    if 'total_retired' in text:
        return 'native'
    if OLD_LINE not in text:
        return 'unpatchable'
    path.write_text(text.replace(OLD_LINE, NEW_LINE))
    return 'overlay'


def measure(args):
    root = Path(args.repo).resolve()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    sha = subprocess.check_output(['git', 'rev-parse', args.sha], cwd=root, text=True).strip()
    tree = root / 'worktrees' / f'perf-{sha[:7]}'
    log = out / f'{sha[:7]}.log'
    row = dict(sha=sha, pr=args.pr, started=time.strftime('%Y-%m-%dT%H:%M:%S%z'))
    t0 = time.monotonic()
    if not tree.exists():
        subprocess.check_call(['git', 'worktree', 'add', '--detach', str(tree), sha], cwd=root)
    try:
        registry = 'src/nand2linux/cfg/targets.json'
        names = json.dumps(json.loads((tree / registry).read_text()))
        row['vipt_test'] = overlay(tree)
        for target, artifact, key in [('n2l_donut_cpu', 'donut-cpu.json', 'donut'),
                                      ('n2l_vipt_ipc', 'vipt-ipc.json', 'vipt')]:
            if f'"{target}"' not in names:
                row[key] = dict(status='n/a', reason=f'{target} not in registry at this commit')
                continue
            t = time.monotonic()
            code = sh([sys.executable, 'tools/build/build.py', '--registry', registry, 'test', target],
                      tree, log, args.timeout)
            result = dict(status='pass' if code == 0 else f'fail({code})',
                          wall_s=round(time.monotonic() - t, 1))
            found = list((tree / 'workdir').rglob(artifact))
            if code == 0 and found:
                result['data'] = json.loads(found[0].read_text())
            row[key] = result
    finally:
        row['wall_s'] = round(time.monotonic() - t0, 1)
        results = out / 'results.json'
        rows = json.loads(results.read_text()) if results.exists() else []
        rows = [r for r in rows if r['sha'] != sha] + [row]
        results.write_text(json.dumps(rows, indent=1) + '\n')
        if not args.keep:
            subprocess.call(['git', 'worktree', 'remove', '--force', str(tree)], cwd=root)
    print(json.dumps({k: row[k] for k in ('sha', 'pr', 'wall_s')}))


def summarize(row):
    """Flatten one results row into the published fields (None when absent)."""
    flat = dict(sha=row['sha'][:7], pr=row['pr'])
    donut = row.get('donut', {}).get('data') or []
    for item in donut:
        flat[f'donut_{item["name"]}_cycles'] = item['cycles']
        flat[f'donut_{item["name"]}_retired'] = item['retired']
        flat[f'donut_{item["name"]}_ipc'] = round(item['retired'] / item['cycles'], 4)
    vipt = row.get('vipt', {}).get('data')
    if vipt:
        flat['vipt_total_cycles'] = vipt['total']
        flat['vipt_retired'] = vipt.get('total_retired')
        if vipt.get('total_retired'):
            flat['vipt_ipc'] = round(vipt['total_retired'] / vipt['total'], 4)
        flat['vipt_sections'] = vipt['cycles']
    return flat


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest='cmd', required=True)
    m = sub.add_parser('measure')
    m.add_argument('--sha', required=True)
    m.add_argument('--pr', type=int, required=True)
    m.add_argument('--out', default='workdir/perf-history')
    m.add_argument('--repo', default='.')
    m.add_argument('--timeout', type=int, default=1800)
    m.add_argument('--keep', action='store_true')
    s = sub.add_parser('summarize')
    s.add_argument('results')
    args = parser.parse_args()
    if args.cmd == 'measure':
        measure(args)
    else:
        rows = json.loads(Path(args.results).read_text())
        print(json.dumps([summarize(r) for r in rows], indent=1))


if __name__ == '__main__':
    main()
