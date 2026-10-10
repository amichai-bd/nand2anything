"""Check the #361 input budget against every fitted DQ transition.

No Quartus dependency: consumes retained audit facts without changing them.
Pad-to-D propagation, terminal FF timing and the combined clock-network /
uncertainty correction remain separate. Physical gate ownership is external.
"""
import argparse
import hashlib
import json
from pathlib import Path

from src.nand2linux.dv.memory.sdram_io_window import (
    PAD_MIN_PS, PAD_MAX_PS, SETUP_TERMINAL_MAX_PS, HOLD_TERMINAL_MIN_PS,
    SETUP_CLOCK_LOWER_PS, HOLD_CLOCK_LOWER_PS, window,
)


def audit(dq, timing, measured):
    assert timing['measured'] == measured
    assert not timing['timing_failures']
    assert timing['unconstrained_illegal_all_corners'] == 0
    rows = dq['per_DQ_transition']
    expected = {(c, f'{edge}_DRAM_DQ[{pin}]', check)
                for c in ('1', '2', '3') for edge in ('rise', 'fall')
                for pin in range(32) for check in ('setup', 'hold')}
    by = {(r['corner'], r['transition']+'_'+r['pad'], r['check']): r for r in rows}
    assert len(rows) == len(by) == len(expected) == 384 and set(by) == expected
    reports = {tuple(r['key']): r['worst'] for r in timing['timing']
               if tuple(r['key']) in expected}
    assert set(reports) == expected
    clock = {'setup': [], 'hold': []}
    for key, r in by.items():
        p, terminal, full = (r[k]*1000 for k in (
            'pad_to_D_ns', 'terminal_register_timing_ns', 'timequest_data_delay_ns'))
        assert PAD_MIN_PS <= p <= PAD_MAX_PS, (key, 'pad-to-D', p)
        assert abs(p + terminal - full) <= 1.1, (key, 'terminal separation')
        w = reports[key]
        assert w['from'] == r['pad'] and w['to'].endswith('dq_input_q['+r['pad'].split('[')[1])
        assert w['from_clock'] == 'sdram_clk' and w['to_clock'].endswith('clk[1]')
        assert abs(float(w['data_delay'])*1000 - full) <= 1.1
        assert int(w['setup_start']) == 1 and int(w['setup_end']) == 2
        assert int(w['hold_start']) == int(w['hold_end']) == 0, 'no hold relaxation'
        relationship = float(w['relationship'])*1000
        external = float(w['external_input'])*1000
        slack = float(w['slack'])*1000
        assert slack > 0
        if key[2] == 'setup':
            assert relationship == 13000 and external == 7000
            assert terminal <= SETUP_TERMINAL_MAX_PS
            correction = slack - (relationship - external - full)
            assert correction >= SETUP_CLOCK_LOWER_PS
        else:
            assert relationship == 3000 and external == 1700
            assert terminal >= HOLD_TERMINAL_MIN_PS
            correction = slack - (external + full - relationship)
            assert correction >= HOLD_CLOCK_LOWER_PS
        clock[key[2]].append(correction)
    margins = window(internal_min_ps=PAD_MIN_PS, internal_max_ps=PAD_MAX_PS).margins(30000)
    assert min(margins) > 0, ('conservative envelope does not close', margins)
    return {'measured': measured, 'result': 'PASS input-envelope proof; physical gate remains firstmate-owned',
            'samples': len(rows), 'pad_to_D_ps': [PAD_MIN_PS, PAD_MAX_PS],
            'terminal_setup_max_ps': SETUP_TERMINAL_MAX_PS,
            'terminal_hold_min_ps': HOLD_TERMINAL_MIN_PS,
            'clock_correction_lower_ps': {'setup': SETUP_CLOCK_LOWER_PS, 'hold': HOLD_CLOCK_LOWER_PS},
            'observed_clock_correction_range_ps': {k: [min(v), max(v)] for k,v in clock.items()},
            'conservative_setup_hold_margin_ps': list(margins), 'hold_multicycle': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dq', type=Path, required=True)
    parser.add_argument('--timing', type=Path, required=True)
    parser.add_argument('--measured', required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    result = audit(json.loads(args.dq.read_text()), json.loads(args.timing.read_text()), args.measured)
    result['input_sha256'] = {str(p): hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in (args.dq, args.timing)}
    args.out.write_text(json.dumps(result, indent=2)+'\n')
    print('PASS: 384 transitions, conservative setup740ps / hold400ps, no hold relaxation')


if __name__ == '__main__':
    main()
