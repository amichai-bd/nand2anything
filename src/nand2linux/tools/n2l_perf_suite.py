#!/usr/bin/env python3
"""Uniform n2l perf suite on a historical core via a DV overlay (#407).

Usage: n2l_perf_suite.py --sha S --pr N [--only T..] [--keep]. Detached worktree worktrees/perf-<sha7>; copies the
frozen harness (all DV Python/C/asm/ld from the pinned overlay commit, plus
cpu_benchmark.c, plus perf_suite/donut_soc_overlay.py as test_donut_soc.py) over the tree, never touching .sv/.v
or RTL; writes a temp registry with the five targets using the tree's own RTL
and fixture source lists; runs them; appends to results2.json.
"""
import argparse, json, shutil, subprocess, sys, time
from pathlib import Path

R = Path(subprocess.check_output(['git', 'rev-parse', '--show-toplevel'], text=True).strip())
if (R / '.git').is_file():  # run from a worktree: measure from the main checkout's worktrees/
    R = Path(subprocess.check_output(['git', 'rev-parse', '--git-common-dir'], text=True).strip()).resolve().parent
OUT = R / 'workdir/perf-history'
OVL = R / 'worktrees/overlay-main'   # detached worktree at the pinned overlay commit
DONUT_SOC = Path(__file__).resolve().parent / 'perf_suite/donut_soc_overlay.py'
EXT = ('.py', '.c', '.S', '.ld', '.h')
ART = dict(n2l_cpu_profile='cpu-profile.json', n2l_donut_cpu='donut-cpu.json', n2l_vipt_ipc='vipt-ipc.json',
           n2l_store_miss_soc='store-miss-soc.json', n2l_donut_soc='donut-soc.json')


def overlay(tree):
    n = 0
    for sub in ('src/nand2linux/dv', 'src/nand2doom/dv'):
        for f in (OVL / sub).rglob('*'):
            if f.is_file() and f.suffix in EXT:
                d = tree / f.relative_to(OVL); d.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(f, d); n += 1
    for rel in ('src/nand2linux/sw/demos/cpu_benchmark.c',):
        shutil.copy2(OVL / rel, tree / rel)
    sm = tree / 'src/nand2linux/dv/performance/test_store_miss_soc.py'
    fx = tree / 'src/nand2linux/dv/platform/n2l_halt_fixture.sv'
    if fx.exists() and 'perf_events' not in fx.read_text():
        # Pre-#176 fixtures have no perf_events port; the event counters are
        # diagnostics only (not published), so they read as zero there.
        s = sm.read_text(); old = 'observe(self.events, int(d.perf_events.value))'
        assert old in s; sm.write_text(s.replace(old, 'observe(self.events, 0)'))
    shutil.copy2(DONUT_SOC, tree / 'src/nand2linux/dv/performance/test_donut_soc.py')
    return n


def registry(tree):
    main = json.loads((OVL / 'src/nand2linux/cfg/targets.json').read_text())['targets']
    reg = json.loads((tree / 'src/nand2linux/cfg/targets.json').read_text())
    t = reg['targets']
    soc = next((v for k, v in t.items() if k == 'n2l_vipt_ipc'), None) or \
        next((v for v in t.values() if v.get('top') == 'n2l_halt_fixture'), None)
    soc_text = (tree / 'src/nand2linux/rtl/other/n2l_soc.sv').read_text() if (tree / 'src/nand2linux/rtl/other/n2l_soc.sv').exists() else ''
    keep = set()
    for name in ('n2l_cpu_profile', 'n2l_donut_cpu', 'n2l_vipt_ipc'):
        if name in t:
            e = dict(main[name]); e['sources'] = t[name]['sources']; t[name] = e; keep.add(name)
    if soc:
        e = dict(main['n2l_store_miss_soc']); e['sources'] = soc['sources']
        e['parameters'] = {k: v for k, v in e.get('parameters', {}).items() if k in soc_text}
        if not e['parameters']: e.pop('parameters')
        t['n2l_store_miss_soc'] = e
        d = dict(e); d.update(description='frozen donut slice x3 on cached SoC (#407 overlay)',
                              test_module='src.nand2linux.dv.performance.test_donut_soc', testcase='donut_soc',
                              max_cycles=20000000, timeout_seconds=1800, default_seed=1)
        d.pop('parameters', None)
        t['n2l_donut_soc'] = d
        keep |= {'n2l_store_miss_soc', 'n2l_donut_soc'}
    path = tree / 'workdir/perf-suite-targets.json'
    path.parent.mkdir(exist_ok=True)
    # keep only the suite plus anything they reference by name
    reg['targets'] = {k: v for k, v in t.items() if k in keep}
    path.write_text(json.dumps(reg, indent=1))
    return path, sorted(keep)


def main():
    p = argparse.ArgumentParser(); p.add_argument('--sha'); p.add_argument('--pr', type=int)
    p.add_argument('--only', nargs='*'); p.add_argument('--keep', action='store_true'); a = p.parse_args()
    sha = subprocess.check_output(['git', 'rev-parse', a.sha], cwd=R, text=True).strip()
    tree = R / 'worktrees' / f'perf-{sha[:7]}'; log = OUT / f'suite-{sha[:7]}.log'
    if not tree.exists():
        subprocess.check_call(['git', 'worktree', 'add', '-q', '--detach', str(tree), sha], cwd=R)
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=tree, text=True).strip()
    assert head == sha, (head, sha)
    row = dict(sha=sha, pr=a.pr, worktree_head=head, overlay=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=OVL, text=True).strip())
    t0 = time.monotonic()
    try:
        row['overlay_files'] = overlay(tree)
        reg, names = registry(tree)
        for name in ART:
            if a.only and name not in a.only: continue
            if name not in names:
                row[name] = dict(status='n/a', reason='no such target/fixture at this commit'); continue
            t = time.monotonic()
            with open(log, 'a') as h:
                code = subprocess.run([sys.executable, 'tools/build/build.py', '--registry', str(reg), 'test', name],
                                      cwd=tree, stdout=h, stderr=subprocess.STDOUT, timeout=2400).returncode
            res = dict(status='pass' if code == 0 else f'fail({code})', wall_s=round(time.monotonic() - t, 1))
            f = list((tree / 'workdir/cocotb' / name).rglob(ART[name]))
            if f: res['data'] = json.loads(f[0].read_text())
            row[name] = res
    finally:
        row['wall_s'] = round(time.monotonic() - t0, 1)
        rf = OUT / 'results2.json'
        rows = json.loads(rf.read_text()) if rf.exists() else []
        old = next((r for r in rows if r['sha'] == sha), {})
        merged = {**old, **row}
        rows = [r for r in rows if r['sha'] != sha] + [merged]
        rf.write_text(json.dumps(rows, indent=1) + '\n')
        if not a.keep:
            subprocess.call(['git', 'worktree', 'remove', '--force', str(tree)], cwd=R)
    print(json.dumps({k: (v.get('status') if isinstance(v, dict) else v) for k, v in row.items() if k != 'overlay_files'}))


if __name__ == '__main__':
    main()
