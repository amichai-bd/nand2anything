"""Source-bound retained occupancy; independent boundary/legacy/refusal cases."""
import unittest
from src.nand2linux.tools import n2l_perf_report as report


def samples(values):
    # Explicit native rows, independent of the collector implementation.
    lines=['K ifetch.buf_lines.occ lin 10']
    for phase,value in values:lines.append(f'H ifetch.buf_lines.occ {phase} {value} 1')
    for phase in sorted({p for p,_ in values}):
        row=[v for p,v in values if p==phase]
        lines += [f'C pmon.CYCLES {phase} {len(row)}',
                  f'S ifetch.buf_lines.occ {phase} {len(row)} {sum(row)} {max(row)}']
    return report.parse_counters('\n'.join(lines))


class RetainedOccupancy(unittest.TestCase):
    def test_five_of_eight_is_partial_in_phase_and_total(self):
        summary=report.summarize(samples([(1,5)]),{1:'body'},identity={'cache':{'retained_fetch_lines':8}})
        for metrics in (summary['phases']['body'],summary['total']):
            occupancy=metrics['occupancy']['ifetch.buf_lines']
            self.assertEqual(occupancy['capacity'],8)
            self.assertEqual((occupancy['empty'],occupancy['partial'],occupancy['full']),(0,1,0))

    def test_eight_boundaries_and_warmup_exclusion(self):
        raw=samples([(1,0),(1,1),(1,4),(1,5),(1,6),(1,7),(1,8),(1,9),(15,8)])
        summary=report.summarize(raw,{1:'body',15:'warmup'},identity={'cache':{'retained_fetch_lines':8}})
        occupancy=summary['total']['occupancy']['ifetch.buf_lines']
        self.assertEqual(occupancy['capacity'],8) # maximum9 cannot choose capacity
        self.assertEqual((occupancy['empty'],occupancy['partial'],occupancy['full']),(1/8,5/8,2/8))
        self.assertEqual(summary['phases']['warmup']['occupancy']['ifetch.buf_lines']['full'],1)

    def test_historical_four_source_fact(self):
        raw=samples([(1,0),(1,3),(1,4)])
        summary=report.summarize(raw,{1:'body'},identity={'cache':{'retained_fetch_lines':4}})
        occupancy=summary['total']['occupancy']['ifetch.buf_lines']
        self.assertEqual(occupancy['capacity'],4)
        self.assertEqual((occupancy['empty'],occupancy['partial'],occupancy['full']),(1/3,1/3,1/3))
        # Already-written schema1 history remains readable with its capacity.
        summary['schema']='n2l-perf-summary/1'
        report.check_same_work(summary,summary)

    def test_missing_or_bad_modern_source_fact_is_refused(self):
        raw=samples([(1,5)])
        for identity in (None,{}, {'git_sha':'modern','cache':{}}, {'cache':[]},
                         *({'cache':{'retained_fetch_lines':value}} for value in (None,0,-1,True,8.0,'8'))):
            with self.subTest(identity=identity),self.assertRaisesRegex(ValueError,'retained'):
                report.summarize(raw,{1:'body'},identity=identity)

    def test_no_probe_has_unknown_capacity_without_inventing_four(self):
        summary=report.summarize(report.parse_counters('C cycles 1 1'),{1:'body'})
        self.assertIsNone(summary['total']['occupancy']['ifetch.buf_lines']['capacity'])
