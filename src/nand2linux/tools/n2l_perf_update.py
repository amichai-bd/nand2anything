#!/usr/bin/env python3
"""n2l frozen-suite performance history: add a commit, regenerate the page and dashboard.

Owner document: wiki/src/nand2linux/perf-history.md ("How to add a new commit").

  add --pr N [--category C ...]   measure the merge commit of merged PR N in a
                                  detached worktree, append/replace its row in
                                  perf-history.json, then rebuild
  fpga --pr N [--sha S]           fit the merge commit of merged PR N on the
                                  DE2-115 (n2l_fpga_history.py), store the row's
                                  fpga section, then rebuild
  rebuild                         regenerate the perf-history.md tables and the
                                  Pages dashboard from perf-history.json only
  dashboard --standalone OUT      write one self-contained (plotly inlined)
                                  dashboard HTML for offline use

The JSON is the single source. perf-history.md tables live between
``<!-- gen:NAME -->`` markers and are rewritten; prose outside them is kept.
The Pages dashboard (docs/n2l-perf/index.html) loads a pinned plotly.js from
the plot.ly CDN with Subresource Integrity, so no 4.8 MB blob is committed.
"""
import argparse
import html
import json
import math
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REPO = 'amichai-bd/nand2anything'
JSON_PATH = ROOT / 'wiki/src/nand2linux/perf-history.json'
MD_PATH = ROOT / 'wiki/src/nand2linux/perf-history.md'
RECORDS = ROOT / 'wiki/perf-history/n2l/records'
TEMPLATE = Path(__file__).resolve().parent / 'n2l_perf_dashboard.html'
PAGES = ROOT / 'docs/n2l-perf/index.html'
PLOTLY_VERSION = '4.1.1'
PLOTLY_SRI = 'sha384-AFNp2MtSm5/oZbEs/J19F/Ah57MEiVsoed8nE3fq2Wnccdl1u/EkyJ9XKKU8rt7+'
PLOTLY_URL = f'https://cdn.plot.ly/plotly-{PLOTLY_VERSION}.min.js'
CATEGORIES = ('Branch/fetch', 'I-cache', 'D-cache', 'TLB/MMU', 'SDRAM/memory', 'Platform', 'Other')
KERNELS = ('alu_ind', 'alu_dep', 'load0', 'load1', 'load3', 'taken', 'untaken', 'direct', 'indirect',
           'multiply', 'divide', 'remain_op', 'alternating')
ARTIFACTS = {'n2l_cpu_profile': 'cpu-profile.json', 'n2l_donut_cpu': 'donut-cpu.json',
             'n2l_donut_soc': 'donut-soc.json', 'n2l_store_miss_soc': 'store-miss-soc.json',
             'n2l_vipt_ipc': 'vipt-ipc.json'}
WORKLOADS = ('kernels', 'donut_ideal', 'donut_soc', 'store_miss', 'vipt')


# ---------------------------------------------------------------- measuring
def git(*args, cwd=ROOT):
    return subprocess.check_output(['git', *args], cwd=cwd, text=True).strip()


def pr_info(pr):
    out = subprocess.check_output(['gh', 'pr', 'view', str(pr), '--repo', REPO, '--json',
                                   'title,mergeCommit,state'], text=True)
    data = json.loads(out)
    if data['state'] != 'MERGED':
        raise SystemExit(f'PR #{pr} is {data["state"]}; only merged PRs are recorded')
    return data['mergeCommit']['oid'], data['title']


def measure(sha, log):
    """Run the frozen suite with the tree's own registry at ``sha``; return raw results."""
    tree = ROOT / 'worktrees' / f'perf-{sha[:7]}'
    if not tree.exists():
        subprocess.check_call(['git', 'worktree', 'add', '-q', '--detach', str(tree), sha], cwd=ROOT)
    raw = {}
    try:
        targets = json.loads((tree / 'src/nand2linux/cfg/targets.json').read_text())['targets']
        for name, artifact in ARTIFACTS.items():
            if name not in targets:
                raw[name] = {'status': 'n/a', 'reason': 'no such target at this commit'}
                continue
            start = time.monotonic()
            with open(log, 'a') as handle:
                code = subprocess.run([sys.executable, 'tools/build/build.py', '--registry',
                                       'src/nand2linux/cfg/targets.json', 'test', name], cwd=tree,
                                      stdout=handle, stderr=subprocess.STDOUT, timeout=2400).returncode
            res = {'status': 'pass' if code == 0 else f'fail({code})',
                   'wall_s': round(time.monotonic() - start, 1)}
            found = list((tree / 'workdir/cocotb' / name).rglob(artifact))
            if found:
                res['data'] = json.loads(found[0].read_text())
            raw[name] = res
            print(f'{name}: {res["status"]} in {res["wall_s"]} s', flush=True)
    finally:
        subprocess.call(['git', 'worktree', 'remove', '--force', str(tree)], cwd=ROOT)
    return raw


def _ok(raw, name):
    entry = raw.get(name, {})
    return entry.get('data') if entry.get('status') == 'pass' else None


def _why(raw, name):
    entry = raw.get(name, {})
    return entry.get('reason') or entry.get('status', 'not run')


def make_row(raw, *, sha, pr, date, change, categories, fast_record=None):
    """Convert raw suite artifacts into one perf-history.json row (schema 3)."""
    row = dict(date=date, sha=sha, pr=pr, change=change, categories=list(categories), overlay=None)
    cp = _ok(raw, 'n2l_cpu_profile')
    if cp:
        by = {(x['kernel'], x['n']): x for x in cp['results']}
        k = {n: round((by[(n, 7)]['instret_observed'] - by[(n, 1)]['instret_observed']) /
                      (by[(n, 7)]['cycles'] - by[(n, 1)]['cycles']), 4) for n in KERNELS}
        row['kernels'] = dict(ipc=k, geomean=round(math.exp(sum(map(math.log, k.values())) / len(k)), 4))
    else:
        row['kernels'] = dict(na=_why(raw, 'n2l_cpu_profile'))
    dc = _ok(raw, 'n2l_donut_cpu')
    if dc:
        b = next(x for x in dc if x['name'] == 'baseline')
        row['donut_ideal'] = dict(cycles=b['cycles'], retired=b['retired'], ipc=round(b['retired'] / b['cycles'], 4))
    else:
        row['donut_ideal'] = dict(na=_why(raw, 'n2l_donut_cpu'))
    ds = _ok(raw, 'n2l_donut_soc')
    if ds:
        cold, warm = ds['passes'][0], ds['passes'][-1]
        row['donut_soc'] = dict(cold_cycles=cold['cycles'], warm_cycles=warm['cycles'], retired=warm['retired'],
                                warm_ipc=round(warm['ipc'], 4), warm_ms_25=round(warm['cycles'] / 25e3, 2),
                                fps_25=round(25e6 / warm['cycles'], 2), fps_12m5=round(12.5e6 / warm['cycles'], 2))
    else:
        row['donut_soc'] = dict(na=_why(raw, 'n2l_donut_soc'))
    sm = _ok(raw, 'n2l_store_miss_soc')
    if sm:
        res = sm['results']
        row['store_miss'] = dict(ipc={x['kernel']: round(x['ipc'], 4) for x in res},
                                 cycles=sum(x['cycles'] for x in res), retired=sum(x['retired'] for x in res))
        row['store_miss']['ipc_total'] = round(row['store_miss']['retired'] / row['store_miss']['cycles'], 4)
    else:
        row['store_miss'] = dict(na=_why(raw, 'n2l_store_miss_soc'))
    v = _ok(raw, 'n2l_vipt_ipc')
    row['vipt'] = (dict(cycles=v['total'], retired=v['total_retired'], ipc=round(v['total_retired'] / v['total'], 4))
                   if v and v.get('total_retired') else dict(na=_why(raw, 'n2l_vipt_ipc')))
    row['fast_record'] = fast_record
    return row


def fast_record(pr, records=RECORDS):
    for path in sorted(records.glob(f'*-pr{pr:04d}.json')):
        data = json.loads(path.read_text())
        tiers = data.get('tiers') or []
        return dict(file=path.name,
                    fast_ipc=tiers[0]['head']['metrics']['weighted']['ipc'] if tiers else None,
                    board_fps=(data.get('board') or {}).get('donut_fps'))
    return None


# ---------------------------------------------------------------- rendering
def _pr(pr):
    return f'[#{pr}](https://github.com/{REPO}/pull/{pr})'


def _sha(sha):
    return f'[`{sha[:7]}`](https://github.com/{REPO}/commit/{sha})'


def _g(d, key):
    return str(d[key]) if key in d else 'n/a'


def _delta(cur, prev):
    return f'{(cur - prev) / prev * 100:+.1f}%' if isinstance(cur, float) and isinstance(prev, float) else ''


def _fast(fr, field):
    return '-' if fr[field] is None else str(fr[field])


def tables(rows):
    """Return {marker: markdown block} for every generated section of perf-history.md."""
    summ = ['| Date | Merge | PR | Change | Core IPC (geomean) | Δ | Donut IPC, ideal mem | Donut IPC, cached SoC (warm) | Δ '
            '| Donut slice FPS @25 MHz | @12.5 MHz | Store-miss SoC IPC | VIPT IPC | Boot IPC (Fast) |',
            '| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |']
    prev_g = prev_s = None
    for e in rows:
        kg, sw, fr = e['kernels'].get('geomean'), e['donut_soc'].get('warm_ipc'), e['fast_record']
        boot = f'[{_fast(fr, "fast_ipc")}](../../perf-history/n2l/records/{fr["file"]})' if fr else '-'
        summ.append(f"| {e['date']} | {_sha(e['sha'])} | {_pr(e['pr'])} | {e['change']} | {kg or 'n/a'} | {_delta(kg, prev_g)} | "
                    f"{_g(e['donut_ideal'], 'ipc')} | {sw or 'n/a'} | {_delta(sw, prev_s)} | {_g(e['donut_soc'], 'fps_25')} | "
                    f"{_g(e['donut_soc'], 'fps_12m5')} | {_g(e['store_miss'], 'ipc_total')} | {_g(e['vipt'], 'ipc')} | {boot} |")
        prev_g, prev_s = kg or prev_g, sw or prev_s
    kern = ['| PR | ' + ' | '.join(KERNELS) + ' | geomean |', '| --- |' + ' ---: |' * (len(KERNELS) + 1)]
    kern += [f"| {_pr(e['pr'])} | " + ' | '.join(str(e['kernels']['ipc'][k]) if 'ipc' in e['kernels'] else 'n/a'
                                                 for k in KERNELS) + f" | {e['kernels'].get('geomean', 'n/a')} |" for e in rows]
    donut = ['| PR | Ideal cycles | Ideal IPC | Cached SoC cold cycles | Warm cycles | Warm IPC | Warm ms @25 MHz '
             '| Slice FPS @25 MHz | Slice FPS @12.5 MHz |', '| --- |' + ' ---: |' * 8]
    donut += [f"| {_pr(e['pr'])} | {_g(e['donut_ideal'], 'cycles')} | {_g(e['donut_ideal'], 'ipc')} | "
              + ' | '.join(_g(e['donut_soc'], k) for k in ('cold_cycles', 'warm_cycles', 'warm_ipc', 'warm_ms_25', 'fps_25', 'fps_12m5'))
              + ' |' for e in rows]
    smk = list(next((e['store_miss']['ipc'] for e in rows if 'ipc' in e['store_miss']), {}))
    store = ['| PR | ' + ' | '.join(smk) + ' | total IPC |', '| --- |' + ' ---: |' * (len(smk) + 1)]
    store += [f"| {_pr(e['pr'])} | " + ' | '.join(str(e['store_miss']['ipc'].get(k)) if 'ipc' in e['store_miss'] else 'n/a'
                                                  for k in smk) + f" | {_g(e['store_miss'], 'ipc_total')} |" for e in rows]
    vipt = ['| PR | Cycles | Retired | IPC |', '| --- | ---: | ---: | ---: |']
    vipt += [f"| {_pr(e['pr'])} | {_g(e['vipt'], 'cycles')} | {_g(e['vipt'], 'retired')} | {_g(e['vipt'], 'ipc')} |" for e in rows]
    fast = ['| PR | Record | Fast weighted IPC | Board donut FPS |', '| --- | --- | ---: | ---: |']
    fast += [f"| {_pr(e['pr'])} | [{e['fast_record']['file']}](../../perf-history/n2l/records/{e['fast_record']['file']}) | "
             f"{_fast(e['fast_record'], 'fast_ipc')} | {_fast(e['fast_record'], 'board_fps')} |" for e in rows if e['fast_record']]
    na = sorted({f"- {_pr(e['pr'])} {w}: {e[w]['na']}" for e in rows for w in WORKLOADS if 'na' in e[w]}
                | {f"- {_pr(e['pr'])} fpga: {e['fpga']['na']}" for e in rows if 'na' in (e.get('fpga') or {})}) or ['- None.']
    return dict(SUMMARY=summ, KERNELS=kern, DONUT=donut, STOREMISS=store, VIPT=vipt, FAST=fast, NA=na,
                **fpga_tables(rows))


def _ns(value):
    return 'n/a' if value is None else f'{value:.3f}'


def _use(util, key):
    u = util.get(key)
    if not u:
        return 'n/a'
    return f"{u['used']:,}" + (f" ({u['pct']:g}%)" if u.get('pct') is not None else '')


def fpga_tables(rows):
    """FPGA (DE2-115) blocks: summary, per-clock slack and Fmax, worst setup paths."""
    fit = [e for e in rows if 'utilization' in (e.get('fpga') or {})]
    summ = ['| PR | Fitted | LE | Registers | M9K | Memory bits | Mult 9-bit | PLLs | Setup Slow 85C | Slow 0C | Fast 0C '
            '| Hold (min) | Errors / warnings / critical | Unconstrained | Compile |',
            '| --- | --- |' + ' ---: |' * 13]
    for e in fit:
        f, u, w = e['fpga'], e['fpga']['utilization'], e['fpga']['timing']['worst']
        h = f['health']
        unc = sum(v['setup'] for v in h.get('unconstrained', {}).values() if v.get('setup') is not None)
        summ.append(f"| {_pr(e['pr'])} | {_sha(f['measured'])} | {_use(u, 'le')} | {_use(u, 'registers')} | {_use(u, 'm9k')} | "
                    f"{_use(u, 'memory_bits')} | {_use(u, 'multipliers')} | {_use(u, 'plls')} | "
                    + ' | '.join(_ns(w['by_corner'][c]['setup']) for c in ('slow_1200mv_85c', 'slow_1200mv_0c', 'fast_1200mv_0c'))
                    + f" | {_ns(w['hold_ns'])} | {h['errors']} / {h['warnings']} / {h['critical_warnings']} | {unc} | "
                    f"{round(h['compile_s'] / 60)} min |")
    if not fit:
        summ.append('| - | not yet measured |' + ' |' * 13)
    clocks = ['| PR | Clock | Setup Slow 85C | Slow 0C | Fast 0C | Hold Slow 85C | Slow 0C | Fast 0C | Fmax Slow 85C (MHz) |',
              '| --- | --- |' + ' ---: |' * 7]
    for e in fit:
        corners = e['fpga']['timing']['corners']
        names = sorted({c for cor in corners.values() for k in ('setup', 'hold') for c in cor[k]})
        for name in names:
            cell = lambda c, k: _ns(corners[c][k].get(name, {}).get('slack'))
            fmax = corners['slow_1200mv_85c']['fmax_mhz'].get(name)
            clocks.append(f"| {_pr(e['pr'])} | {_code(name)} | "
                          + ' | '.join(cell(c, 'setup') for c in ('slow_1200mv_85c', 'slow_1200mv_0c', 'fast_1200mv_0c')) + ' | '
                          + ' | '.join(cell(c, 'hold') for c in ('slow_1200mv_85c', 'slow_1200mv_0c', 'fast_1200mv_0c'))
                          + f" | {fmax if fmax is not None else 'n/a'} |")
    if not fit:
        clocks.append('| - | not yet measured |' + ' |' * 7)
    paths = ['| PR | Clock | Slack (ns) | Levels | Data delay (ns) | From | To |', '| --- | --- | ---: | ---: | ---: | --- | --- |']
    for e in fit:
        for p in sorted(e['fpga']['worst_paths'], key=lambda p: p['slack']):
            paths.append(f"| {_pr(e['pr'])} | {_code(p['to_clock'])} | {p['slack']:.3f} | {p['levels']} | {p['data_delay']:.3f} | "
                         f"`{_short(p['from'])}` | `{_short(p['to'])}` |")
    if not fit:
        paths.append('| - | not yet measured |' + ' |' * 5)
    return dict(FPGA=summ, FPGACLOCKS=clocks, FPGAPATHS=paths)


def _code(text):
    """A code span for a table cell; GFM splits cells on '|' even inside code."""
    return '`' + text.replace('|', '\\|') + '`'


def _short(node, keep=72):
    """A register name trimmed from the left so the owning leaf stays visible."""
    node = node.replace('|', '/')
    return node if len(node) <= keep else '...' + node[-keep:]


def render_markdown(text, rows):
    for name, lines in tables(rows).items():
        pattern = re.compile(rf'(<!-- gen:{name} -->\n).*?(\n<!-- /gen:{name} -->)', re.S)
        if not pattern.search(text):
            raise SystemExit(f'perf-history.md is missing the gen:{name} markers')
        text = pattern.sub(lambda m: m.group(1) + '\n'.join(lines) + m.group(2), text)
    return text


def dashboard_html(rows, standalone=False, template=TEMPLATE):
    for r in rows:
        bad = set(r.get('categories') or []) - set(CATEGORIES)
        if bad or not r.get('categories'):
            raise SystemExit(f'PR #{r["pr"]}: categories must be a non-empty subset of {CATEGORIES}')
    data = [dict(r, cats=r['categories']) for r in rows]
    if standalone:
        import plotly  # pip plotly bundles the same pinned plotly.js build
        js = (Path(plotly.__file__).parent / 'package_data/plotly.min.js').read_text()
        if f'plotly.js v{PLOTLY_VERSION}' not in js[:300]:
            raise SystemExit(f'pip plotly does not bundle plotly.js {PLOTLY_VERSION}')
        tag = f'<script>{js}</script>'
    else:
        tag = (f'<script src="{PLOTLY_URL}" integrity="{PLOTLY_SRI}" crossorigin="anonymous"></script>')
    payload = json.dumps(data, separators=(',', ':')).replace('</', '<\\/')
    out = template.read_text()
    assert '<!--PLOTLY-->' in out and '/*DATA*/' in out
    return out.replace('<!--PLOTLY-->', tag).replace('/*DATA*/', payload)


def rebuild(json_path=JSON_PATH, md_path=MD_PATH, pages=PAGES):
    rows = json.loads(json_path.read_text())['rows']
    md_path.write_text(render_markdown(md_path.read_text(), rows))
    pages.parent.mkdir(parents=True, exist_ok=True)
    pages.write_text(dashboard_html(rows))
    print(f'rebuilt {md_path.relative_to(ROOT)} and {pages.relative_to(ROOT)} ({len(rows)} rows)')


def add(pr, sha=None, change=None, categories=None, log_dir=ROOT / 'workdir/perf-history'):
    merge, title = pr_info(pr)
    sha = git('rev-parse', sha or merge)
    doc = json.loads(JSON_PATH.read_text())
    old = next((r for r in doc['rows'] if r['pr'] == pr), None)
    categories = categories or (old or {}).get('categories')
    if not categories:
        raise SystemExit(f'--category is required for a new row; choose from {", ".join(CATEGORIES)}')
    log_dir.mkdir(parents=True, exist_ok=True)
    raw = measure(sha, log_dir / f'suite-{sha[:7]}.log')
    row = make_row(raw, sha=sha, pr=pr, date=git('show', '-s', '--format=%cs', sha),
                   change=change or (old or {}).get('change') or title, categories=categories,
                   fast_record=fast_record(pr))
    # Re-measuring keeps the row's place; a new merge is appended (merge order).
    rows = [row if r['pr'] == pr else r for r in doc['rows']] + ([] if old else [row])
    doc['rows'] = rows
    JSON_PATH.write_text(json.dumps(doc, indent=1) + '\n')
    rebuild()
    failed = [n for n, v in raw.items() if v['status'] not in ('pass', 'n/a')]
    if failed:
        print(f'WARNING: failed workloads recorded as n/a: {failed}; see {log_dir}', file=sys.stderr)
    return row


def fpga(pr, sha=None, result=None, log_dir=ROOT / 'workdir/fpga-history'):
    """Fit the merge commit of an existing row (or take a finished ``result``
    JSON from a parallel run of the same commit) and store its fpga section."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import n2l_fpga_history
    doc = json.loads(JSON_PATH.read_text())
    row = next((r for r in doc['rows'] if r['pr'] == pr), None)
    if row is None:
        raise SystemExit(f'PR #{pr} has no perf-history row; add it first')
    sha = git('rev-parse', sha or row['sha'])
    if result:
        section = json.loads(Path(result).read_text())
        if section.get('measured') != sha:
            raise SystemExit(f'{result} measured {section.get("measured")}, not {sha}')
    else:
        section = n2l_fpga_history.measure(sha, log_dir)
    row['fpga'] = section
    JSON_PATH.write_text(json.dumps(doc, indent=1) + '\n')
    rebuild()
    if 'na' in row['fpga']:
        print(f"WARNING: #{pr} fpga recorded as n/a: {row['fpga']['na']}; see {log_dir}", file=sys.stderr)
    return row['fpga']


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('add', help='measure merged PR N and append it')
    a.add_argument('--pr', type=int, required=True)
    a.add_argument('--sha', help='override the measured commit (default: the PR merge commit)')
    a.add_argument('--change', help='short change text (default: PR title)')
    a.add_argument('--category', action='append', choices=CATEGORIES, help='repeatable')
    f = sub.add_parser('fpga', help="fit an existing row's merge commit on the DE2-115 and store it")
    f.add_argument('--pr', type=int, required=True)
    f.add_argument('--sha', help="override the fitted commit (default: the row's merge commit)")
    f.add_argument('--result', help='store this finished n2l_fpga_history JSON instead of fitting')
    sub.add_parser('rebuild', help='regenerate perf-history.md tables and docs/n2l-perf/ only')
    d = sub.add_parser('dashboard', help='write a self-contained offline dashboard')
    d.add_argument('--standalone', type=Path, required=True)
    args = p.parse_args(argv)
    if args.cmd == 'add':
        add(args.pr, args.sha, args.change, args.category)
    elif args.cmd == 'fpga':
        fpga(args.pr, args.sha, args.result)
    elif args.cmd == 'rebuild':
        rebuild()
    else:
        rows = json.loads(JSON_PATH.read_text())['rows']
        args.standalone.write_text(dashboard_html(rows, standalone=True))
        print(args.standalone)


if __name__ == '__main__':
    main()
