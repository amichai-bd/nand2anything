#!/usr/bin/env python3
"""Timing-aware offline model of the n2l instruction-fetch front end.

Study tool for issue #235, kept for later studies (wiki/src/nand2linux/perf/studies/235.md;
not product code). Replays a
#221 retire.bin/events.bin window: the retired PC sequence drives fetch, the
recorded D-side SDRAM operations (fills, writes) compete for the one-op SDRAM
server, and a per-instruction backend cost is fitted from the observed retire
timing under the baseline (current RTL) front-end model. Candidates are then
re-timed with that backend cost held fixed.

Timing (E_i = cycle instruction i is in Q102, the retire cycle shifted):
  S_i  PC presented in Q100: A_{i-1}+1 sequential, E_{i-1}+1 after a redirect
  D_i  word available (buffer hit = S_i)
  A_i  = max(D_i, E_{i-1}-1)   advance Q100 -> Q101 (Q101 must be free)
  E_i  = max(A_i+2, E_{i-1}+b_{i-1})
"""
import argparse
import bisect
import json
import sys
from pathlib import Path

import numpy as np

EV_IBUF_MISS, EV_IC_HIT, EV_IC_MISS, EV_IC_REFILL, EV_PF_ISSUE, EV_PF_USE, EV_PF_EVICT_UNUSED = 1, 2, 3, 4, 5, 6, 7
EV_DC_MISS, EV_MC_ENQ, EV_MC_GRANT, EV_MC_DONE, EV_CPU_RESUME = 11, 14, 15, 16, 18
PAGE_LINES = 256  # 4 KiB / 16 B
DEBUG = False
DEBUG_LOG = []


# ---------------------------------------------------------------- trace

def load_window(d):
    d = Path(d)
    r = np.fromfile(d / 'retire.bin', dtype='<u4').reshape(-1, 5)
    e = np.fromfile(d / 'events.bin', dtype='<u4').reshape(-1, 4)
    end = min(int(r[-1, 0]), int(e[-1, 0]))
    start = max(int(r[0, 0]), int(e[0, 0]))
    r = r[(r[:, 0] >= start) & (r[:, 0] <= end)]
    e = e[(e[:, 0] >= start) & (e[:, 0] <= end)]
    kind = e[:, 1] >> 24
    ident = e[:, 1] & 0xffff
    rc = r[:, 0].astype(np.int64)
    # D-side SDRAM work, anchored to the last retired instruction before it
    dops = []
    enq = e[(kind == EV_MC_ENQ) & (((ident >> 8) & 0xff) == 3)]          # D fill enqueue
    done = e[(kind == EV_MC_DONE) & (((ident >> 8) & 3) == 3)]
    dmiss = e[kind == EV_DC_MISS]
    miss_lines = {}
    for c, _, a, _ in dmiss:
        miss_lines.setdefault(int(a) >> 4, []).append(int(c))
    pend = {}
    for c, w, a, _ in enq:
        pend.setdefault(int(w) & 7, []).append((int(c), int(a) >> 4))
    lat_obs = []
    done_by = {}
    for c, w, a, _ in done:
        q = pend.get(int(w) & 7)
        if q:
            c0, ln = q.pop(0)
            lat_obs.append(int(c) - c0)
            done_by[(c0, ln)] = int(c)
    for c, w, a, _ in enq:
        c, ln = int(c), int(a) >> 4
        ms = miss_lines.get(ln, [])
        j = bisect.bisect_right(ms, c)
        stall = j > 0 and c - ms[j - 1] <= 16
        dops.append((c, 'fill', ln, stall))
    for c, w, a, _ in e[(kind == EV_MC_GRANT) & ((((ident >> 6) & 0xf) & 8) != 0)]:
        dops.append((int(c), 'write', int(a) >> 4, False))
    dops.sort()
    anchored = []
    for c, cls, ln, stall in dops:
        k = int(np.searchsorted(rc, c, side='right')) - 1
        if k < 0:
            continue
        anchored.append((k, c - int(rc[k]), cls, ln, stall))
    counts = {n: int(np.sum(kind == v)) for n, v in
              [('ibuf_miss', EV_IBUF_MISS), ('ic_hit', EV_IC_HIT), ('ic_miss', EV_IC_MISS),
               ('ic_refill', EV_IC_REFILL), ('pf_issue', EV_PF_ISSUE), ('pf_use', EV_PF_USE),
               ('pf_evict_unused', EV_PF_EVICT_UNUSED)]}
    g = e[kind == EV_MC_GRANT]
    flags = (g[:, 1] >> 6) & 0xf
    counts['mc_fetch'] = int(np.sum(flags & 1 != 0))
    counts['mc_fill'] = int(np.sum(flags & 4 != 0))
    counts['mc_write'] = int(np.sum(flags & 8 != 0))
    lo = np.array(lat_obs) if lat_obs else np.array([0])
    counts['dfill_lat_obs_mean'] = float(lo.mean())
    counts['dfill_lat_obs_p50'] = float(np.median(lo))
    phase = (r[:, 3] >> 21) & 0xf
    meas = np.nonzero(phase != 15)[0]
    mstart = int(meas[0]) if len(meas) else 0
    fencei = (r[:, 2] & 0x707f) == 0x100f
    # Pipe holds (CPU_RESUME: end cycle, length). Cycles held while instruction
    # i travelled Q102 -> Q105 make its retire later than its redirect point.
    h = e[kind == EV_CPU_RESUME]
    hend = h[:, 0].astype(np.int64)
    hstart = hend - h[:, 3].astype(np.int64)
    order = np.argsort(hend)
    hend, hstart = hend[order], hstart[order]
    cum = np.concatenate([[0], np.cumsum(hend - hstart)])

    def held_before(t):
        # total held cycles in [-inf, t)
        j = np.searchsorted(hend, t, side='right')
        tot = cum[j]
        k = np.searchsorted(hend, t, side='left')
        part = np.where((k < len(hend)) & (hstart[np.minimum(k, len(hend) - 1)] < t),
                        t - hstart[np.minimum(k, len(hend) - 1)], 0)
        return tot + part
    q = rc - 3
    for _ in range(3):
        q = rc - 3 - (held_before(rc) - held_before(q))
    late = (rc - 3 - q).astype(np.int64)
    return {'pc': r[:, 1].astype(np.int64), 'fencei': fencei, 'late': late, 'cyc': rc, 'dops': anchored, 'rtl': counts, 'mstart': mstart,
            'cycles': int(rc[-1] - rc[0]), 'n': len(rc)}


# ---------------------------------------------------------------- memory

class SdramServer:
    """One SDRAM operation at a time; rotating class service (write, fill, fetch)."""
    CLASSES = ('write', 'fill', 'fetch')

    def __init__(self, t_line, demand_first=False):
        self.t = t_line
        self.demand_first = demand_first
        self.free = 0
        self.cursor = 0
        self.q = {c: [] for c in self.CLASSES}
        self.done = {}
        self.busy = 0
        self.seq = 0

    def submit(self, t, cls, demand=False):
        self.seq += 1
        self.q[cls].append((t, self.seq, demand))
        return self.seq

    def _step(self):
        heads = [min(v)[0] for v in self.q.values() if v]
        td = max(self.free, min(heads))
        for k in range(3):
            cls = self.CLASSES[(self.cursor + k) % 3]
            ready = [x for x in self.q[cls] if x[0] <= td]
            if not ready:
                continue
            if self.demand_first and cls == 'fetch':
                dem = [x for x in ready if x[2]]
                pick = min(dem) if dem else min(ready)
            else:
                pick = min(ready)
            self.q[cls].remove(pick)
            self.free = td + self.t
            self.busy += self.t
            self.done[pick[1]] = self.free
            self.cursor = (self.CLASSES.index(cls) + 1) % 3
            return

    def complete(self, sid):
        while sid not in self.done:
            self._step()
        return self.done.pop(sid)

    def drain_until(self, t):
        while any(self.q.values()):
            heads = [min(v)[0] for v in self.q.values() if v]
            if max(self.free, min(heads)) > t:
                break
            self._step()


# ---------------------------------------------------------------- I-cache

class ICache:
    def __init__(self, kib, ways=4):
        self.sets = kib * 1024 // 16 // ways
        self.ways = ways
        self.tag = [[None] * ways for _ in range(self.sets)]
        self.mru = [[0] * ways for _ in range(self.sets)]

    def _touch(self, s, w):
        m = self.mru[s]
        m[w] = 1
        if all(m):
            for k in range(self.ways):
                m[k] = 1 if k == w else 0

    def lookup(self, line):
        s = line % self.sets
        t = self.tag[s]
        for w in range(self.ways):
            if t[w] == line:
                self._touch(s, w)
                return True
        return False

    def install(self, line):
        s = line % self.sets
        t = self.tag[s]
        if line in t:
            return
        m = self.mru[s]
        w = t.index(None) if None in t else m.index(0)
        t[w] = line
        self._touch(s, w)


# ---------------------------------------------------------------- retained structures

class FullyAssoc:
    """N lines, exact LRU by consumption, insertions cold, current line protected."""

    def __init__(self, n):
        self.n = n
        self.order = []      # MRU first
        self.ready = {}
        self.pf = set()
        self.evict_unused = 0

    def lookup(self, line):
        return self.ready.get(line)

    def insert(self, line, t, prefetched, cur):
        if line in self.ready:
            self.ready[line] = min(self.ready[line], t)
            return
        if len(self.order) >= self.n:
            cands = [x for x in reversed(self.order) if x != cur]
            victim = cands[0] if cands else self.order[-1]
            self.order.remove(victim)
            del self.ready[victim]
            if victim in self.pf:
                self.evict_unused += 1
                self.pf.discard(victim)
        self.order.append(line)
        self.ready[line] = t
        if prefetched:
            self.pf.add(line)

    def consume(self, line):
        if line in self.ready:
            self.order.remove(line)
            self.order.insert(0, line)
            self.pf.discard(line)


class Sectored:
    """S aligned blocks of L lines, per-line valid, block LRU by consumption."""

    def __init__(self, s, l):
        self.s, self.l = s, l
        self.order = []      # block ids, MRU first
        self.lines = {}      # block -> {line: ready}
        self.pf = set()
        self.evict_unused = 0

    def lookup(self, line):
        b = self.lines.get(line // self.l)
        return None if b is None else b.get(line)

    def insert(self, line, t, prefetched, cur):
        blk = line // self.l
        if blk not in self.lines:
            if len(self.order) >= self.s:
                curb = cur // self.l
                cands = [x for x in reversed(self.order) if x != curb]
                victim = cands[0] if cands else self.order[-1]
                self.order.remove(victim)
                for ln in self.lines.pop(victim):
                    if ln in self.pf:
                        self.evict_unused += 1
                        self.pf.discard(ln)
            self.order.append(blk)
            self.lines[blk] = {}
        b = self.lines[blk]
        b[line] = min(b.get(line, t), t)
        if prefetched:
            self.pf.add(line)

    def consume(self, line):
        blk = line // self.l
        if blk in self.lines:
            self.order.remove(blk)
            self.order.insert(0, blk)
            self.pf.discard(line)


class Split:
    """R consumed-only lines (LRU) + Q-line lookahead FIFO; migrate on first use."""

    def __init__(self, r, q):
        self.ret = FullyAssoc(r)
        self.q = q
        self.fifo = []
        self.fready = {}
        self.evict_unused = 0

    def lookup(self, line):
        t = self.ret.lookup(line)
        return t if t is not None else self.fready.get(line)

    def insert(self, line, t, prefetched, cur):
        if self.ret.lookup(line) is not None or line in self.fready:
            return
        if prefetched:
            if len(self.fifo) >= self.q:
                old = self.fifo.pop(0)
                del self.fready[old]
                self.evict_unused += 1
            self.fifo.append(line)
            self.fready[line] = t
        else:
            self.ret.insert(line, t, False, cur)

    def consume(self, line):
        if line in self.fready:
            t = self.fready.pop(line)
            self.fifo.remove(line)
            self.ret.insert(line, t, False, line)
        self.ret.consume(line)


def make_buffer(spec):
    kind, a, b = spec
    if kind == 'fa':
        return FullyAssoc(a)
    if kind == 'sect':
        return Sectored(a, b)
    if kind == 'split':
        return Split(a, b)
    raise ValueError(spec)


# ---------------------------------------------------------------- front end

class FrontEnd:
    def __init__(self, cfg, mem):
        self.cfg = cfg
        self.mem = mem
        self.buf = make_buffer(cfg['buffer'])
        self.ic = ICache(cfg['icache_kib'])
        self.owners = [0] * cfg['owners']          # release times
        self.spec_until = []                       # release times of speculative owners
        self.inflight = {}                         # line -> arrival
        self.port = 0                              # next free cache-request cycle
        self.demand_busy_until = 0
        self.st = dict(fetch=0, buf_hit=0, redirect=0, redirect_hit=0, demand=0, ic_hit=0, ic_miss=0,
                       promoted=0, ic_miss_redirect=0, ic_miss_seq=0, wrong=0, wrong_mem=0, pf_issue=0, pf_ic_hit=0, pf_mem=0, pf_used=0, mem_fetch=0,
                       admit_wait=0)
        self.pf_lines = set()
        self.wanted = []

    def _owner(self, t, spec):
        """Earliest admission cycle >= t for a new owner."""
        o = min(range(len(self.owners)), key=lambda k: self.owners[k])
        ta = max(t, self.owners[o], self.port)
        if spec:
            live = [x for x in self.spec_until if x > ta]
            if len(live) >= self.cfg['spec_owners']:
                ta = max(ta, min(live))
        return o, ta

    def _lookup_path(self, line, t, spec, o):
        """Issue an I-cache lookup at t on owner o; return arrival of the line."""
        cfg = self.cfg
        self.port = t + 1
        if self.ic.lookup(line):
            arr = t + 2
            self.owners[o] = t + 3
            hit = True
        else:
            tp = t + 2 + cfg['probe']
            sid = self.mem.submit(tp + 1, 'fetch', demand=not spec)
            arr = self.mem.complete(sid) + cfg['mc_overhead'] + 1
            self.ic.install(line)
            self.owners[o] = arr + cfg['install']
            self.st['mem_fetch'] += 1
            hit = False
        if spec:
            # The speculative credit: today held to the end of INSTALL (the
            # owner's release); 'land' returns it when the line is delivered
            self.spec_until.append(arr if cfg['spec_release'] == 'land' else self.owners[o])
            self.spec_until = [x for x in self.spec_until if x > t]
        self.inflight[line] = arr
        return arr, hit

    def fetch(self, line, t, cur_redirect, wrong=False):
        st = self.st
        if wrong:
            # wrong-path lookup: allocates and refills like a demand, delivers nothing
            st['wrong'] += 1
            if self.buf.lookup(line) is not None or self.inflight.get(line, -1) > t:
                return t, 'buf'
            o, ta = self._owner(t, False)
            arr, hit = self._lookup_path(line, ta, False, o)
            st['wrong_mem'] += 0 if hit else 1
            self.buf.insert(line, arr, False, line)
            return arr, 'buf'
        st['fetch'] += 1
        if cur_redirect:
            st['redirect'] += 1
        r = self.buf.lookup(line)
        if r is not None:
            if r > t:
                # still in flight: the RTL counts a buffer miss promoting the owner
                st['promoted'] += 1
                return r, 'pf_late'
            st['buf_hit'] += 1
            if cur_redirect:
                st['redirect_hit'] += 1
            return t, 'buf'
        arr = self.inflight.get(line)
        if arr is not None and arr > t:
            st['promoted'] += 1
            self.buf.insert(line, arr, False, line)
            return arr, 'pf_late'
        st['demand'] += 1
        o, ta = self._owner(t, False)
        st['admit_wait'] += ta - t
        arr, hit = self._lookup_path(line, ta, False, o)
        st['ic_hit' if hit else 'ic_miss'] += 1
        if not hit:
            st['ic_miss_redirect' if cur_redirect else 'ic_miss_seq'] += 1
        self.demand_busy_until = arr
        self.buf.insert(line, arr, False, line)
        if self.cfg['pf_on_miss'] and not hit:
            self._prefetch(line, ta + 1)
        return arr, ('ic' if hit else 'mem') if ta == t else 'admit'

    def invalidate(self):
        self.ic = ICache(self.cfg['icache_kib'])
        ev = self.buf.evict_unused
        self.buf = make_buffer(self.cfg['buffer'])
        self.buf.evict_unused = ev
        self.inflight = {}
        self.pf_lines = set()
        self.wanted = []

    def consume(self, line, t):
        if line in self.pf_lines:
            self.st['pf_used'] += 1
            self.pf_lines.discard(line)
        self.buf.consume(line)
        self._prefetch(line, t)

    def _issue_ok(self, cand, t):
        if cand % PAGE_LINES == 0 or self.buf.lookup(cand) is not None:
            return False
        if self.inflight.get(cand, -1) > t:
            return False
        return True

    def _prefetch(self, line, t):
        """Want lines line+1..line+depth. A wanted line that cannot be admitted
        now waits (RTL prefetch_req_valid) until admitted, until a newer
        consumed line replaces it, or until the fetch demands it first."""
        cfg = self.cfg
        self.wanted = []
        for j in range(1, cfg['pf_depth'] + 1):
            cand = line + j
            if cand % PAGE_LINES == 0:
                break
            self.wanted.append((cand, j, line))
        self._drain_wanted(t, None)

    def _drain_wanted(self, t, demand_line):
        cfg = self.cfg
        keep = []
        for k, (cand, j, base) in enumerate(self.wanted):
            if cand == demand_line:
                continue                      # the demand overtook it
            if not self._issue_ok(cand, t):
                continue
            if cfg['ic_only_beyond'] and j > 1 and self.ic.lookup(cand):
                continue
            o, ta = self._owner(t, True)
            if cfg['no_spec_while_demand'] and ta < self.demand_busy_until:
                ta = self.demand_busy_until
            if ta > t:
                keep = self.wanted[k:]        # in order: later lines wait behind
                break
            self.st['pf_issue'] += 1
            arr, hit = self._lookup_path(cand, ta, True, o)
            self.st['pf_ic_hit' if hit else 'pf_mem'] += 1
            if not (cfg['ic_only_beyond'] and j > 1):
                self.buf.insert(cand, arr, True, base)
                self.pf_lines.add(cand)
            t = ta + 1
        self.wanted = keep

    def advance_until(self, t, line):
        """Before the fetch of line at t: admit waiting prefetches whose owner
        frees by t (at that cycle); a wanted line equal to the fetch is dropped."""
        while self.wanted:
            cand = self.wanted[0][0]
            if cand == line:
                self.wanted.pop(0)
                continue
            o, ta = self._owner(0, True)
            if self.cfg['no_spec_while_demand']:
                ta = max(ta, self.demand_busy_until)
            if ta > t:
                break
            n0 = len(self.wanted)
            self._drain_wanted(ta, line)
            if len(self.wanted) >= n0:
                break


# ---------------------------------------------------------------- core replay

def simulate(win, cfg, fit=None):
    """fit=None: fit backend costs (baseline). Else fit = backend cost array."""
    pcs, cyc = win['pc'], win['cyc']
    n = win['n']
    mem = SdramServer(cfg['t_line'], cfg['demand_first'])
    fe = FrontEnd(cfg, mem)
    dops = win['dops']
    di = 0
    b = np.ones(n, dtype=np.int64) if fit is None else fit
    fe_stall = {}
    mismatch = 0
    mm_cause, slack_cause = {}, {}
    fill_lat = []
    dfill_delta = 0
    # Retire-domain timing: R_i = retire cycle. Rigid 6-stage pipe (Q100..Q105):
    # i may leave Q100 once i-5 retires (A_i >= R_{i-5}); R_i >= A_i + 5. A
    # held pipe freezes Q100, but its lookup proceeds, so a fetch miss overlaps
    # a backend hold. A taken branch redirects from Q102 (R_{i-1} - 3), and
    # the sequential word after it was already looked up (wrong path).
    E_prev = int(cyc[0])
    A_prev = E_prev - 5
    hist = [E_prev - 5] * 5
    prev_line = -1
    fill_model = []
    mstart = win.get('mstart', 0)
    fencei = win['fencei']
    late = win['late']
    n_fencei = 0
    snap = None
    for i in range(n):
        if i == mstart:
            snap = dict(st=dict(fe.st), fe_stall=dict(fe_stall), busy=mem.busy, E=E_prev, nfill=len(fill_lat),
                        ev=fe.buf.evict_unused, mismatch=mismatch)
        pc = int(pcs[i])
        line = pc >> 4
        redirect = i > 0 and pc != int(pcs[i - 1]) + 4
        if i > 0 and fencei[i - 1]:
            # fence.i: refetch redirect, drain, clear the buffer and every tag,
            # then one set per cycle of tag sweep before the next lookup
            if cfg['fencei'] != 'ignore':
                fe.invalidate()
            n_fencei += 1
            sweep = {'sweep': fe.ic.sets, 'flash': 1, 'ignore': 0}[cfg['fencei']]
            S = max(E_prev - 2 - int(late[i - 1]), A_prev + 1) + sweep + 2
            redirect = True
        elif redirect:
            wline = (int(pcs[i - 1]) + 4) >> 4
            if wline != prev_line and cfg['wrong_path']:
                fe.fetch(wline, A_prev + 1, False, wrong=True)
            S = max(E_prev - 2 - int(late[i - 1]), A_prev + 1)
        else:
            S = A_prev + 1
        fe.advance_until(S, line)
        D, cause = fe.fetch(line, S, redirect)
        if i > 0 and fencei[i - 1]:
            cause = 'fence'
        A = max(D, hist[0])
        if line != prev_line or redirect:
            fe.consume(line, A)
        prev_line = line
        e_fe = A + 5
        if i == 0:
            E = int(cyc[0])
        elif fit is None:
            obs = E_prev + int(cyc[i] - cyc[i - 1])
            if e_fe > obs:
                mismatch += e_fe - obs
                mm_cause[cause] = mm_cause.get(cause, 0) + e_fe - obs
                if DEBUG and len(DEBUG_LOG) < 4000:
                    DEBUG_LOG.append((i, cause, redirect, e_fe - obs, int(cyc[i] - cyc[i - 1]), S, D, A, hist[0], E_prev))
            elif cause != 'buf':
                slack_cause[cause] = slack_cause.get(cause, 0) + obs - e_fe
            b[i - 1] = obs - E_prev if e_fe < obs else 1
            E = obs
            # re-synchronise the fetch chain to the observed retire so one
            # slow model event is counted once, not on every following word
            A = min(A, obs - 5)
        else:
            base = E_prev + int(b[i - 1]) + dfill_delta
            dfill_delta = 0
            if e_fe > base:
                extra = e_fe - base
                if redirect:
                    # the 2-cycle Q102 redirect bubble exists with any front end
                    rb = min(extra, 2)
                    fe_stall['redirect'] = fe_stall.get('redirect', 0) + rb
                    extra -= rb
                if extra:
                    fe_stall[cause] = fe_stall.get(cause, 0) + extra
            E = max(e_fe, base)
        hist = hist[1:] + [E]
        # D-side SDRAM work anchored at instruction i
        while di < len(dops) and dops[di][0] <= i:
            _, off, cls, ln, stall = dops[di]
            sid = mem.submit(E + off, cls)
            if cls == 'fill':
                fin = mem.complete(sid) + cfg['mc_overhead']
                lat = fin - (E + off)
                fill_lat.append(lat)
                if stall:
                    fill_model.append(lat)
                    if fit is not None and cfg.get('_base_fill') is not None:
                        k = len(fill_model) - 1
                        if k < len(cfg['_base_fill']):
                            dfill_delta += lat - cfg['_base_fill'][k]
            di += 1
        E_prev, A_prev = E, A
    cycles = E_prev - snap['E']
    n = n - mstart
    fill_lat = fill_lat[snap['nfill']:]
    fe_stall = {k: v - snap['fe_stall'].get(k, 0) for k, v in fe_stall.items()}
    mismatch -= snap['mismatch']
    fl = np.array(fill_lat) if fill_lat else np.array([0])
    st = {k: v - snap['st'][k] for k, v in fe.st.items()}
    out = dict(cycles=int(cycles), ipc=n / cycles, fe_stall=fe_stall,
               fe_stall_total=int(sum(v for k, v in fe_stall.items() if k != 'redirect')),
               buf_hit=st['fetch'] and st['buf_hit'] / st['fetch'],
               redirect_hit=st['redirect'] and st['redirect_hit'] / st['redirect'],
               demand=st['demand'], ic_hit=st['ic_hit'], ic_miss=st['ic_miss'],
               ic_miss_redirect=st['ic_miss_redirect'], ic_miss_seq=st['ic_miss_seq'], promoted=st['promoted'],
               pf_issue=st['pf_issue'], pf_mem=st['pf_mem'], pf_used=st['pf_used'],
               evict_unused=fe.buf.evict_unused - snap['ev'], mem_fetch=st['mem_fetch'],
               sdram_busy=(mem.busy - snap['busy']) / cycles, n=n, dfill_mean=float(fl.mean()), dfill_p50=float(np.median(fl)),
               admit_wait=st['admit_wait'], fencei=n_fencei, wrong=st['wrong'], wrong_mem=st['wrong_mem'])
    if fit is None:
        out['mismatch_cycles'] = int(mismatch)
        out['mismatch_by_cause'] = mm_cause
        out['slack_by_cause'] = slack_cause
        return out, b, fill_model
    return out


BASE = dict(buffer=('fa', 4, 0), icache_kib=16, owners=2, spec_owners=1, pf_depth=1, pf_on_miss=False,
            no_spec_while_demand=True, ic_only_beyond=False, probe=4, t_line=17, mc_overhead=2, wrong_path=True, install=5, spec_release='install', fencei='sweep',
            demand_first=False)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('window', help='directory with retire.bin and events.bin')
    ap.add_argument('--configs', help='JSON list of config overrides (default: baseline only)')
    ap.add_argument('--out', help='write results JSON here')
    a = ap.parse_args()
    win = load_window(a.window)
    print(f"window: {win['n']} instructions, {win['cycles']} cycles, observed IPC {win['n'] / win['cycles']:.3f}",
          file=sys.stderr)
    base_fit, b, base_fill = simulate(win, dict(BASE))
    res = {'rtl_events': win['rtl'], 'baseline_fit': base_fit, 'runs': []}
    overrides = json.loads(Path(a.configs).read_text()) if a.configs else [{}]
    for ov in overrides:
        cfg = dict(BASE, **{k: (tuple(v) if k == 'buffer' else v) for k, v in ov.items() if k != 'name'})
        cfg['_base_fill'] = base_fill
        r = simulate(win, cfg, fit=b)
        r['name'] = ov.get('name', 'baseline')
        r['config'] = {k: v for k, v in cfg.items() if not k.startswith('_')}
        res['runs'].append(r)
        print(json.dumps({k: r[k] for k in ('name', 'ipc', 'fe_stall_total', 'buf_hit', 'redirect_hit',
                                            'mem_fetch', 'dfill_mean', 'dfill_p50')}), file=sys.stderr)
    text = json.dumps(res, indent=1, default=str)
    if a.out:
        Path(a.out).write_text(text)
    else:
        print(text)


if __name__ == '__main__':
    main()
