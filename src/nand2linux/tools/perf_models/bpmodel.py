#!/usr/bin/env python3
"""#308 offline branch-predictor model over n2l Fast retire traces (retire.bin).

Study tool, not product code: wiki/src/nand2linux/perf/studies/308.md.
Usage: bpmodel.py <n2l_perf.py Fast run dir traced with --trace-retire> [--keep-ras]

Each retire.bin record is 5 little-endian words: cycle, pc, instruction,
{2'b0, priv[29:28], trap[27], mem_valid, mem_write, phase[24:21], 21'b0}, mem_addr.
Warmup records (phase 15) train the predictors; measured records score them.

Today (no predictor) every taken transfer resolves at Q102 and costs 2 bubbles.
Scheme costs per transfer (bubbles):
  fetch-stage (F): looked up with the fetch PC; a correct taken prediction 0,
                   correct not-taken 0, anything wrong or unpredicted-taken 2.
  decode-stage (D, n2d #264 style): the Q101 slot is predicted; a correct
                   taken prediction 1, wrong 2, unpredicted taken 2.
  F+D: fetch BTB first; a BTB miss falls back to D's static/RAS rules (1 bubble).
"""
import collections
import pathlib
import re
import struct
import sys

OP_BRANCH, OP_JAL, OP_JALR = 0x63, 0x6F, 0x67
LINK = (1, 5)


def records(path):
    data = path.read_bytes()
    for off in range(0, len(data) - len(data) % 20, 20):
        cyc, pc, insn, flags, _ = struct.unpack_from('<IIIII', data, off)
        yield cyc, pc, insn, bool((flags >> 27) & 1), (flags >> 21) & 15


def imm_b(i):
    v = ((i >> 31) & 1) << 12 | ((i >> 7) & 1) << 11 | ((i >> 25) & 0x3F) << 5 | ((i >> 8) & 0xF) << 1
    return v - (1 << 13) if v & (1 << 12) else v


def imm_j(i):
    v = ((i >> 31) & 1) << 20 | ((i >> 12) & 0xFF) << 12 | ((i >> 20) & 1) << 11 | ((i >> 21) & 0x3FF) << 1
    return v - (1 << 21) if v & (1 << 20) else v


def classify(insn):
    op = insn & 0x7F
    rd, rs1 = (insn >> 7) & 31, (insn >> 15) & 31
    if op == OP_BRANCH:
        return 'br_back' if insn >> 31 else 'br_fwd'
    if op == OP_JAL:
        return 'call' if rd in LINK else 'jal'
    if op == OP_JALR:
        if rd == 0 and rs1 in LINK:
            return 'ret'
        return 'icall' if rd in LINK else 'ijump'
    return None


class RAS:
    def __init__(self, depth):
        self.depth, self.stack = depth, []

    def push(self, a):
        if self.depth:
            self.stack.append(a)
            if len(self.stack) > self.depth:
                self.stack.pop(0)

    def pop(self):
        return self.stack.pop() if self.stack else None

    def top(self):
        return self.stack[-1] if self.stack else None

    def clear(self):
        self.stack = []


class BTB:
    """Direct mapped, full tag; counter bits 1 (valid = taken) or 2 (saturating)."""

    def __init__(self, entries, bits, ways=1):
        self.n, self.bits, self.t = entries, bits, {}

    def look(self, pc):
        if not self.n:
            return None
        e = self.t.get((pc >> 2) % self.n)
        return e if e and e[0] == pc else None

    def update(self, pc, taken, target, kind):
        if not self.n:
            return
        idx = (pc >> 2) % self.n
        e = self.t.get(idx)
        mine = e is not None and e[0] == pc
        if self.bits == 1:
            if taken:
                self.t[idx] = [pc, target, kind, 1]
            elif mine:
                del self.t[idx]
        else:
            if mine:
                e[3] = min(3, e[3] + 1) if taken else max(0, e[3] - 1)
                if taken:
                    e[1], e[2] = target, kind
            elif taken:
                self.t[idx] = [pc, target, kind, 2]


class Scheme:
    """One predictor configuration; score() returns bubbles for one resolved transfer."""

    def __init__(self, name, stage, btb_n, ras_d, bits, btb_scope):
        self.name, self.stage, self.btb_scope = name, stage, btb_scope
        self.btb, self.ras = BTB(btb_n, bits), RAS(ras_d)
        self.cost = 0
        self.early = 0
        self.cur_gap, self.cur_same_page = 0, False
        self.stats = collections.Counter()

    def decode_predict(self, pc, insn, kind):
        """n2d #264 decode policy: RAS for returns, BTB (fwd branches, non-ret JALR), static JAL/backward."""
        if kind == 'ret':
            return self.ras.top()
        if self.btb_scope == 'n2d' and kind in ('br_fwd', 'icall', 'ijump'):
            e = self.btb.look(pc)
            return e[1] if e else None
        if kind in ('jal', 'call'):
            return (pc + imm_j(insn)) & 0xFFFFFFFF
        if kind == 'br_back' and self.btb_scope != 'nobr':
            return (pc + imm_b(insn)) & 0xFFFFFFFF
        return None

    def fetch_predict(self, pc):
        e = self.btb.look(pc)
        if not e:
            return False, None
        if self.btb.bits == 2 and e[3] < 2:
            return True, None          # hit, predicted not taken
        if e[2] == 'ret':
            return True, self.ras.top()
        return True, e[1]

    def resolve(self, pc, insn, kind, taken, target, measured):
        if self.stage == 'D':
            pred = self.decode_predict(pc, insn, kind)
            cost = (1 if pred == target else 2) if taken else (2 if pred is not None else 0)
        else:
            hit, pred = self.fetch_predict(pc)
            if hit:
                cost = 0 if pred == (target if taken else None) else 2
            elif self.stage == 'FD':
                pred = self.decode_predict(pc, insn, kind)
                cost = (1 if pred == target else 2) if taken else (2 if pred is not None else 0)
            else:
                cost = 2 if taken else 0
        self.last_cost = cost
        if measured:
            self.cost += cost
            self.stats[(kind, taken, cost)] += 1
            # early target lookup: a correctly predicted taken transfer whose
            # target missed the fetch buffer but hit the I-cache (retire gap
            # 5-7 today) and lies in the branch's page saves the issue cycle
            if taken and cost < 2 and self.cur_gap in (5, 6, 7) and self.cur_same_page:
                self.early += 1
        # training at commit
        if kind in ('call', 'icall'):
            self.ras.push((pc + 4) & 0xFFFFFFFF)
        elif kind == 'ret':
            self.ras.pop()
        if self.stage == 'D':
            if self.btb_scope == 'n2d' and kind in ('br_fwd', 'icall', 'ijump'):
                self.btb.update(pc, taken, target, kind)
        else:
            self.btb.update(pc, taken, target, kind)

    def trap(self, clear_ras):
        if clear_ras:
            self.ras.clear()


def schemes(clear_ras):
    out = [Scheme('D static (JAL+backward)', 'D', 0, 0, 1, 'none'),
           Scheme('D n2d#264 RAS8+BTB16', 'D', 16, 8, 1, 'n2d')]
    for n in (16, 32, 64, 128, 256, 512, 1024):
        for d in ((4, 8) if n <= 64 else (8,)):
            for bits in ((1, 2) if n <= 64 else (2,)):
                out.append(Scheme(f'F BTB{n} RAS{d} {bits}b', 'F', n, d, bits, 'all'))
    for n in (16, 32, 64, 128, 256, 512, 1024):
        out.append(Scheme(f'F+D BTB{n} RAS8 2b', 'FD', n, 8, 2, 'all'))
    for n in (16, 32, 64, 256):
        out.append(Scheme(f'F+D(no static br) BTB{n} RAS8 2b', 'FD', n, 8, 2, 'nobr'))
    for n in (64, 256):
        out.append(Scheme(f'D n2d-policy RAS8+BTB{n}', 'D', n, 8, 1, 'n2d'))
    return out


def run_window(path, clear_ras):
    sch = schemes(clear_ras)
    c = collections.Counter()
    prev = None
    same_page = collections.Counter()
    gaps = collections.Counter()
    for rec in records(path):
        cyc, pc, insn, trap, phase = rec
        if prev is not None:
            pcyc, ppc, pinsn, ptrap, pphase = prev
            measured = pphase != 15
            kind = classify(pinsn) if not ptrap else None
            if kind:
                taken = pc != ((ppc + 4) & 0xFFFFFFFF)
                for s in sch:
                    s.cur_gap, s.cur_same_page = cyc - pcyc, (pc >> 12) == (ppc >> 12)
                    s.resolve(ppc, pinsn, kind, taken, pc, measured)
                if measured:
                    c[f'{kind}.{"T" if taken else "N"}'] += 1
                    if taken:
                        same_page['taken'] += 1
                        same_page['same'] += (pc >> 12) == (ppc >> 12)
                        gaps[min(cyc - pcyc, 12)] += 1
            if trap:
                for s in sch:
                    s.trap(clear_ras)
                if measured:
                    c['trap'] += 1
            if measured:
                c['instret'] += 1
        prev = rec
    return c, sch, same_page, gaps


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if '-h' in sys.argv or '--help' in sys.argv or len(args) != 1:
        print(__doc__)
        print('usage: bpmodel.py <traced n2l_perf.py Fast run dir> [--keep-ras]')
        sys.exit(0 if ('-h' in sys.argv or '--help' in sys.argv) else 2)
    run = pathlib.Path(args[0])
    clear_ras = '--keep-ras' not in sys.argv
    per = collections.defaultdict(lambda: {'c': collections.Counter(), 'cost': collections.Counter(),
                                           'sp': collections.Counter(), 'gap': collections.Counter(),
                                           'stats': collections.defaultdict(collections.Counter),
                                           'early': collections.Counter()})
    for f in sorted(run.glob('jobs/*/test/retire.bin')):
        phase = re.match(r'fast-(.+)-s\d+', f.parent.parent.name).group(1)
        c, sch, sp, gap = run_window(f, clear_ras)
        p = per[phase]
        p['c'].update(c)
        p['sp'].update(sp)
        p['gap'].update(gap)
        for s in sch:
            p['cost'][s.name] += s.cost
            p['cost'][s.name + ' +early'] += s.cost
            p['early'][s.name + ' +early'] += s.early
            p['stats'][s.name].update(s.stats)
        # measured CPI and REDIRECT_BRANCH of the same window
        pc_txt = f.parent / 'perf_counters.txt'
        for line in pc_txt.read_text().splitlines():
            q = line.split()
            if q[0] == 'C' and q[2] != '15':
                if q[1].startswith('cpi.CPI_'):
                    p['c']['cyc'] += int(q[3])
                    if q[1] == 'cpi.CPI_REDIRECT_BRANCH':
                        p['c']['redir_cyc'] += int(q[3])
        print(f'{f.parent.parent.name}: instret {c["instret"]}', file=sys.stderr)
    order = ['linux_early', 'mm_init', 'kernel_setup', 'kernel_init', 'initramfs', 'user_init', 'shell']
    phases = [x for x in order if x in per]
    allp = {'c': collections.Counter(), 'cost': collections.Counter(), 'sp': collections.Counter(),
            'gap': collections.Counter(), 'stats': collections.defaultdict(collections.Counter),
            'early': collections.Counter()}
    for x in phases:
        for k in ('c', 'cost', 'sp', 'gap', 'early'):
            allp[k].update(per[x][k])
        for s, v in per[x]['stats'].items():
            allp['stats'][s].update(v)
    rows = phases + ['ALL']
    get = lambda x: allp if x == 'ALL' else per[x]
    kinds = ['br_fwd', 'br_back', 'jal', 'call', 'ret', 'icall', 'ijump']
    print(f'RAS cleared on traps: {clear_ras}\n')
    print('## Control transfers per 1k instructions (T taken / N not taken)')
    print('| phase | instret | ' + ' | '.join(f'{k} T/N' for k in kinds) + ' | taken/1k | taken same-page | traps/1k |')
    print('|---|---|' + '---|' * (len(kinds) + 3))
    for x in rows:
        c = get(x)['c']
        n = c['instret']
        tk = sum(c[f'{k}.T'] for k in kinds)
        sp = get(x)['sp']
        print(f'| {x} | {n} | ' + ' | '.join(f'{1000*c[k+".T"]/n:.1f}/{1000*c[k+".N"]/n:.1f}' for k in kinds) +
              f' | {1000*tk/n:.1f} | {100*sp["same"]/max(1,sp["taken"]):.0f}% | {1000*c["trap"]/n:.2f} |')
    print('\n## Redirect bubbles per instruction by scheme (today = 2 x taken) and modelled IPC')
    print('Modelled CPI = measured CPI - measured CPI_REDIRECT_BRANCH x (1 - scheme bubbles / today bubbles)'
          ' [- early-lookup cycles saved, for +early rows]. Cell: redirect bubbles/instr / modelled IPC (gain).')
    names = list(allp['cost'].keys())
    import json
    summ = json.loads((run / 'summary.json').read_text())
    wphases = [x for x in summ['weighted_total']['phases'] if x in per]
    wts = summ['phase_weights']

    def weighted_ipc(cpi_of):
        tot = sum(wts[x] for x in wphases)
        return tot / sum(wts[x] * cpi_of(x) for x in wphases)
    print(f'Weighted columns use summary phase weights over {wphases}; '
          f'measured weighted IPC here {weighted_ipc(lambda x: per[x]["c"]["cyc"] / per[x]["c"]["instret"]):.4f} '
          f'(summary {summ["weighted_total"]["ipc"]:.4f}).')
    print('| scheme | ' + ' | '.join(rows) + ' | weighted IPC |')
    print('|---|' + '---|' * (len(rows) + 1))
    base = {}
    for x in rows:
        c = get(x)['c']
        tk = sum(c[f'{k}.T'] for k in kinds)
        base[x] = 2 * tk
    w0 = weighted_ipc(lambda x: per[x]['c']['cyc'] / per[x]['c']['instret'])
    print('| today: bubbles/instr (2 x taken) | ' + ' | '.join(f'{base[x]/get(x)["c"]["instret"]:.3f}' for x in rows) + ' | |')
    print('| measured CPI_REDIRECT_BRANCH | ' + ' | '.join(f'{get(x)["c"]["redir_cyc"]/get(x)["c"]["instret"]:.3f}' for x in rows) + ' | |')
    print('| measured IPC | ' + ' | '.join(f'{get(x)["c"]["instret"]/get(x)["c"]["cyc"]:.4f}' for x in rows) + f' | {w0:.4f} |')

    def model_cpi(g, s, b):
        n, cyc, rc = g['c']['instret'], g['c']['cyc'], g['c']['redir_cyc']
        frac = g['cost'][s] / b if b else 1
        return (cyc - rc * (1 - frac) - g['early'][s]) / n
    for s in names:
        cells = []
        for x in rows:
            g = get(x)
            n, cyc, rc = g['c']['instret'], g['c']['cyc'], g['c']['redir_cyc']
            frac = g['cost'][s] / base[x] if base[x] else 1
            ipc = n / (cyc - rc * (1 - frac) - g['early'][s])
            cells.append(f'{(g["cost"][s] + g["early"][s] * 0)/n:.3f} / {ipc:.4f} ({100*(ipc*cyc/n-1):+.1f}%)')
        wi = weighted_ipc(lambda x: model_cpi(per[x], s, base[x]))
        print(f'| {s} | ' + ' | '.join(cells) + f' | {wi:.4f} ({100*(wi/w0-1):+.1f}%) |')
    print('\n## ALL: per-kind outcome of selected schemes (count by bubbles 0/1/2 for taken; mispredicted not-taken)')
    for s in ('D n2d#264 RAS8+BTB16', 'F BTB32 RAS8 2b', 'F BTB64 RAS8 2b', 'F+D BTB32 RAS8 2b'):
        st = allp['stats'][s]
        line = []
        for k in kinds:
            t = [st[(k, True, b)] for b in (0, 1, 2)]
            nt_bad = st[(k, False, 2)]
            tot = sum(t)
            line.append(f'{k}: T {tot} -> 0b {100*t[0]/max(1,tot):.0f}% 1b {100*t[1]/max(1,tot):.0f}% 2b {100*t[2]/max(1,tot):.0f}%; NT mispred {nt_bad}')
        print(f'- {s}: ' + '; '.join(line))
    print('\n## ALL: retire-cycle gap from a taken transfer to its target (1 = back to back; today 3 = 2 redirect bubbles)')
    g = allp['gap']
    tot = sum(g.values())
    print(' '.join(f'{k}{"+" if k == 12 else ""}:{100*v/tot:.1f}%' for k, v in sorted(g.items())))


if __name__ == '__main__':
    main()
