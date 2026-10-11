"""Offline analysis for the n2l performance regression (wiki/src/nand2linux/perf/HAS.md).

Pure functions over the raw telemetry (perf_counters.txt) and run facts:
parse, summarize into the versioned summary schema, compare two summaries
that ran the same work, and the Fast/Standard/Long convergence report. The
simulator records facts only; every rate, share and percentile is derived here.
"""
from __future__ import annotations

from collections import defaultdict
import math

SUMMARY_SCHEMA = 'n2l-perf-summary/2'
# /2 adds the per-phase 'translation_causes' and 'frontend_causes' blocks
# (#316); a /1 summary (blocks absent) still reads and compares.
READABLE_SUMMARY_SCHEMAS = ('n2l-perf-summary/1', SUMMARY_SCHEMA)
CONVERGENCE_SCHEMA = 'n2l-perf-convergence/1'
WARMUP_PHASE = 15

# Exclusive CPI classes (n2l_perf_pkg::t_cpi_class) -> top-level group.
CPI_GROUPS = {
    'CPI_RETIRE': 'retire', 'CPI_TRAP_RETIRE': 'trap',
    'CPI_FE_L1': 'frontend', 'CPI_FE_PROBE': 'frontend', 'CPI_FE_MEM': 'frontend',
    'CPI_FE_ADMIT': 'frontend', 'CPI_FE_FENCE': 'frontend', 'CPI_FE_UNCACHED': 'frontend',
    'CPI_XLATE_ITLB': 'translation', 'CPI_XLATE_DWALK': 'translation', 'CPI_XLATE_HELD': 'translation',
    'CPI_XLATE_REPLAY': 'translation',
    'CPI_DCACHE_MISS': 'dcache_miss', 'CPI_STORE_QUOTA': 'dcache_miss',
    'CPI_MEM_ADMIT': 'mem_admission',
    'CPI_LOAD_USE': 'load_use', 'CPI_MULDIV': 'muldiv', 'CPI_ATOMIC': 'atomic',
    'CPI_REDIRECT_BRANCH': 'redirect', 'CPI_REDIRECT_TRAP': 'redirect', 'CPI_REDIRECT_REFETCH': 'redirect',
    'CPI_REPLAY_OTHER': 'redirect',
    'CPI_SERIAL_CSR': 'serialize', 'CPI_SERIAL_GUARD': 'serialize', 'CPI_SERIAL_IRQ': 'serialize',
    'CPI_WFI': 'idle', 'CPI_HALTED': 'halted', 'CPI_STARTUP': 'other', 'CPI_OTHER': 'other',
}
STALL_GROUPS = ('frontend', 'translation', 'dcache_miss', 'mem_admission', 'load_use', 'muldiv',
                'atomic', 'redirect', 'serialize', 'trap', 'idle', 'halted', 'other')


class Raw:
    """Parsed perf_counters.txt; duplicate names (per-instance primitives) add."""

    def __init__(self):
        self.counters = defaultdict(lambda: defaultdict(int))     # name -> phase -> value
        self.hist = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))
        self.hist_kind = {}
        self.hist_stats = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))  # samples, sum, max
        self.phase_entry = {}                                   # phase -> (cycle, instret)
        self.signatures = {}                                    # name -> (count, hash)
        self.rtl = {}                                           # RTL/model counter -> value
        self.streams = {}                                       # stream -> (written, dropped)

    def phases(self):
        seen = set(self.phase_entry)
        for table in self.counters.values():
            seen.update(table)
        return sorted(seen)


def parse_counters(text):
    raw = Raw()
    for number, line in enumerate(text.splitlines(), 1):
        parts = line.split()
        if not parts:
            continue
        kind = parts[0]
        try:
            if kind == 'C':
                raw.counters[parts[1]][int(parts[2])] += int(parts[3])
            elif kind == 'H':
                raw.hist[parts[1]][int(parts[2])][int(parts[3])] += int(parts[4])
            elif kind == 'K':
                kind_bins = (parts[2], int(parts[3]))
                if raw.hist_kind.setdefault(parts[1], kind_bins) != kind_bins:
                    raise ValueError(f'inconsistent histogram kind for {parts[1]}')
            elif kind == 'S':
                stats = raw.hist_stats[parts[1]][int(parts[2])]
                stats[0] += int(parts[3])
                stats[1] += int(parts[4])
                stats[2] = max(stats[2], int(parts[5]))
            elif kind == 'P':
                raw.phase_entry[int(parts[1])] = (int(parts[2]), int(parts[3]))
            elif kind == 'G':
                raw.signatures[parts[1]] = (int(parts[2]), parts[3])
            elif kind == 'R':
                raw.rtl[parts[1]] = int(parts[2])
            elif kind == 'T':
                raw.streams[parts[1]] = (int(parts[2]), int(parts[3]))
            else:
                raise ValueError(f'unknown record {kind!r}')
        except (IndexError, ValueError) as error:
            raise ValueError(f'perf_counters.txt line {number}: {error}') from error
    return raw


def _ratio(numerator, denominator):
    return None if not denominator else numerator / denominator


def bin_range(kind, bins, index):
    """Inclusive value range of a histogram bin (the last linear bin is open)."""
    if kind == 'lin':
        return (index, None) if index == bins - 1 else (index, index)
    if index == 0:
        return (0, 0)
    return (1 << (index - 1), (1 << index) - 1)


def percentile(kind, bins, counts, fraction):
    """Upper bound of the bin holding the given quantile (exact for unit bins)."""
    total = sum(counts.values())
    if not total:
        return None
    target = fraction * total
    running = 0
    for index in sorted(counts):
        running += counts[index]
        if running >= target:
            low, high = bin_range(kind, bins, index)
            return low if high is None else high
    return None


def hist_summary(raw, name, phases):
    kind, bins = raw.hist_kind.get(name, ('lin', 0))
    counts = defaultdict(int)
    samples = total = peak = 0
    for phase in phases:
        for index, value in raw.hist[name].get(phase, {}).items():
            counts[index] += value
        stats = raw.hist_stats[name].get(phase)
        if stats:
            samples += stats[0]
            total += stats[1]
            peak = max(peak, stats[2])
    result = {'kind': kind, 'bins': bins, 'samples': samples, 'mean': _ratio(total, samples),
              'max': peak if samples else None, 'counts': {str(k): counts[k] for k in sorted(counts)}}
    for label, fraction in (('p50', 0.5), ('p95', 0.95), ('p99', 0.99)):
        result[label] = percentile(kind, bins, counts, fraction)
    return result


def _sum(raw, name, phases):
    return sum(raw.counters.get(name, {}).get(p, 0) for p in phases)


def _occupancy(raw, name, phases, capacity):
    hist = hist_summary(raw, f'{name}.occ', phases)
    samples = hist['samples']
    if samples and capacity is None:
        raise ValueError('retained occupancy requires source-bound cache.retained_fetch_lines')
    counts = {int(k): v for k, v in hist['counts'].items()}
    return {
        'capacity': capacity, 'mean': hist['mean'], 'max': hist['max'],
        'empty': _ratio(counts.get(0, 0), samples),
        'full': _ratio(sum(v for k, v in counts.items() if k >= capacity), samples),
        'partial': _ratio(sum(v for k, v in counts.items() if 0 < k < capacity), samples),
        'full_runs': _sum(raw, f'{name}.full.runs', phases),
    }


OCCUPANCIES = {
    'ifetch.buf_lines': None, 'ic.owners': 2, 'ic.tq': 4, 'dtq.entries': 8, 'dtq.pending_store_lines': 8,
    'dtq.wait_fill': 8, 'dc.fill_owners': 8, 'dc.fill_offer_queue': 5, 'mc.fetch_q': 2, 'mc.fill_q': 5,
    'mc.data_slot': 1, 'mc.wb': 4, 'mc.outstanding_reads': 8,
}
def retained_capacity(raw, identity):
    """Bind retained occupancy to source identity, including historical four.

    Counter-only synthetic/legacy input without this probe may leave capacity
    unknown. A real probe requires its admitted source fact; histogram maxima
    and a four-line default cannot identify a modern run's capacity.
    """
    cache = (identity or {}).get('cache', {})
    capacity = cache.get('retained_fetch_lines') if isinstance(cache, dict) else None
    if capacity is None:
        if 'ifetch.buf_lines.occ' in raw.hist_kind or raw.hist.get('ifetch.buf_lines.occ'):
            raise ValueError('retained occupancy requires source-bound cache.retained_fetch_lines')
        return None
    if type(capacity) is not int or capacity <= 0:
        raise ValueError('cache.retained_fetch_lines must be a positive integer source fact')
    return capacity


# Translation telemetry (n2l_perf_xlate.sv): the charged sub-split of each
# XLATE class, its privilege split, and the front-end (#306) sub-splits
XLATE_SPLITS = {'itlb': 'CPI_XLATE_ITLB', 'dwalk': 'CPI_XLATE_DWALK', 'held': 'CPI_XLATE_HELD',
                'replay': 'CPI_XLATE_REPLAY'}
FRONTEND_SPLITS = {'admit': 'CPI_FE_ADMIT', 'l1': 'CPI_FE_L1'}
TLB_SIDES = ('i', 'd')
MISS_CAUSES = ('cold', 'capacity', 'overlap', 'sfence', 'satp_write', 'satp_read')
PRIVS = ('u', 's', 'm')
FLUSH_FORMS = ('sfence_all', 'sfence_addr', 'sfence_asid', 'sfence_addr_asid', 'satp_write', 'satp_read')
DROP_REASONS = ('flush', 'redirect', 'pte_retry')


def check_schema(summary, side):
    if summary.get('schema') not in READABLE_SUMMARY_SCHEMAS:
        raise ValueError(f'{side}: summary schema {summary.get("schema")!r} is not one of {READABLE_SUMMARY_SCHEMAS}')


def _split(raw, prefix, phases):
    """Nonzero rows of one counter family, keyed by the name after prefix."""
    rows = {name[len(prefix):]: _sum(raw, name, phases) for name in raw.counters if name.startswith(prefix)}
    return {k: v for k, v in sorted(rows.items()) if v}


def translation_causes(raw, phases, classes):
    """Where the XLATE_* cycles go and why each TLB missed (HAS.md
    "Translation causes"). Misses are walks that filled, by the way the page
    last left that TLB; the walk cycles per fill divide a side's charged XLATE
    cycles by its fills (I: ITLB; D: DWALK + REPLAY + HELD)."""
    c = lambda name: _sum(raw, name, phases)  # noqa: E731
    out = {'charged': {k: _split(raw, f'xlate.{k}.', phases) for k in XLATE_SPLITS},
           'charged_by_priv': {k: _split(raw, f'xlate.priv.{k}.', phases) for k in XLATE_SPLITS},
           'misses': {}, 'miss_cause_share': {}, 'faults': {}, 'drops': {}, 'flushes': {}, 'cycles_per_fill': {}}
    for side in TLB_SIDES:
        table = {cause: {p: c(f'xlate.miss.{side}.{cause}.{p}') for p in PRIVS} for cause in MISS_CAUSES}
        fills = sum(sum(row.values()) for row in table.values())
        out['misses'][side] = dict(table, total=fills)
        out['miss_cause_share'][side] = {cause: _ratio(sum(table[cause].values()), fills) for cause in MISS_CAUSES}
        out['faults'][side] = {p: c(f'xlate.fault.{side}.{p}') for p in PRIVS}
        out['drops'][side] = {r: c(f'xlate.drop.{side}.{r}') for r in DROP_REASONS}
    for form in FLUSH_FORMS:
        count = c(f'xlate.flush.{form}')
        if count:
            lost_i, lost_d = c(f'xlate.flush.{form}.lost_i'), c(f'xlate.flush.{form}.lost_d')
            out['flushes'][form] = {'count': count, 'lost_i': lost_i, 'lost_d': lost_d,
                                    'lost_per_flush': _ratio(lost_i + lost_d, count)}
    data_cycles = sum(classes.get(k, 0) for k in ('CPI_XLATE_DWALK', 'CPI_XLATE_REPLAY', 'CPI_XLATE_HELD'))
    out['cycles_per_fill'] = {'i': _ratio(classes.get('CPI_XLATE_ITLB', 0), out['misses']['i']['total']),
                              'd': _ratio(data_cycles, out['misses']['d']['total'])}
    return out


HANDSHAKES = ('bp.cpu_fetch', 'bp.cpu_dcache', 'bp.icache_probe', 'bp.icache_mc_fetch', 'bp.dcache_mc_fill',
              'bp.dcache_mc_data', 'mc.sdram_req')


def phase_metrics(raw, phases, burst_beats=8, retained_lines=None):
    """Scalar metrics of a set of phase banks (one phase, or a whole run)."""
    c = lambda name: _sum(raw, name, phases)  # noqa: E731
    cycles = c('pmon.CYCLES')
    instret = c('pmon.INSTRET')
    classes = {name[4:]: _sum(raw, name, phases) for name in raw.counters if name.startswith('cpi.CPI_')}
    class_total = sum(classes.values())
    groups = defaultdict(int)
    for name, value in classes.items():
        groups[CPI_GROUPS.get(name, 'other')] += value
    stalls = {g: groups.get(g, 0) for g in STALL_GROUPS}
    dominant = max(stalls, key=lambda g: stalls[g]) if any(stalls.values()) else None
    m = {
        'cycles': cycles, 'instret': instret, 'ipc': _ratio(instret, cycles), 'cpi': _ratio(cycles, instret),
        'cpi_class_cycles': dict(sorted(classes.items())),
        'cpi_class_share': {k: _ratio(v, class_total) for k, v in sorted(classes.items())},
        'cpi_group_share': {k: _ratio(v, class_total) for k, v in sorted(groups.items())},
        'cpi_group_cpi': {k: _ratio(v, instret) for k, v in sorted(groups.items())},
        'dominant_stall_group': dominant,
        'stall_group_rank': [g for g in sorted(stalls, key=lambda g: -stalls[g]) if stalls[g]],
        'cpi_classification_exact': class_total == cycles,
        'tracker_mismatch': c('cpi.tracker_mismatch'),
        'traps': c('pmon.TRAP_ENTRY'), 'interrupts': c('pmon.INTERRUPT_ENTRY'),
        'branch_redirects': c('pmon.BRANCH_REDIRECT'), 'replays': c('core.replay'),
        'instret_by_priv': {p: c(f'core.instret.{p}') for p in 'msu'},
        'cycles_by_priv': {p: c(f'core.cycles.{p}') for p in 'msu'},
    }
    m['ifetch'] = {
        'qualified': c('ifetch.qualified'), 'buffer_hits': c('ifetch.buf_hit'),
        'buffer_hit_rate': _ratio(c('ifetch.buf_hit'), c('ifetch.qualified')),
        'buffer_evict_unused_rate': _ratio(c('ifetch.buf_evict_unused'), c('ifetch.buf_evict')),
        'redirect_target_hit_rate': _ratio(c('ifetch.redirect_target_hit'),
                                           c('ifetch.redirect_target_hit') + c('ifetch.redirect_target_miss')),
        'wait_cycles': c('ifetch.wait'),
    }
    m['icache'] = {
        'demand_lookups': c('ic.demand_lookup'), 'demand_hits': c('ic.demand_hit'),
        'demand_misses': c('ic.demand_miss'),
        'demand_hit_rate': _ratio(c('ic.demand_hit'), c('ic.demand_hit') + c('ic.demand_miss')),
        'refills': c('ic.refill'), 'probe_hits': c('ic.probe_hit'), 'far_reads': c('ic.far_read'),
        'far_read_sequential': _ratio(c('ic.far_read_seq'), c('ic.far_read')),
        'far_read_recent_rerequest': _ratio(c('ic.far_read_recent'), c('ic.far_read')),
        'invalidates': c('ic.invalidate'),
        'demand_blocked_owner_cycles': c('ic.demand_block_owner'),
        'demand_blocked_cache_cycles': c('ic.demand_block_cache'),
    }
    issued = c('pf.issue')
    m['prefetch'] = {
        'issued': issued, 'cache_hits': c('pf.cache_hit'), 'refills': c('pf.refill_required'),
        'inserted': c('pf.buffer_insert'), 'consumed': c('pf.consumed'), 'promoted': c('pf.promoted'),
        'evicted_unused': c('pf.evicted_unused') + c('pf.invalidated_unused'),
        'accuracy': _ratio(c('pf.consumed'), c('pf.buffer_insert')),
        'useful_rate': _ratio(c('pf.consumed') + c('pf.promoted'), issued),
        'unused_rate': _ratio(c('pf.evicted_unused') + c('pf.invalidated_unused'), c('pf.buffer_insert')),
        'demand_coverage': _ratio(c('pf.consumed'), c('pf.consumed') + c('ic.demand_lookup')),
        'demand_behind_speculation_cycles': c('ic.demand_behind_speculation'),
    }
    m['dcache'] = {
        'read_accesses': c('dc.read_access'), 'read_misses': c('dc.read_miss'),
        'read_miss_rate': _ratio(c('dc.read_miss'), c('dc.read_access')),
        'write_lookups': c('dc.write_lookup'), 'write_misses': c('dc.write_miss'),
        'write_miss_rate': _ratio(c('dc.write_miss'), c('dc.write_lookup')),
        'refills': c('dc.refill'), 'writebacks': c('dc.writeback'), 'merges': c('dc.same_line_merge'),
        'store_load_forwards': c('dc.store_load_forward'),
        'fence_cleans': c('dc.clean'), 'fence_clean_cycles': c('dc.clean_busy'),
        'fence_clean_writebacks': c('dc.clean_writeback'),
        'pte_reads': c('dc.pte_read'), 'pte_read_miss_rate': _ratio(c('dc.pte_read_miss'), c('dc.pte_read')),
        'admit_blocked_cycles': c('dc.admit_blocked'),
        'fill_sequential': _ratio(c('dc.fill_accept_seq'), c('dc.fill_accept')),
        'fill_recent_rerequest': _ratio(c('dc.fill_accept_recent'), c('dc.fill_accept')),
    }
    m['translation'] = {
        'itlb_accesses': c('pmon.ITLB_ACCESS'), 'itlb_misses': c('pmon.ITLB_MISS'),
        'itlb_miss_rate': _ratio(c('pmon.ITLB_MISS'), c('pmon.ITLB_ACCESS')),
        'dtlb_accesses': c('pmon.DTLB_ACCESS'), 'dtlb_misses': c('pmon.DTLB_MISS'),
        'dtlb_miss_rate': _ratio(c('pmon.DTLB_MISS'), c('pmon.DTLB_ACCESS')),
        'walk_attempts': c('pmon.WALK_ATTEMPT'), 'walk_active_cycles': c('pmon.WALK_ACTIVE'),
        'pte_retries': c('pmon.PTE_RETRY'), 'walks_fetch': c('mmu.walk.fetch'), 'walks_data': c('mmu.walk.data'),
        'megapage_leaves': c('mmu.eval1.leaf_megapage'), 'page_leaves': c('mmu.eval0.leaf_page'),
        'faults': c('mmu.eval1.fault') + c('mmu.eval0.fault'),
        'cpi_share': _ratio(groups.get('translation', 0), class_total),
    }
    reads = c('sdram.cmd.read')
    writes = c('sdram.cmd.write')
    controller_cycles = sum(c(f'sdram.phase.{k}') for k in ('idle','timing','data','refresh','other')) or cycles
    m['memory'] = {
        'mc_grants': {k: c(f'mc.grant.{k}') for k in ('fetch', 'fill', 'data', 'write')},
        'mc_forwards': {k: c(f'mc.forward.{k}') for k in ('fetch', 'fill', 'data')},
        'mc_busy': _ratio(c('mc.busy.cycles'), cycles),
        'mc_idle_with_work': _ratio(c('mc.idle_with_work'), cycles),
        'sdram_commands': {k: c(f'sdram.cmd.{k}') for k in ('read', 'write', 'activate', 'precharge', 'refresh')},
        'sdram_row_relation': {k: c(f'sdram.act.{k}') for k in ('row_same', 'row_conflict', 'row_first')},
        'sdram_controller_cycles': controller_cycles,
        'sdram_data_bus_utilization': _ratio(burst_beats * (reads + writes), controller_cycles),
        'sdram_busy': _ratio(c('sdram.busy.cycles'), controller_cycles),
        'sdram_refresh_share': _ratio(c('sdram.phase.refresh'), controller_cycles),
        'sdram_blocked_refresh_cycles': c('mc.sdram_blocked.refresh'),
        'sdram_blocked_busy_cycles': c('mc.sdram_blocked.busy'),
        'line_bytes_per_cycle': _ratio(16 * (reads + writes), cycles),
        'turnarounds': c('sdram.turnaround.wr_to_rd') + c('sdram.turnaround.rd_to_wr'),
    }
    kilo = instret / 1000 if instret else 0
    mpki = lambda value: _ratio(value, kilo)  # noqa: E731
    m['mpki'] = {
        'fetch_buffer_miss': mpki(c('ic.demand_lookup')), 'icache_demand_miss': mpki(c('ic.demand_miss')),
        'icache_refill': mpki(c('ic.refill')), 'dcache_read_miss': mpki(c('dc.read_miss')),
        'dcache_write_miss': mpki(c('dc.write_miss')), 'dcache_writeback': mpki(c('dc.writeback')),
        'itlb_miss': mpki(c('pmon.ITLB_MISS')), 'dtlb_miss': mpki(c('pmon.DTLB_MISS')),
        'walk_attempt': mpki(c('pmon.WALK_ATTEMPT')),
        'sdram_line_transfer': mpki(c('sdram.cmd.read') + c('sdram.cmd.write')),
    }
    capacities = dict(OCCUPANCIES, **{'ifetch.buf_lines': retained_lines})
    m['occupancy'] = {name: _occupancy(raw, name, phases, cap) for name, cap in capacities.items()}
    m['backpressure'] = {}
    for name in HANDSHAKES:
        valid = c(f'{name}.valid')
        blocked = c(f'{name}.blocked.cycles')
        m['backpressure'][name] = {
            'valid_cycles': valid, 'accepted': c(f'{name}.accept'), 'blocked_cycles': blocked,
            'blocked_fraction_of_valid': _ratio(blocked, valid), 'blocked_fraction_of_time': _ratio(blocked, cycles),
            'idle_ready_fraction': _ratio(c(f'{name}.ready_idle'), cycles),
            'blocked_runs': c(f'{name}.blocked.runs'),
        }
    chains = {}
    for kind in ('dmiss', 'fetch', 'admit'):
        entries = {name.split('.', 2)[2]: _sum(raw, name, phases) for name in raw.counters
                   if name.startswith(f'chain.{kind}.')}
        total = sum(entries.values())
        chains[kind] = {k: _ratio(v, total) for k, v in sorted(entries.items())}
        chains[kind]['cycles'] = total
    m['stall_chain'] = chains
    m['translation_causes'] = translation_causes(raw, phases, classes)
    m['frontend_causes'] = {k: _split(raw, f'fe.{k}.', phases) for k in FRONTEND_SPLITS}
    return m


HISTOGRAMS = ('dc.read_hold.len', 'dc.fill_latency', 'dtq.entry_life', 'dtq.store_miss_life',
              'ic.demand_owner_life', 'ic.prefetch_owner_life', 'ifetch.wait.len', 'mmu.walk_latency.fetch',
              'mmu.walk_latency.data', 'mc.latency.fetch', 'mc.latency.fill', 'mc.latency.data',
              'mc.queue_wait.fetch', 'mc.queue_wait.fill', 'mc.queue_wait.data', 'mc.read_service',
              'mc.write_service', 'sdram.read_first_data', 'ifetch.hit_slot', 'ifetch.evict_words_used',
              'sdram.act_bank', 'core.trap_cause')


def summarize(raw, phase_names, run_facts=None, identity=None, weights=None):
    """Per-phase and whole-run summary in the stable schema.

    Phase 15 (warmup) is reported but never part of a measured aggregate.
    weights (phase name -> instruction share) turns the window phases into a
    weighted whole-run estimate (CPI is the instruction-weighted mean)."""
    measured = [p for p in raw.phases() if p != WARMUP_PHASE]
    retained_lines = retained_capacity(raw, identity)
    burst_beats = (identity or {}).get('sdram_timing', {}).get('SDRAM_BURST_BEATS', 8)
    summary = {'schema': SUMMARY_SCHEMA, 'identity': identity or {}, 'run': run_facts or {},
               'phases': {}, 'phase_entry': {}, 'histograms': {}}
    for phase in raw.phases():
        name = phase_names.get(phase, f'phase{phase}')
        summary['phases'][name] = phase_metrics(raw, [phase], burst_beats, retained_lines)
        if phase in raw.phase_entry:
            summary['phase_entry'][name] = {'cycle': raw.phase_entry[phase][0],
                                            'instret': raw.phase_entry[phase][1]}
    # Phase spans [start, end) in run cycles: the next entry ends a phase; the
    # last ends at the dump (R cycles) when the run recorded it.
    entries = sorted((cycle, phase) for phase, (cycle, _instret) in raw.phase_entry.items())
    for k, (cycle, phase) in enumerate(entries):
        end = entries[k + 1][0] if k + 1 < len(entries) else raw.rtl.get('cycles')
        summary['phase_entry'][phase_names.get(phase, f'phase{phase}')]['end_cycle'] = end
    summary['total'] = phase_metrics(raw, measured, burst_beats, retained_lines)
    for hist in sorted(set(HISTOGRAMS) | set(raw.hist_kind)):
        if hist.endswith('.occ') or hist.endswith('.len') and hist not in HISTOGRAMS:
            continue
        summary['histograms'][hist] = {'total': hist_summary(raw, hist, measured)}
        for phase in measured:
            summary['histograms'][hist][phase_names.get(phase, f'phase{phase}')] = \
                hist_summary(raw, hist, [phase])
    if weights:
        summary['weighted_total'] = weighted_total(summary, weights)
    return summary


def weighted_total(summary, weights):
    """Instruction-weighted whole-run estimate from per-phase window metrics."""
    used = {p: w for p, w in weights.items() if p in summary['phases'] and summary['phases'][p]['instret']}
    norm = sum(used.values())
    if not norm:
        return {}
    cpi = sum(w / norm * summary['phases'][p]['cpi'] for p, w in used.items())
    groups = defaultdict(float)
    for p, w in used.items():
        for g, value in summary['phases'][p]['cpi_group_cpi'].items():
            groups[g] += w / norm * (value or 0.0)
    stalls = {g: groups.get(g, 0.0) for g in STALL_GROUPS}
    return {'phases': sorted(used), 'weight_coverage': norm, 'cpi': cpi, 'ipc': 1 / cpi if cpi else None,
            'cpi_group_cpi': dict(sorted(groups.items())),
            'cpi_group_share': {g: v / cpi for g, v in sorted(groups.items())} if cpi else {},
            'dominant_stall_group': max(stalls, key=lambda g: stalls[g]) if any(stalls.values()) else None,
            'stall_group_rank': [g for g in sorted(stalls, key=lambda g: -stalls[g]) if stalls[g] > 0]}


def merge_raw(raws):
    """Combine several window runs (each a Raw) into one Raw: counters add."""
    merged = Raw()
    for raw in raws:
        for name, table in raw.counters.items():
            for phase, value in table.items():
                merged.counters[name][phase] += value
        for name, table in raw.hist.items():
            for phase, bins in table.items():
                for index, value in bins.items():
                    merged.hist[name][phase][index] += value
        for name, kind in raw.hist_kind.items():
            merged.hist_kind.setdefault(name, kind)
        for name, table in raw.hist_stats.items():
            for phase, stats in table.items():
                target = merged.hist_stats[name][phase]
                target[0] += stats[0]
                target[1] += stats[1]
                target[2] = max(target[2], stats[2])
    return merged


# Monitor totals that must equal an independent RTL or SDRAM-model counter
# over a run counted from reset (RTL counters are 32-bit and wrap).
RTL_EQUALITIES = (
    ('ifetch.qualified', 'icache.hit_count'), ('ic.demand_lookup', 'icache.miss_count'),
    ('ic.refill', 'icache.fill_count'), ('ic.refill_prefetch', 'icache.prefetch_fill_count'),
    ('pf.consumed', 'icache.prefetch_hit_count'),
    ('ifetch.wait', 'icache.demand_wait_count'), ('ic.invalidate', 'icache.invalidate_count'),
    ('dc.writeback', 'dcache.evict_count'), ('dc.refill', 'dcache.fill_count'),
    ('mc.grant.fetch', 'mc.fetch_read_count'), ('mc.grant.data', 'mc.data_read_count'),
    ('mc.grant.fill', 'mc.fill_read_count'), ('mc.grant.write', 'mc.write_count'),
    ('mc.post.line_write', 'mc.line_write_count'), ('mc.wb_merge', 'mc.write_merge_count'),
    ('sdram.cmd.refresh', 'model.refreshes'), ('sdram.cmd.read', 'model.reads'),
    ('sdram.cmd.write', 'model.writes'),
)


def consistency(raw, from_reset, burst_beats=8):
    """Conservation checks of one raw run; RTL equalities only from reset."""
    if burst_beats not in (4, 8):
        raise ValueError("SDRAM burst must be BL4 or BL8")
    checks = []

    def add(name, got, expected):
        checks.append({'check': name, 'got': got, 'expected': expected, 'pass': got == expected})

    for phase in raw.phases():
        cycles = raw.counters.get('pmon.CYCLES', {}).get(phase, 0)
        classes = sum(t.get(phase, 0) for n, t in raw.counters.items() if n.startswith('cpi.CPI_'))
        add(f'cpi classes sum == cycles (phase {phase})', classes, cycles)
        if any(n.startswith('xlate.') for n in raw.counters):
            # Exact: the sub-tag rides the class tag, every 4-bit code is named
            for split, cls in list(XLATE_SPLITS.items()) + [(f'priv.{k}', v) for k, v in XLATE_SPLITS.items()]:
                parts = sum(t.get(phase, 0) for n, t in raw.counters.items() if n.startswith(f'xlate.{split}.'))
                add(f'xlate.{split}.* == {cls} (phase {phase})', parts, raw.counters.get(f'cpi.{cls}', {}).get(phase, 0))
            for split, cls in FRONTEND_SPLITS.items():
                parts = sum(t.get(phase, 0) for n, t in raw.counters.items() if n.startswith(f'fe.{split}.'))
                add(f'fe.{split}.* == {cls} (phase {phase})', parts, raw.counters.get(f'cpi.{cls}', {}).get(phase, 0))
        for name in OCCUPANCIES:
            stats = raw.hist_stats.get(f'{name}.occ', {}).get(phase)
            if stats:
                add(f'{name} occupancy samples == cycles (phase {phase})', stats[0], cycles)
    add('cpi tracker mismatches', sum(raw.counters.get('cpi.tracker_mismatch', {}).values()), 0)
    total = lambda name: sum(raw.counters.get(name, {}).values())  # noqa: E731
    if any(n.startswith('xlate.') for n in raw.counters):
        # Every accepted walk fills, faults or is dropped; one walk can be in
        # flight at each counting edge (the end of a run from reset; both
        # edges of a window)
        slack = 1
        for side, start in (('i', 'mmu.walk.fetch'), ('d', 'mmu.walk.data')):
            outcomes = sum(total(n) for n in raw.counters if n.startswith((f'xlate.miss.{side}.',
                           f'xlate.fault.{side}.', f'xlate.drop.{side}.')))
            started = total(start)
            low = 0 if from_reset else -slack
            checks.append({'check': f'{side}-side walks started == fills + faults + drops up to one walk in flight '
                                    'at each counting edge', 'got': outcomes, 'expected': started, 'slack': slack,
                           'pass': low <= started - outcomes <= slack})
    reads, writes = total('sdram.cmd.read'), total('sdram.cmd.write')
    if 'sdram.data_beats' in raw.counters:
        # The recorded SDRAM profile fixes the beats per column command; an operation can straddle each
        # counting edge (one at a dump cutoff from reset, one per window edge)
        slack = burst_beats * (1 if from_reset else 2)
        beats = total('sdram.data_beats')
        checks.append({'check': f'SDRAM data beats == {burst_beats} x column commands up to the operations at the '
                                'counting edges', 'got': beats, 'expected': burst_beats * (reads + writes),
                       'slack': slack, 'pass': abs(beats - burst_beats * (reads + writes)) <= slack})
    if from_reset and raw.rtl:
        for monitor, rtl in RTL_EQUALITIES:
            if rtl in raw.rtl:
                add(f'{monitor} == RTL {rtl}', total(monitor) % (1 << 32), raw.rtl[rtl] % (1 << 32))
        add('instret + trap retirements == retire_count',
            total('pmon.INSTRET') + total('cpi.CPI_TRAP_RETIRE'), raw.rtl.get('retire_count'))
        # The MC has one SDRAM operation in flight at a time; the closed-row
        # controller issues ACTIVATE (a cycle or more after the grant), then one
        # column command. A dump cutoff can fall in either stage of that single
        # operation: granted but not yet activated (grants = ACT + 1 = columns
        # + 1), or activated but not yet column-commanded (grants = ACT =
        # columns + 1). Each count is otherwise equal.
        grants = sum(total(f'mc.grant.{k}') for k in ('fetch', 'fill', 'data', 'write'))
        activates = total('sdram.cmd.activate')
        columns = reads + writes
        stage = {(0, 0): 'none', (1, 0): 'granted, not yet activated',
                 (0, 1): 'activated, not yet column-commanded'}.get((grants - activates, activates - columns))
        checks.append({'check': 'MC grants / SDRAM ACTIVATE / column commands agree up to one operation '
                                'in flight at the dump cutoff',
                       'got': [grants, activates, columns], 'expected': 'grants - ACT and ACT - columns in '
                       '{(0,0), (1,0), (0,1)}', 'in_flight_at_dump': stage, 'pass': stage is not None})
    return {'checks': checks, 'pass': all(c['pass'] for c in checks)}


# Record type names: one table, owned by the trace reader
from src.nand2linux.tools.n2l_perf_trace import EVENT_TYPES  # noqa: E402


def decode_events(data):
    """events.bin -> records (cycle is the low 32 bits of the cycle counter)."""
    import struct
    records = []
    for offset in range(0, len(data) - len(data) % 16, 16):
        cycle, packed, address, aux = struct.unpack_from('<IIII', data, offset)
        kind = packed >> 24
        records.append({'cycle': cycle, 'type': EVENT_TYPES[kind] if kind < len(EVENT_TYPES) else kind,
                        'phase': (packed >> 20) & 15, 'id': packed & 0xFFFF, 'address': address, 'aux': aux})
    return records


def decode_retire(data, symbols=None):
    """retire.bin -> records; symbols: sorted [(address, name)] for attribution."""
    import bisect
    import struct
    records = []
    starts = [a for a, _ in symbols] if symbols else []
    for offset in range(0, len(data) - len(data) % 20, 20):
        cycle, pc, instruction, flags, mem = struct.unpack_from('<IIIII', data, offset)
        record = {'cycle': cycle, 'pc': pc, 'instruction': instruction, 'priv': flags >> 30,
                  'trap': (flags >> 29) & 1, 'mem_valid': (flags >> 28) & 1, 'mem_write': (flags >> 27) & 1,
                  'phase': (flags >> 23) & 15, 'mem_addr': mem}
        if symbols:
            index = bisect.bisect_right(starts, pc) - 1
            record['symbol'] = symbols[index][1] if index >= 0 else None
        records.append(record)
    return records


def miss_lifetimes(events):
    """Reconstruct D-side miss lifetimes: miss -> MC enqueue -> grant -> SDRAM
    read -> MC response -> CPU resume, matched by line address in order."""
    open_misses = {}
    lifetimes = []
    for record in events:
        line = record['address'] & ~0xF
        kind = record['type']
        if kind == 'dc_miss':
            open_misses.setdefault(line, {'line': line, 'miss': record['cycle']})
        elif kind == 'mc_enq' and record['id'] >> 8 == 3 and line in open_misses:
            open_misses[line].setdefault('mc_enqueue', record['cycle'])
        elif kind == 'mc_grant' and line in open_misses and (record['id'] >> 8) & 1:   # fill pick (id[8])
            open_misses[line].setdefault('mc_grant', record['cycle'])
        elif kind == 'mc_done' and line in open_misses and record['id'] >> 8 == 3:
            entry = open_misses.pop(line)
            entry['mc_response'] = record['cycle']
            lifetimes.append(entry)
        elif kind == 'cpu_resume' and lifetimes and lifetimes[-1]['line'] == line:
            lifetimes[-1]['cpu_resume'] = record['cycle']
            lifetimes[-1]['blocked_cycles'] = record['aux']
    return lifetimes


def distribution_distance(a, b):
    """Total-variation distance between two histograms' normalized bins (0..1)."""
    total_a = sum(a.values())
    total_b = sum(b.values())
    if not total_a or not total_b:
        return None
    keys = set(a) | set(b)
    return 0.5 * sum(abs(a.get(k, 0) / total_a - b.get(k, 0) / total_b) for k in keys)


KEY_METRICS = (
    ('ipc', ('ipc',)), ('cpi', ('cpi',)),
    ('ifetch.buffer_hit_rate', ('ifetch', 'buffer_hit_rate')),
    ('icache.demand_hit_rate', ('icache', 'demand_hit_rate')),
    ('prefetch.accuracy', ('prefetch', 'accuracy')),
    ('dcache.read_miss_rate', ('dcache', 'read_miss_rate')),
    ('dcache.write_miss_rate', ('dcache', 'write_miss_rate')),
    ('translation.itlb_miss_rate', ('translation', 'itlb_miss_rate')),
    ('translation.dtlb_miss_rate', ('translation', 'dtlb_miss_rate')),
    ('translation.cpi_share', ('translation', 'cpi_share')),
    ('translation_causes.cycles_per_fill.i', ('translation_causes', 'cycles_per_fill', 'i')),
    ('translation_causes.cycles_per_fill.d', ('translation_causes', 'cycles_per_fill', 'd')),
    ('memory.mc_busy', ('memory', 'mc_busy')),
    ('memory.sdram_data_bus_utilization', ('memory', 'sdram_data_bus_utilization')),
)


def _get(metrics, path):
    value = metrics
    for key in path:
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    return value


def check_same_work(a, b):
    """Raise unless two summaries ran the same work (schema, image, workload,
    tier, windows and phase table); shared by `compare` and the per-PR
    performance-history record."""
    for side, summary in (('a', a), ('b', b)):
        check_schema(summary, side)
    problems = []
    ida, idb = a.get('identity', {}), b.get('identity', {})
    for key in ('measurement',):
        left, right = a['identity'].get(key), b['identity'].get(key)
        if (left is None) != (right is None):
            raise ValueError('refusing to compare legacy and qualified measurement work')
        if left and (left.get('schema'), left.get('inputs_sha256'), left.get('tools_sha256')) != (right.get('schema'), right.get('inputs_sha256'), right.get('tools_sha256')):
            raise ValueError('refusing to compare different qualified measurement inputs')
    for key in ('image', 'workload', 'tier', 'windows', 'phase_table', 'seed'):
        if ida.get(key) != idb.get(key):
            problems.append(f'{key} differs')
    if problems:
        raise ValueError('refusing to compare runs of different work: ' + ', '.join(problems))


def compare(a, b):
    """A/B comparison of two summaries that ran the same work."""
    check_same_work(a, b)
    ida, idb = a.get('identity', {}), b.get('identity', {})
    report = {'schema': 'n2l-perf-compare/1', 'a': ida.get('label'), 'b': idb.get('label'), 'phases': {}}
    for phase in sorted(set(a['phases']) & set(b['phases'])):
        pa, pb = a['phases'][phase], b['phases'][phase]
        if not pa['instret'] or not pb['instret']:
            continue
        entry = {'instret': [pa['instret'], pb['instret']],
                 'instret_relative_difference': (pb['instret'] - pa['instret']) / pa['instret']}
        for label, path in KEY_METRICS:
            va, vb = _get(pa, path), _get(pb, path)
            entry[label] = {'a': va, 'b': vb, 'delta': None if va is None or vb is None else vb - va,
                            'relative': None if not va or vb is None else (vb - va) / va}
        entry['cpi_group_cpi_delta'] = {g: (pb['cpi_group_cpi'].get(g) or 0) - (pa['cpi_group_cpi'].get(g) or 0)
                                        for g in sorted(set(pa['cpi_group_cpi']) | set(pb['cpi_group_cpi']))}
        entry['ipc_direction'] = _direction(pa['ipc'], pb['ipc'])
        report['phases'][phase] = entry
    if a.get('weighted_total') and b.get('weighted_total'):
        report['weighted_ipc'] = [a['weighted_total']['ipc'], b['weighted_total']['ipc']]
        report['weighted_ipc_direction'] = _direction(a['weighted_total']['ipc'], b['weighted_total']['ipc'])
    return report


def _direction(a, b, tolerance=0.005):
    if a is None or b is None:
        return None
    if abs(b - a) <= tolerance * a:
        return 'same'
    return 'b_faster' if b > a else 'a_faster'


COMMON_IDENTITY = ('image', 'workload', 'phase_table')
RUN_IDENTITY = ('git_sha', 'source_dirty', 'profile', 'tier', 'seed', 'simulator', 'windows', 'reused_build')


def convergence_inputs(tiers, ab=None):
    """Schema and identity of every compared run; mixing incompatible runs fails."""
    inputs = {}
    for tier, summary in tiers.items():
        check_schema(summary, tier)
        ident = summary.get('identity', {})
        inputs[tier] = {'schema': summary['schema'], **{k: ident.get(k) for k in COMMON_IDENTITY + RUN_IDENTITY}}
    reference = inputs['long']
    for tier, entry in inputs.items():
        for key in COMMON_IDENTITY:
            if entry[key] != reference[key]:
                raise ValueError(f'{tier} ran different work than long: {key} differs')
        if entry['profile'] != reference['profile']:
            raise ValueError(f'{tier} profile {entry["profile"]} != long profile {reference["profile"]}')
    if ab:
        for tier, comparison in ab.items():
            if comparison.get('schema') != 'n2l-perf-compare/1':
                raise ValueError(f'A/B {tier}: compare schema {comparison.get("schema")!r}')
            inputs[f'ab_{tier}'] = {'schema': comparison['schema'], 'a': comparison.get('a'),
                                    'b': comparison.get('b')}
    return inputs


# Long stall groups whose CPI is within this fraction of the top group are a
# tie; phases below this share of the windowed instructions are reported but do
# not gate (they are cold-start dominated in Long itself).
TIE_BAND = 0.10
MIN_PHASE_SHARE = 0.02


def convergence(tiers, ab=None, histograms=('dc.read_hold.len', 'mc.latency.fetch', 'mc.latency.fill',
                                            'mmu.walk_latency.data', 'ifetch.wait.len')):
    """tiers: {'long': summary, 'standard': summary, 'fast': summary}.

    ab: optional {tier: compare-report} of the same A/B pair in every tier.
    The engineering-conclusion checks are: the same dominant stall group and
    the same top-3 stall ranking per phase (and for the weighted run), and the
    same A/B IPC direction per phase and overall."""
    long = tiers['long']
    inputs = convergence_inputs(tiers, ab)
    phases = [p for p in long['phases'] if p not in ('warmup', 'firmware') and long['phases'][p]['instret']]
    long_instret = sum(long['phases'][p]['instret'] for p in phases)
    report = {'schema': CONVERGENCE_SCHEMA, 'tiers': sorted(tiers), 'inputs': inputs, 'phases': {}, 'checks': [],
              'warmup_bias': ('Window tiers restore architectural snapshots with cold caches, TLBs, '
                              'fetch buffer and predictors-free pipeline; each window first retires its '
                              'warmup instructions in phase 15 (excluded). Residual cold-start misses '
                              'bias window miss rates upward relative to the continuous Long run.')}
    for phase in phases:
        row = {}
        reference = long['phases'][phase]
        for tier, summary in tiers.items():
            metrics = summary['phases'].get(phase)
            if not metrics or not metrics['instret']:
                continue
            values = {}
            for label, path in KEY_METRICS:
                value = _get(metrics, path)
                ref = _get(reference, path)
                values[label] = {'value': value,
                                 'abs_diff': None if value is None or ref is None else value - ref,
                                 'rel_diff': None if not ref or value is None else (value - ref) / ref}
            values['dominant_stall_group'] = metrics['dominant_stall_group']
            values['stall_group_rank'] = metrics['stall_group_rank'][:3]
            values['cpi_group_share'] = metrics['cpi_group_share']
            dist = {}
            for hist in histograms:
                ha = _get(summary, ('histograms', hist, phase))
                hl = _get(long, ('histograms', hist, phase))
                if ha and hl:
                    dist[hist] = {'tv_distance': distribution_distance(
                        {int(k): v for k, v in ha['counts'].items()}, {int(k): v for k, v in hl['counts'].items()}),
                        'p50': [ha['p50'], hl['p50']], 'p95': [ha['p95'], hl['p95']]}
            values['histograms_vs_long'] = dist
            row[tier] = values
        report['phases'][phase] = row
        for tier in row:
            if tier == 'long':
                continue
            long_cpi = reference['cpi_group_cpi']
            top = row['long']['dominant_stall_group']
            mine = row[tier]['dominant_stall_group']
            # Long cannot separate groups within the tie band: either is the
            # same engineering conclusion.
            tie = (long_cpi.get(mine) or 0) >= (1 - TIE_BAND) * (long_cpi.get(top) or 0)
            share = reference['instret'] / long_instret if long_instret else 0
            # Top-3 set: every group the tier ranks in its top three is in
            # Long's top three or ties Long's third group within the band.
            long_rank = reference['stall_group_rank']
            third = (long_cpi.get(long_rank[2]) or 0) if len(long_rank) >= 3 else 0
            top3_ok = all(g in long_rank[:3] or (long_cpi.get(g) or 0) >= (1 - TIE_BAND) * third
                          for g in row[tier]['stall_group_rank'][:3])
            report['checks'].append({'check': 'top3_stall_groups', 'phase': phase, 'tier': tier,
                                     'pass': top3_ok, 'gating': share >= MIN_PHASE_SHARE,
                                     'tier_value': row[tier]['stall_group_rank'][:3], 'long_value': long_rank[:3]})
            report['checks'].append({'check': 'dominant_stall_group', 'phase': phase, 'tier': tier,
                                     'pass': mine == top or tie, 'tie': mine != top and tie,
                                     'gating': share >= MIN_PHASE_SHARE, 'phase_instret_share': share,
                                     'tier_value': mine, 'long_value': top})
    for tier, summary in tiers.items():
        if tier == 'long' or not summary.get('weighted_total'):
            continue
        weighted = summary['weighted_total']
        long_total = long.get('weighted_total') or long['total']
        report['checks'].append({'check': 'weighted_dominant_stall_group', 'phase': 'all', 'tier': tier,
                                 'pass': weighted['dominant_stall_group'] == long_total['dominant_stall_group'],
                                 'tier_value': weighted['dominant_stall_group'],
                                 'long_value': long_total['dominant_stall_group']})
        report.setdefault('weighted', {})[tier] = {'ipc': weighted['ipc'], 'long_ipc': long_total['ipc'],
                                                    'rel_diff': (weighted['ipc'] - long_total['ipc']) / long_total['ipc']}
    if ab:
        for tier, comparison in ab.items():
            if tier == 'long':
                continue
            for phase, entry in comparison['phases'].items():
                ref = ab['long']['phases'].get(phase)
                if not ref:
                    continue
                share = (long['phases'][phase]['instret'] / long_instret) if phase in long['phases'] and long_instret else 0
                report['checks'].append({'check': 'ab_ipc_direction', 'phase': phase, 'tier': tier,
                                         'gating': share >= MIN_PHASE_SHARE,
                                         'pass': entry['ipc_direction'] == ref['ipc_direction'],
                                         'tier_value': entry['ipc_direction'], 'long_value': ref['ipc_direction']})
            if 'weighted_ipc_direction' in comparison:
                ref = ab['long'].get('weighted_ipc_direction') or ab['long'].get('total_ipc_direction')
                report['checks'].append({'check': 'ab_weighted_ipc_direction', 'phase': 'all', 'tier': tier,
                                         'pass': comparison['weighted_ipc_direction'] == ref,
                                         'tier_value': comparison['weighted_ipc_direction'], 'long_value': ref})
    report['all_pass'] = all(c['pass'] for c in report['checks'] if c.get('gating', True))
    return report


def format_number(value):
    if value is None:
        return '-'
    if isinstance(value, float):
        if math.isnan(value):
            return '-'
        return f'{value:.4g}'
    return str(value)


def convergence_markdown(report):
    lines = ['# n2l performance tier convergence', '', report['warmup_bias'], '']
    for phase, row in report['phases'].items():
        lines += [f'## {phase}', '', '| metric | ' + ' | '.join(row) + ' |',
                  '| --- | ' + ' | '.join('---' for _ in row) + ' |']
        for label, _ in KEY_METRICS:
            cells = []
            for tier in row:
                entry = row[tier][label]
                cell = format_number(entry['value'])
                if tier != 'long' and entry['rel_diff'] is not None:
                    cell += f' ({entry["rel_diff"]:+.1%})'
                cells.append(cell)
            lines.append(f'| {label} | ' + ' | '.join(cells) + ' |')
        lines.append('| dominant stall | ' + ' | '.join(row[t]['dominant_stall_group'] or '-' for t in row) + ' |')
        lines.append('| top-3 stalls | ' + ' | '.join(', '.join(row[t]['stall_group_rank']) for t in row) + ' |')
        lines.append('')
    lines += ['## Engineering-conclusion checks', '',
              f'Tie band {TIE_BAND:.0%} of the Long top-group CPI; phases under {MIN_PHASE_SHARE:.0%} of the '
              'windowed instructions are informational.', '',
              '| check | phase | tier | tier | long | result |', '| --- | --- | --- | --- | --- | --- |']
    for check in report['checks']:
        result = 'PASS' if check['pass'] else 'FAIL'
        if check.get('tie'):
            result += ' (tie)'
        if not check.get('gating', True):
            result += ' (informational)'
        lines.append(f"| {check['check']} | {check['phase']} | {check['tier']} | {check['tier_value']} | "
                     f"{check['long_value']} | {result} |")
    lines += ['', f"All checks pass: {report['all_pass']}", '']
    return '\n'.join(lines)
