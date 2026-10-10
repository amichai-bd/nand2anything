"""n2l perf-history update tool: row conversion and generated-file freshness."""
import json
import unittest

from src.nand2linux.tools import n2l_perf_update as up


def raw():
    prof = [dict(kernel=k, n=n, instret_observed=10 * n, cycles=20 * n) for k in up.KERNELS for n in (1, 7)]
    return {
        'n2l_cpu_profile': dict(status='pass', data=dict(results=prof)),
        'n2l_donut_cpu': dict(status='pass', data=[dict(name='baseline', cycles=1000, retired=500)]),
        'n2l_donut_soc': dict(status='pass', data=dict(passes=[dict(cycles=500000, retired=200000, ipc=0.4),
                                                               dict(cycles=250000, retired=200000, ipc=0.8)])),
        'n2l_store_miss_soc': dict(status='fail(1)'),
        'n2l_vipt_ipc': dict(status='n/a', reason='no such target at this commit'),
    }


class PerfUpdateTests(unittest.TestCase):
    def test_make_row(self):
        row = up.make_row(raw(), sha='a' * 40, pr=9, date='2026-10-10', change='x', categories=['Other'])
        self.assertEqual(row['kernels']['geomean'], 0.5)
        self.assertEqual(row['donut_ideal']['ipc'], 0.5)
        self.assertEqual(row['donut_soc']['fps_25'], 100.0)
        self.assertEqual(row['donut_soc']['cold_cycles'], 500000)
        self.assertEqual(row['store_miss'], {'na': 'fail(1)'})
        self.assertEqual(row['vipt'], {'na': 'no such target at this commit'})

    def test_committed_files_are_fresh(self):
        rows = json.loads(up.JSON_PATH.read_text())['rows']
        self.assertEqual(up.MD_PATH.read_text(), up.render_markdown(up.MD_PATH.read_text(), rows))
        self.assertEqual(up.PAGES.read_text(), up.dashboard_html(rows),
                         'run: python3 src/nand2linux/tools/n2l_perf_update.py rebuild')

    def test_explicit_categories(self):
        rows = {r['pr']: r for r in json.loads(up.JSON_PATH.read_text())['rows']}
        self.assertEqual(rows[61]['categories'], ['I-cache', 'D-cache'])
        self.assertTrue(all(set(r['categories']) <= set(up.CATEGORIES) for r in rows.values()))
        with self.assertRaises(SystemExit):
            up.dashboard_html([dict(rows[61], categories=['Bogus'])])

    def test_pages_html_pins_plotly_with_sri(self):
        out = up.dashboard_html(json.loads(up.JSON_PATH.read_text())['rows'])
        self.assertIn(f'src="{up.PLOTLY_URL}" integrity="{up.PLOTLY_SRI}"', out)
        self.assertNotIn('/*DATA*/', out)
        self.assertLess(len(out), 200_000)


if __name__ == '__main__':
    unittest.main()
