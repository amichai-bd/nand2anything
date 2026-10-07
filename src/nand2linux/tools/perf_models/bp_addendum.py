#!/usr/bin/env python3
"""#308 Gate 1 addendum model: BTB clear policies, load-use exposure, and the
#306 option-A / early same-page lookup knobs for the F+D hybrid (no static
branch rule). Reuses bpmodel.py's trace reader, classifier and predictor.
Study tool, not product code: wiki/src/nand2linux/perf/studies/308.md.

Per taken transfer, today's retire gap (target retire - transfer retire)
identifies a target that missed the fetch buffer and hit the I-cache
(gap 5-7: issue + Q2 extra cycles). Knobs on those transfers:
  none: 2 extra cycles; A (#306, hit answers at Q2): 1; early (correctly
  predicted, same 4 KiB page, lookup issued at the prediction): 1;
  A + early: 0.
Exposure: a 0-bubble (fetch-stage) prediction puts the target in Q102 while
the instruction before the transfer is in Q104; if that instruction is a load
whose rd the target reads, the target now pays 1 load-use cycle that the
2 redirect bubbles used to hide.
"""
import collections
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import bpmodel as bm  # noqa: E402


def uses(insn):
    """(rs1, rs2) the instruction reads; 0 when it reads none."""
    op = insn & 0x7F
    rs1, rs2 = (insn >> 15) & 31, (insn >> 20) & 31
    if op in (0x37, 0x17, 0x6F):          # lui, auipc, jal
        return 0, 0
    if op in (0x03, 0x13, 0x67, 0x0F):     # load, op-imm, jalr, fence
        return rs1, 0
    if op == 0x73:                          # system: csr reg forms read rs1
        return (rs1 if ((insn >> 12) & 7) in (1, 2, 3) else 0), 0
    return rs1, rs2                         # branch, store, op, amo


def clear_kind(insn):
    op, f3 = insn & 0x7F, (insn >> 12) & 7
    if op == 0x0F and f3 == 1:
        return 'fencei'
    if op == 0x73 and f3 == 0 and (insn >> 25) == 0x09:
        return 'sfence'
    if op == 0x73 and f3 not in (0, 4) and (insn >> 20) == 0x180:
        return 'satp'
    return None


POLICIES = {'never': (), 'fencei': ('fencei',), 'all': ('fencei', 'sfence', 'satp')}


def run_window(path, configs):
    """configs: list of (name, btb_n, policy). Returns per-config tallies and window counts."""
    sch = {name: bm.Scheme(name, 'FD', n, 8, 2, 'nobr') for name, n, _ in configs}
    pol = {name: POLICIES[p] for name, _, p in configs}
    t = {name: collections.Counter() for name, _, _ in configs}
    w = collections.Counter()
    prev = prev2 = None
    for rec in bm.records(path):
        cyc, pc, insn, trap, phase = rec
        if prev is not None:
            pcyc, ppc, pinsn, ptrap, pphase = prev
            measured = pphase != 15
            kind = bm.classify(pinsn) if not ptrap else None
            if kind:
                taken = pc != ((ppc + 4) & 0xFFFFFFFF)
                gap = cyc - pcyc
                same = (pc >> 12) == (ppc >> 12)
                exp_load = False
                if prev2 is not None and not prev2[3] and (prev2[2] & 0x7F) == 0x03:
                    rd = (prev2[2] >> 7) & 31
                    exp_load = rd != 0 and rd in uses(insn)
                if measured and taken:
                    w['taken'] += 1
                    w['bufmiss_hit'] += gap in (5, 6, 7)
                for name, s in sch.items():
                    s.resolve(ppc, pinsn, kind, taken, pc, False)
                    if not measured:
                        continue
                    c = s.last_cost
                    tt = t[name]
                    tt['cost'] += c
                    if taken and c == 0 and exp_load:
                        tt['exposed'] += 1
                    if taken and gap in (5, 6, 7):
                        good = c < 2
                        tt['A'] += 1                       # A saves the Q2 cycle always
                        if good and same:
                            tt['early'] += 1               # early saves the issue cycle
                            tt['A_early'] += 2
                        else:
                            tt['A_early'] += 1
            ck = clear_kind(pinsn) if not ptrap else None
            if ck:
                if measured:
                    w[ck] += 1
                for name, s in sch.items():
                    if ck in pol[name]:
                        s.btb.t.clear()
            if trap:
                for s in sch.values():
                    s.trap(True)
            if measured:
                w['instret'] += 1
        prev2, prev = prev, rec
    return t, w


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if '-h' in sys.argv or '--help' in sys.argv or len(args) != 1:
        print(__doc__)
        print('usage: bp_addendum.py <traced n2l_perf.py Fast run dir>')
        sys.exit(0 if ('-h' in sys.argv or '--help' in sys.argv) else 2)
    run = pathlib.Path(args[0])
    configs = []
    for n in (32, 64):
        for p in POLICIES:
            configs.append((f'F+D BTB{n} clear={p}', n, p))
    # "no BTB" reference: BTB of 0 entries, decode fallback only
    configs.append(('D fallback only (no BTB)', 0, 'never'))
    per = collections.defaultdict(lambda: {'t': collections.defaultdict(collections.Counter),
                                           'w': collections.Counter()})
    for f in sorted(run.glob('jobs/*/test/retire.bin')):
        phase = re.match(r'fast-(.+)-s\d+', f.parent.parent.name).group(1)
        t, w = run_window(f, configs)
        for k, v in t.items():
            per[phase]['t'][k].update(v)
        per[phase]['w'].update(w)
        for line in (f.parent / 'perf_counters.txt').read_text().splitlines():
            q = line.split()
            if q[0] == 'C' and q[2] != '15' and q[1].startswith('cpi.CPI_'):
                per[phase]['w']['cyc'] += int(q[3])
                if q[1] == 'cpi.CPI_REDIRECT_BRANCH':
                    per[phase]['w']['redir'] += int(q[3])
    summ = json.loads((run / 'summary.json').read_text())
    wph = [x for x in summ['weighted_total']['phases'] if x in per]
    wts = summ['phase_weights']

    def wipc(cpi_of):
        return sum(wts[x] for x in wph) / sum(wts[x] * cpi_of(x) for x in wph)

    base = wipc(lambda x: per[x]['w']['cyc'] / per[x]['w']['instret'])
    allw = collections.Counter()
    for x in per:
        allw.update(per[x]['w'])
    n = allw['instret']
    print(f'Weighted IPC today (model base) {base:.4f}. Per 1k instructions: taken {1000*allw["taken"]/n:.1f}, '
          f'taken whose target missed the fetch buffer and hit the I-cache {1000*allw["bufmiss_hit"]/n:.1f}; '
          f'fence.i {1000*allw["fencei"]/n:.3f}, sfence.vma {1000*allw["sfence"]/n:.3f}, '
          f'satp access {1000*allw["satp"]/n:.3f}.')
    print(f'Clear events in the measured windows: fence.i {allw["fencei"]}, sfence.vma {allw["sfence"]}, '
          f'satp {allw["satp"]}.\n')

    def cpi(x, name, knob, exposure):
        w, tt = per[x]['w'], per[x]['t'][name]
        b = 2 * w['taken']
        c = w['cyc'] - w['redir'] * (1 - tt['cost'] / b)
        c -= {'none': 0, 'A': tt['A'], 'early': tt['early'], 'A+early': tt['A_early']}[knob]
        if exposure:
            c += tt['exposed']
        return c / w['instret']

    def a_only(x):  # #306 A with no predictor: 1 cycle per buffer-missing, I-cache-hit taken target
        w = per[x]['w']
        return (w['cyc'] - w['bufmiss_hit']) / w['instret']

    print('## (1) BTB clear policy (F+D, 2-bit, RAS8; weighted IPC gain, before exposure)')
    print('| BTB | never clear | clear on fence.i | clear on fence.i + sfence.vma + satp |')
    print('|---|---|---|---|')
    for nn in (32, 64):
        cells = [f'{100*(wipc(lambda x: cpi(x, f"F+D BTB{nn} clear={p}", "none", False))/base-1):+.2f}%'
                 for p in POLICIES]
        print(f'| {nn} | ' + ' | '.join(cells) + ' |')
    print('\n## (2) Load-use exposure (F+D, never clear)')
    for nn in (32, 64):
        name = f'F+D BTB{nn} clear=never'
        tt = collections.Counter()
        for x in per:
            tt.update(per[x]['t'][name])
        g0 = wipc(lambda x: cpi(x, name, 'none', False))
        g1 = wipc(lambda x: cpi(x, name, 'none', True))
        saved = sum(per[x]['w']['redir'] * (1 - per[x]['t'][name]['cost'] / (2 * per[x]['w']['taken']))
                    for x in per)
        print(f'- BTB{nn}: exposed load-use cycles {tt["exposed"]} = {100*tt["exposed"]/saved:.1f}% of the '
              f'removed redirect bubbles; gain {100*(g0/base-1):+.2f}% -> {100*(g1/base-1):+.2f}% after exposure.')
    print('\n## (3) F+D x {none, A, early, A+early} (never clear, after exposure; weighted IPC gain)')
    print('| predictor | none | #306 A | early lookup | A + early |')
    print('|---|---|---|---|---|')
    print(f'| no predictor | +0.00% | {100*(wipc(a_only)/base-1):+.2f}% (transfer targets only) | n/a | n/a |')
    for name in ('D fallback only (no BTB)', 'F+D BTB32 clear=never', 'F+D BTB64 clear=never'):
        cells = [f'{100*(wipc(lambda x: cpi(x, name, k, True))/base-1):+.2f}%'
                 for k in ('none', 'A', 'early', 'A+early')]
        print(f'| {name} | ' + ' | '.join(cells) + ' |')


if __name__ == '__main__':
    main()
