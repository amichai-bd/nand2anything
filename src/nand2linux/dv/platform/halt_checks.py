"""Architectural halt/resume equivalence, observed only through public ports."""
import json
from pathlib import Path
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer
from src.nand2linux.dv.platform.cpu_source import launch as launch_cpu_source
from .linux_driver import load_words, retire, until_pc
from .test_linux_extensions import compile_program
from .halt_placement import PlacementSpec, classify, line_offset


def effects(record):
    """Compare defined architectural payloads, not unused record fields."""
    r = record
    return (r['pc'], r['instruction'], r['priv'],
            (r['trap_cause'],) if r['trap'] else (),
            (r['rf_rd'], r['rf_data']) if r['rf_write_en'] else (),
            (r['mem_write'], r['mem_addr'], r['mem_byte_en'],
             r['mem_wdata'] if r['mem_write'] else r['mem_rdata']) if r['mem_valid'] else (),
            (r['csr_addr'], r['csr_write'], r['csr_rdata'], r['csr_wdata'])
            if r['csr_valid'] else ())


async def run_case(dut, words, stop, delay, bound=500):
    # `bound` is the retained 500-cycle budget plus the platform's start-up
    # allowance (SDRAM power-up and cache misses on the cached system).
    await load_words(dut, words)
    records = []
    trigger = None
    requested = False
    acknowledged = False
    held = 0
    frozen_retired = None
    for cycle in range(bound):
        if delay is not None and trigger is not None and cycle == trigger + delay + 1:
            await launch_cpu_source(dut,halt=1)
            requested = True
        if held == 7:
            await launch_cpu_source(dut,halt=0)
        await FallingEdge(dut.clk)
        # Retire is a combinational Q104 payload consumed on the rising edge.
        # Sample after stimulus settles, before that edge: post-edge sampling
        # would miss the frozen Q104 slot that commits on the resume edge.
        await Timer(1, unit='ns')
        await ReadOnly()
        count_before = int(dut.retire_count.value)
        r = retire(dut) if int(dut.retire_valid.value) else None
        if int(dut.halted.value):
            assert requested
            assert not int(dut.retire_valid.value), 'retirement during acknowledged halt'
            if not acknowledged:
                acknowledged = True
                frozen_retired = int(dut.retire_count.value)
            assert int(dut.retire_count.value) == frozen_retired
            held += 1
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.retire_count.value) == count_before + (r is not None)
        if r is not None:
            records.append(r)
            if (r['mem_valid'] and r['mem_write'] and r['mem_addr'] == 0x80002000
                    and r['instruction'] & 0x7f == 0x23):
                assert trigger is None, 'trigger store retired twice'
                trigger = cycle
            if r['pc'] == stop:
                assert delay is None or (acknowledged and held == 7)
                signatures = [r['mem_wdata'] for r in records if r['mem_valid']
                              and r['mem_write'] and r['mem_addr'] == 0x80003000]
                assert signatures == [0x600d0060], records
                return records
    raise AssertionError(f'halt/resume timeout delay={delay} records={records}')


# Placements the cached system adds (wiki/src/nand2linux/platform/DV.md "Halt/resume
# redirect regression"). Each is (name, setup, body, witness). The body carries a
# `place:` label on the access whose service the halt request must overlap; the
# request launches just after the CPU edge committing the instruction before
# `place`, using the qualified virtual source, so the labelled access is in the
# pipeline when the request arrives and the acknowledgement must wait for it.
# `witness` builds the address-qualified halt_placement.PlacementSpec from the
# program's symbols: the SDRAM model's public command record must show the
# exact expected burst (type and 16-byte line) inside the documented window.
#   miss-load / miss-use  a data-cache fill READ of the dedicated `data` line
#                         while the request waits for acknowledgement. The line
#                         holds known words and sits 256 zero bytes away from
#                         any code on both sides, so no instruction fetch or
#                         fetch-buffer prefetch touches it: a read of that line
#                         is the labelled load's miss, not a refill (the model
#                         record cannot tell instruction from data reads by
#                         itself; the address separation does).
#   drain                 five stores into one 4-way set (4 KiB apart, a
#                         multiple of the way size in both the 64-set and the
#                         256-set geometry; explicit bases: the store immediate
#                         is signed 12-bit);
#                         the fifth allocates and evicts a dirty line. Between
#                         the request and the release the record must show the
#                         fill READ of the fifth store's line and a WRITE of one
#                         of the four dirty candidate lines of that set (the
#                         victim depends on the cache's replacement state; the
#                         matched line is recorded). The hold extends beyond the
#                         seven cycles, bounded, until both are seen. A WRITE
#                         event is the accepted column command: service
#                         initiated, not eight beats completed nor memory drained.
# The same programs also run through the matrix (request 0..2 cycles after the
# trigger store, 7 held cycles) for effect equivalence; the matrix does not by
# itself prove the overlap, the placement runs do.
DATA_LINE = ('.skip 256\n.balign 16\ndata: .word 0x0055aa11, 0x22334455, 0x66778899, 0xaabbccdd\n.skip 256')
CACHE_CASES = [
    ('miss-load', '',
     'la t3,data\nplace: lw t2,0(t3)\naddi t5,zero,1\naddi t5,t5,1\nli t4,0x0055aa11\nbeq t2,t4,pass\nj fail\n' + DATA_LINE,
     'miss'),
    ('miss-use', '',
     'la t3,data\nli t4,0x0055aa11\nplace: lw t2,0(t3)\nbeq t2,t4,pass\nj fail\n' + DATA_LINE,
     'miss'),
    ('drain', '',
     'li t3,0x80004000\nsw t0,0(t3)\nli t3,0x80005000\nsw t0,0(t3)\nli t3,0x80006000\nsw t0,0(t3)\n'
     'li t3,0x80007000\nplace: sw t0,0(t3)\nj pass\nj fail',
     'drain'),
]
DRAIN_FILL = 0x80007000
DRAIN_VICTIMS = (0x80002000, 0x80004000, 0x80005000, 0x80006000)
PLACEMENT_HOLD = 7
SIGNATURE = 0x600d0060


def placement_spec(witness, marks):
    if witness == 'miss':
        return PlacementSpec(pending_read_lines=(line_offset(marks['data']),))
    return PlacementSpec(fill_read_lines=(line_offset(DRAIN_FILL),),
                         victim_write_lines=tuple(line_offset(a) for a in DRAIN_VICTIMS))


def signatures(records):
    return [r['mem_wdata'] for r in records if r['mem_valid'] and r['mem_write'] and r['mem_addr'] == 0x80003000]


def sample_event(dut, events, cycle):
    """Append the model's command sampled this cycle, if the count stepped."""
    count = int(dut.sdram_event_count.value)
    last = events[-1][0] if events else None
    if last is None or count != last:
        if last is not None and count != last + 1:
            raise AssertionError(f'SDRAM command count stepped {last} -> {count} within one clock')
        events.append((count, cycle, bool(int(dut.sdram_event_write.value)), int(dut.sdram_event_offset.value)))
    return count


async def run_placement(dut, words, stop, request_pc, spec, bound, ack_bound, hold_bound):
    """Request the halt right after `request_pc` retires; the acknowledgement must
    arrive within `ack_bound` cycles and `spec` must be satisfied inside its
    windows (held at most `hold_bound` cycles, never fewer than PLACEMENT_HOLD).
    Returns (records, evidence)."""
    await load_words(dut, words)
    records = []
    events = []
    requested_at = acknowledged_at = released_at = None
    count0 = None
    request_next = False
    held = 0
    frozen_retired = None
    for cycle in range(bound):
        if request_next:
            # Registered-source launch just after the commit edge of the
            # instruction before `place`: the labelled access is in Q103H/Q104H
            await launch_cpu_source(dut,halt=1)
            request_next = False
            requested_at = cycle
        if acknowledged_at is not None and released_at is None:
            status = classify(events, count0, requested_at, acknowledged_at, None, spec)
            if held >= PLACEMENT_HOLD and (status.satisfied or held >= hold_bound):
                await launch_cpu_source(dut,halt=0)
                released_at = cycle
        await FallingEdge(dut.clk)
        # Sample after the device edge (DRAM_CLK = ~clk) of this cycle settled
        await Timer(1, unit='ns')
        await ReadOnly()
        count = sample_event(dut, events, cycle)
        if requested_at == cycle:
            # The command sampled in the request cycle was registered before the
            # request: events with index <= count0 are outside the window
            count0 = count
        count_before = int(dut.retire_count.value)
        r = retire(dut) if int(dut.retire_valid.value) else None
        if int(dut.halted.value):
            assert requested_at is not None, 'acknowledged without a request'
            assert not int(dut.retire_valid.value), 'retirement during acknowledged halt'
            if acknowledged_at is None:
                acknowledged_at = cycle
                frozen_retired = int(dut.retire_count.value)
            assert int(dut.retire_count.value) == frozen_retired
            if released_at is None:
                held += 1
        elif requested_at is not None and acknowledged_at is None:
            assert cycle - requested_at <= ack_bound, (
                f'halt not acknowledged within {ack_bound} cycles of the request (pending memory service)')
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.retire_count.value) == count_before + (r is not None)
        if r is not None:
            records.append(r)
            if r['pc'] == request_pc and requested_at is None and not request_next:
                request_next = True
            if r['pc'] == stop:
                assert requested_at is not None, 'placement instruction never retired'
                assert released_at is not None, 'halt never acknowledged and released'
                status = classify(events, count0, requested_at, acknowledged_at, released_at, spec)
                evidence = {'requested_at': requested_at, 'acknowledged_at': acknowledged_at,
                            'released_at': released_at, 'held': held, 'count0': count0,
                            'events': [list(e) for e in events], **status.as_dict()}
                assert status.satisfied, ('placement not reached: ' + status.reason, evidence)
                assert signatures(records) == [SIGNATURE], records
                return records, evidence
    raise AssertionError(f'placement timeout request_pc={request_pc:#x} records={records}')


async def halt_regression(dut, *, startup=0, ack_allowance=0, cache_cases=False):
    """Reproducer and matrix; `startup` extends every bound by the platform's
    start-up allowance (0 on the flat retained platform), `ack_allowance` extends
    the reproducer's 20-cycle acknowledgement bound by the platform's bounded
    memory-service allowance, `cache_cases` appends CACHE_CASES to the retained
    thirteen and runs one explicit placement per cache case afterwards.
    Returns (matrix variants, placement evidence list)."""
    # Retain the independent reviewer's exact post-edge request timing as well
    # as the commit-edge equivalence matrix below. The visible store payload
    # triggers this request before its next-edge commit, as in the reproducer.
    words, stop = compile_program('li s0,0x80002000\nli t0,0x55\nsw t0,0(s0)\n'
                                  'addi t1,zero,1\nj pass\nj fail\n')
    for do_halt in (False, True):
        await load_words(dut, words)
        for _ in range(100 + startup):
            await RisingEdge(dut.clk)
            await ReadOnly()
            if int(dut.retire_valid.value):
                r = retire(dut)
                if r['mem_valid'] and r['mem_write'] and r['mem_addr'] == 0x80002000:
                    break
        else:
            raise AssertionError('reviewer trigger store never appeared')
        if do_halt:
            await launch_cpu_source(dut,halt=1)
            for _ in range(20 + ack_allowance):
                await RisingEdge(dut.clk)
                await ReadOnly()
                if int(dut.halted.value):
                    break
            else:
                raise AssertionError(f'reviewer halt not acknowledged within {20 + ack_allowance} cycles')
            for _ in range(5):
                await RisingEdge(dut.clk)
            await launch_cpu_source(dut,halt=0)
        records = await until_pc(dut, stop, 200 + startup)
        signatures = [r['mem_wdata'] for r in records if r['mem_valid']
                      and r['mem_write'] and r['mem_addr'] == 0x80003000]
        assert signatures == [0x600d0060], (do_halt, records)

    # Vary redirect kind and request timing, including load-use replay,
    # counter serialization, iterative division, and atomic drain.
    cases = [
        ('jump', '', 'j pass\nj fail'),
        ('taken', '', 'beq zero,zero,pass\nj fail'),
        ('not-taken', '', 'bne zero,zero,fail\nj pass'),
        ('jalr', 'la t2,pass\n', 'jalr zero,t2,0\nj fail'),
        ('fence', '', 'fence.i\nj pass\nj fail'),
        ('sfence', '', 'sfence.vma\nj pass\nj fail'),
        ('satp', '', 'csrr t2,satp\nj pass\nj fail'),
        ('mret', 'la t2,pass\ncsrw mepc,t2\nli t2,0x1800\ncsrw mstatus,t2\n',
         'mret\nj fail'),
        ('trap', 'la t2,pass\ncsrw mtvec,t2\n', 'ecall\nj fail'),
        ('load-use', '', 'lw t2,0(s0)\nbeq t2,t0,pass\nj fail'),
        ('counter', '', 'csrr t2,minstret\nj pass\nj fail'),
        ('divide', 'li t2,85\nli t3,1\n', 'div t4,t2,t3\nbeq t4,t0,pass\nj fail'),
        ('atomic', '', 'amoadd.w t2,zero,(s0)\nbeq t2,t0,pass\nj fail'),
    ]
    outcomes = []
    for name, setup, body in cases + ([c[:3] for c in CACHE_CASES] if cache_cases else []):
        for gap in (0, 1, 2):
            program = (setup + 'li s0,0x80002000\nli t0,0x55\nsw t0,0(s0)\n'
                       + 'addi t1,zero,1\n' * gap + body + '\n')
            words, stop = compile_program(program)
            baseline = await run_case(dut, words, stop, None, 500 + startup)
            expected = [effects(r) for r in baseline]
            for delay in (0, 1, 2):
                actual = await run_case(dut, words, stop, delay, 500 + startup)
                (Path.cwd()/'halt-comparison.json').write_text(json.dumps({
                    'case': name, 'gap': gap, 'delay': delay,
                    'baseline': baseline, 'halted': actual}, indent=2)+'\n')
                assert [effects(r) for r in actual] == expected, (name, gap, delay, actual)
                outcomes.append({'case': name, 'gap': gap, 'delay': delay,
                                 'signature': '600d0060', 'retirements': len(actual)})
    (Path.cwd()/'halt-outcomes.json').write_text(json.dumps(outcomes, indent=2)+'\n')
    placements = []
    if cache_cases:
        # Explicit placement runs: one per cache case, requested right after the
        # instruction before `place` retires; the public model counters must show
        # the intended miss/drain service inside the request window.
        for name, setup, body, witness in CACHE_CASES:
            program = setup + 'li s0,0x80002000\nli t0,0x55\nsw t0,0(s0)\n' + body + '\n'
            words, stop, marks = compile_program(program, ('place', 'data') if witness == 'miss' else ('place',))
            spec = placement_spec(witness, marks)
            baseline = await run_case(dut, words, stop, None, 500 + startup)
            actual, evidence = await run_placement(dut, words, stop, marks['place'] - 4, spec,
                                                   500 + startup, 20 + ack_allowance, 20 + ack_allowance)
            assert [effects(r) for r in actual] == [effects(r) for r in baseline], (name, actual)
            placements.append({'case': name, 'witness': witness, 'place': f"{marks['place']:#x}",
                               'expected': {'pending_read_lines': [f'{o:#x}' for o in spec.pending_read_lines],
                                            'fill_read_lines': [f'{o:#x}' for o in spec.fill_read_lines],
                                            'victim_write_lines': [f'{o:#x}' for o in spec.victim_write_lines]},
                               **evidence})
        (Path.cwd()/'halt-placements.json').write_text(json.dumps(placements, indent=2)+'\n')
    return len(outcomes), placements
