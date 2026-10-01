"""Catalog bounds, provenance, selection and read-only UI contracts."""
from pathlib import Path
import shutil
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from catalog import collect_catalog, demo_catalog, read, select_rows
from observations import validate
from app import Dashboard
from dashboard import parser
from gates_ui import GateDetails, GatesView
from textual.app import App
from textual.widgets import Button, DataTable, Input, Select, Static, TabbedContent


class Catalog(unittest.TestCase):
    def test_repository_membership_keeps_linux_area_filter_available(self):
        root = Path(__file__).resolve().parents[2]
        snapshot = collect_catalog(root)
        self.assertTrue(snapshot['regression']['available'], snapshot['regression'])
        self.assertNotIn(
            'Regression membership unavailable; no levels inferred.',
            snapshot['notes'],
        )
        self.assertTrue(any(row['area'] == 'linux' for row in snapshot['rows']))

    def test_committed_measurements_without_workdir(self):
        source = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'cfg').mkdir()
            for name in ('dashboard-observations.json', 'dashboard-gates.json'):
                shutil.copyfile(source / 'cfg' / name, root / 'cfg' / name)
            snapshot = collect_catalog(root)
            rows = {r['id']: r for r in snapshot['rows']}
            latest = rows['gate:mmu-epoch']['observations'][-1]
            self.assertEqual((latest['run_id'], latest['result'], latest['total_s']),
                             ('slot102mmuepochbehavior02', 'PASS', 4.181))
            failed = select_rows(snapshot['rows'], query='slot102mmuepochbehavior01', result='FAIL')
            self.assertEqual(len(failed), 1)
            self.assertEqual(failed[0]['observations'][-1]['total_s'], 5.006)
            self.assertFalse(rows['gate:physical-boot']['observations'])
            self.assertFalse((root / 'workdir').exists())

    def fixture(self, root):
        (root / 'cfg').mkdir()
        (root / 'tools/sample').mkdir(parents=True)
        (root / 'tools/sample/test_one.py').write_text('"""Parser purpose."""\nraise RuntimeError("must never import")\n')
        (root / 'cfg/targets.json').write_text(json.dumps(dict(schema_version=2, targets=dict(sample=dict(kind='cocotb', description='A purpose', timeout_seconds=30)))))


    def test_malformed_missing_composition_and_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); self.fixture(root)
            (root / 'cfg/targets.json').write_text('{bad')
            self.assertTrue(collect_catalog(root)['notes'])
            (root / 'link').symlink_to(root / 'cfg/targets.json')
            with self.assertRaises(ValueError): read(root, 'link')
            with self.assertRaises(ValueError): read(root, '../outside')
            os.mkfifo(root / 'pipe')
            with self.assertRaises(ValueError): read(root, 'pipe')
            (root / 'large').write_bytes(b'x' * (1024 * 1024 + 1))
            with self.assertRaises(ValueError): read(root, 'large')


    def test_numeric_sort_na_last_both_directions_and_filters(self):
        rows = demo_catalog()['rows']
        # Two demo rows (timing audit, compile stage) have no duration and sort last both ways.
        ordered = select_rows(rows, sort='duration')
        self.assertEqual([r['observations'][0]['total_s'] for r in ordered[:3]], [.4, 2.5, 1500])
        self.assertEqual([r['observations'] for r in ordered[3:]], [[], []])
        self.assertEqual([r['observations'] for r in select_rows(rows, sort='duration', reverse=True)[3:]], [[], []])
        self.assertEqual(len(select_rows(rows, 'linux', medium='simulator')), 1)
        self.assertEqual(len(select_rows(rows, stage='timing')), 1)
        # Default view hides only compile rows; explicit stages still work.
        self.assertEqual(len(rows), 5)
        self.assertEqual(len(select_rows(rows, stage='noncompile')), 4)
        self.assertEqual([r['name'] for r in select_rows(rows, stage='compile')], ['UART directed: compile'])
        self.assertEqual(len(select_rows(rows, stage='all')), 5)
        self.assertEqual(len(select_rows(rows, 'uart', stage='noncompile')), 1)

    def test_summary_sorts_use_latest_comparable_group_and_keep_missing_last(self):
        def entry(key, values, profile='p'):
            item = demo_catalog()['rows'][0]
            item.update(id=key, history_source='sqlite', observations=[dict(
                total_s=v, revision='r', tool_profile=profile, cache='clean', result='PASS',
                timing_scope='qualified', run_id=str(i)) for i, v in enumerate(values)])
            return item
        rows = [entry('a', [1, 9]), entry('b', [3, 3]), entry('missing', [None])]
        self.assertEqual([r['id'] for r in select_rows(rows, sort='median')], ['b', 'a', 'missing'])
        self.assertEqual([r['id'] for r in select_rows(rows, sort='range', reverse=True)], ['a', 'b', 'missing'])
        rows[0]['observations'].append(dict(rows[0]['observations'][-1], total_s=2, revision='new'))
        self.assertEqual([r['id'] for r in select_rows(rows, sort='median')], ['a', 'b', 'missing'])
        unknown = entry('unknown', [100, 1], 'unknown')
        self.assertEqual([r['id'] for r in select_rows([rows[1], unknown], sort='median')], ['unknown', 'b'])

    def test_explicit_composition_and_observation_provenance(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); self.fixture(root)
            data = json.loads((root / 'cfg/targets.json').read_text())
            data['project_registries'] = ['cfg/extra.json']
            (root / 'cfg/targets.json').write_text(json.dumps(data))
            (root / 'cfg/extra.json').write_text(json.dumps(dict(schema_version=2, targets=dict(other=dict(kind='native', description='Other', timeout_seconds=15)))))
            observation = dict(id='registry:sample:test', revision='a'*40, observed_at='2026-09-20T00:00:00Z', evidence='retained result', evidence_sha256='b'*64, command='exact historical command', scope='historical cold/incremental unknown', total_s=9.5, build_s=None, execution_s=None)
            (root / 'cfg/dashboard-observations.json').write_text(json.dumps([observation]))
            result = collect_catalog(root)
            self.assertEqual(len(result['rows']), 5)
            self.assertIn('PARTIAL', result['coverage'])
            self.assertEqual(result['rows'][0]['timeout'], 30)
            self.assertEqual(result['rows'][2]['observations'], [])
            python_row = next(r for r in result['rows'] if r['kind'] == 'python suite')
            self.assertIn('Parser purpose.', python_row['purpose'])
            self.assertIn('-p test_one.py', python_row['command'])
            self.assertEqual(result['rows'][0]['observations'], [dict(validate(observation), source='committed')])
            older = dict(observation, evidence_sha256='c'*64, observed_at='2026-09-19T00:00:00+00:00', total_s=8)
            (root / 'cfg/dashboard-observations.json').write_text(json.dumps([observation, older]))
            self.assertEqual(collect_catalog(root)['rows'][0]['observations'][-1], dict(validate(observation), source='committed'))
            invalid_records = [
                dict(id='registry:sample:test', total_s=0),  # missing provenance is not a zero-cost run
                *(dict(observation, **changes) for changes in (
                    dict(observed_at='2026-09-20'), dict(build_s=10), dict(build_s=5, execution_s=5),
                    dict(total_s=-1), dict(total_s=float('inf')), dict(total_s=True))),
            ]
            for invalid in invalid_records:
                (root / 'cfg/dashboard-observations.json').write_text(json.dumps([invalid]))
                rejected = collect_catalog(root)
                self.assertEqual(rejected['rows'][0]['observations'], [])
                self.assertIn('Invalid observation', ' '.join(rejected['notes']))
            (root / 'cfg/extra.json').write_text(json.dumps(data))
            self.assertIn('partial', ' '.join(collect_catalog(root)['notes']))


    def test_local_run_records_merge_bounds_and_notes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); self.fixture(root)
            base = dict(id='registry:sample:test', run_id='published-1', revision='a'*40, observed_at='2026-09-20T00:00:00Z',
                        recorded_at='2026-09-20T00:10:00Z', result='PASS', cache='unknown', tool_profile='host unittest',
                        evidence='retained result', evidence_sha256='b'*64, command='python3 test.py',
                        scope='historical', total_s=9.5, build_s=None, execution_s=None, metrics={})
            (root / 'cfg/dashboard-observations.json').write_text(json.dumps([base]))
            runs = root / 'workdir/dashboard/runs'; runs.mkdir(parents=True)
            (runs / 'a-valid.json').write_text(json.dumps(dict(base, run_id='local-1', recorded_at='2026-09-21T00:00:00Z', total_s=7.25)))
            (runs / 'b-duplicate.json').write_text(json.dumps(dict(base, total_s=1.0)))  # same gate/run as committed
            (runs / 'c-absent.json').write_text(json.dumps(dict(base, id='registry:missing:test', run_id='local-2')))
            (runs / 'd-bad.json').write_text('{')
            (runs / 'e-big.json').write_text(json.dumps(dict(base, run_id='local-3', scope='x' * 70000)))
            os.symlink(runs / 'a-valid.json', runs / 'f-link.json')
            (runs / 'g-no-result.json').write_text(json.dumps({k: v for k, v in dict(base, run_id='local-4', recorded_at='2026-09-22T00:00:00Z').items() if k not in ('result', 'total_s')} | dict(result='incomplete', total_s=None)))
            (runs / 'notes.txt').write_text('ignored: not json')
            result = collect_catalog(root)
            sample = {r['id']: r for r in result['rows']}['registry:sample:test']['observations']
            self.assertEqual([(o['run_id'], o['source'], o['total_s']) for o in sample],
                             [('published-1', 'committed', 9.5), ('local-1', 'local', 7.25), ('local-4', 'local', None)])
            self.assertEqual(result['local'], 2)
            notes = ' '.join(result['notes'])
            self.assertIn('2 local run records (unpublished', notes)
            self.assertIn('3 invalid local run records skipped', notes)
            self.assertIn('Local run record target absent: registry:missing:test', notes)
            # Committed-only inputs are unchanged: no runs directory, no local notes.
            shutil.rmtree(runs)
            again = collect_catalog(root)
            self.assertEqual(again['local'], 0)
            self.assertNotIn('local run record', ' '.join(again['notes']))
            self.assertEqual([o['source'] for o in {r['id']: r for r in again['rows']}['registry:sample:test']['observations']], ['committed'])


class GatesShell(App):
    CSS_PATH = 'dashboard.tcss'

    def compose(self):
        yield GatesView()

    def on_mount(self):
        self.query_one(GatesView).update_snapshot(demo_catalog())


class CatalogUI(unittest.IsolatedAsyncioTestCase):
    async def test_membership_failure_visible_with_rows_empty_filters_and_recovery(self):
        from catalog import row
        from datetime import datetime, timezone
        from refresh_state import TabRefresh
        item = row('linux', 'Linux check', 'src/nand2linux/tools/test_example.py')
        item.update(area='linux', level='not catalogued', runnable=False)
        snapshot = dict(rows=[item], notes=[], coverage='PARTIAL',
                        regression=dict(available=False, error='ValueError: changed recipe needs measurement'))
        state = TabRefresh(days=7, now=datetime.now(timezone.utc), sources={'gates': snapshot},
                           success=datetime.now(timezone.utc))
        self.assertIn('DEGRADED', state.describe(0, state.now, 7))
        app = GatesShell()
        async with app.run_test(size=(120, 40)) as pilot:
            view = app.query_one(GatesView)
            view.update_snapshot(snapshot)
            view.query_one('#gate-area', Select).value = 'linux'
            await pilot.pause()
            self.assertEqual(set(view.catalog_rows), {'linux'})
            for size in ((120, 40), (80, 24)):
                await pilot.resize_terminal(*size)
                app.set_class(size[0] < 100, 'narrow')
                await pilot.pause()
                notice = view.query_one('#gate-notice', Static)
                self.assertGreater(notice.region.height, 0)
                self.assertLessEqual(notice.region.bottom, size[1])
                self.assertGreater(view.query_one(DataTable).size.height, 0)
                import html, re
                screen = html.unescape(''.join(re.findall(r'<text[^>]*>(.*?)</text>', app.export_screenshot(), re.S))).replace('\xa0', ' ')
                self.assertIn('Regression metadata unavailable', screen)
                self.assertIn('changed recipe needs measurement', screen)
            self.assertTrue(view.query_one('#gate-run-regression', Button).disabled)
            self.assertTrue(view.query_one('#gate-run-checked', Button).disabled)
            view.query_one('#gate-level', Select).value = 'level0'
            await pilot.pause()
            self.assertFalse(view.catalog_rows)
            self.assertIn('No gates match', str(notice.render()))
            item.update(level='level0', runnable=True)
            snapshot['regression'] = dict(available=True, error=None)
            view.update_snapshot(snapshot)
            await pilot.pause()
            self.assertEqual(set(view.catalog_rows), {'linux'})
            self.assertNotIn('unavailable', str(notice.render()))
            self.assertFalse(view.query_one('#gate-run-regression', Button).disabled)
            self.assertIn('READY', state.describe(0, state.now, 7))
            view.query_one('#filter-gates', Input).value = 'nonexistent'
            await pilot.pause()
            self.assertIn('No gates match', str(notice.render()))
        # The real header/footer consumes space that the component shell does not.
        dashboard = Dashboard(parser().parse_args(['--demo', '--refresh', '0']))
        async with dashboard.run_test(size=(80, 24)) as pilot:
            await pilot.press('7')
            snapshot['regression'] = dict(available=False, error='ValueError: changed recipe needs measurement')
            dashboard.query_one(GatesView).update_snapshot(snapshot)
            for size in ((80, 24), (108, 25)):
                await pilot.resize_terminal(*size)
                await pilot.pause()
                # Header, one data row and the horizontal scrollbar all need space.
                self.assertGreaterEqual(dashboard.query_one('#table-gates', DataTable).size.height, 3)
                screen = html.unescape(''.join(re.findall(r'<text[^>]*>(.*?)</text>', dashboard.export_screenshot(), re.S))).replace('\xa0', ' ')
                self.assertIn('Regression metadata unavailable', screen)
                self.assertIn('Linux check', screen)
            await pilot.resize_terminal(120, 40)
            await pilot.pause()
            self.assertTrue(dashboard.query_one('#gate-controls').display)

    async def test_explicit_area_and_level_filters_intersect_and_survive_refresh(self):
        from catalog import row
        app = GatesShell()
        rows = []
        for key, area, level in [('a', 'linux', 'level0'), ('b', 'linux', 'levelfail'),
                                 ('c', 'doom', 'level0'), ('d', 'linux', 'pending measurement')]:
            item = row(key, key, 'tools/example.py')
            item.update(area=area, level=level)
            rows.append(item)
        snapshot = dict(rows=rows, notes=[])
        async with app.run_test(size=(80, 24)) as pilot:
            view = app.query_one(GatesView)
            view.update_snapshot(snapshot)
            view.query_one('#gate-area', Select).value = 'linux'
            view.query_one('#gate-level', Select).value = 'level0'
            await pilot.pause()
            self.assertEqual(set(view.catalog_rows), {'a'})
            command = str(view.query_one('#gate-command', Static).render())
            self.assertIn('plan --area linux --level level0', command)
            self.assertIn('run --area linux --level level0', command)
            view.update_snapshot(snapshot)
            self.assertEqual(set(view.catalog_rows), {'a'})
            view.query_one('#gate-level', Select).value = 'levelfail'
            await pilot.pause()
            self.assertEqual(set(view.catalog_rows), {'b'})
            view.query_one('#gate-level', Select).value = 'pending measurement'
            await pilot.pause()
            self.assertEqual(set(view.catalog_rows), {'d'})
            self.assertIn('not a runnable regression level', str(view.query_one('#gate-command', Static).render()))
            view.query_one('#gate-area', Select).value = 'fabric'
            await pilot.pause()
            self.assertEqual(view.catalog_rows, {})
            self.assertGreater(view.query_one(DataTable).size.height, 0)

    async def test_local_median_uses_latest_group_not_last_created_group(self):
        app = GatesShell()
        async with app.run_test(size=(120, 40)) as pilot:
            snapshot = demo_catalog()
            item = snapshot['rows'][0]
            item['history_source'] = 'local SQLite / 90 days'
            item['observations'] = [dict(run_id=str(i), total_s=value, revision='a'*40,
                                         tool_profile=profile, cache='clean', result='PASS', source='sqlite')
                                    for i, (value, profile) in enumerate(((2, 'A'), (99, 'B'), (4, 'A')))]
            snapshot['rows'] = [item]
            app.query_one(GatesView).update_snapshot(snapshot)
            await pilot.pause()
            cells = app.query_one('#table-gates', DataTable).get_row_at(0)
            self.assertEqual(cells[2], 'PASS (local)')
            self.assertEqual(cells[9], '3')
            self.assertEqual(cells[-2], '00:00:03')
            self.assertEqual(cells[-1], '00:00:02–00:00:04 / 2')

    async def test_demo_marks_local_and_historical_records(self):
        app = Dashboard(parser().parse_args(['--demo', '--refresh', '0']))
        with patch('app.collect_catalog', side_effect=AssertionError('demo must not collect')):
            async with app.run_test(size=(120, 40)) as pilot:
                await app.workers.wait_for_complete()
                await pilot.press('7')
                await pilot.pause()
                table = app.query_one('#table-gates', DataTable)
                rows = {str(table.get_row_at(i)[0]): table.get_row_at(i) for i in range(table.row_count)}
                self.assertEqual(str(rows['Tool parser'][2]), 'PASS (local)')
                self.assertEqual(str(rows['Tool parser'][9]), '1')
                self.assertEqual(str(rows['UART directed'][2]), 'unknown')
                self.assertEqual(str(rows['UART directed'][9]), '0')
                self.assertIn('1 local run record (unpublished)', str(app.query_one('#gates-status', Static).renderable))
                view = app.query_one(GatesView)
                snapshot = demo_catalog()
                parser_row = next(r for r in snapshot['rows'] if r['id'] == 'demo:Tool parser')
                parser_row['observations'][0]['result'] = 'FAIL'
                view.update_snapshot(snapshot)
                view.query_one('#gate-result', Select).value = 'PASS'
                await pilot.pause()
                self.assertEqual(set(view.catalog_rows), {'demo:Tool parser'})
                app.push_screen(GateDetails(view.catalog_rows['demo:Tool parser']))
                await pilot.pause()
                rendered = '\n'.join(str(w.render()) for w in app.screen.query(Static))
                self.assertIn('LOCAL UNPUBLISHED RUN RECORD', rendered)
                self.assertIn('HISTORICAL OBSERVATION', rendered)
                self.assertIn('Comparable group:', rendered)
                self.assertIn('result: FAIL', rendered)
                self.assertIn('build_s: N/A', rendered)
                await pilot.press('escape')

    async def test_default_hides_compile_stages_and_reports_count(self):
        app = GatesShell()
        async with app.run_test(size=(80, 24)) as pilot:
            table = app.query_one('#table-gates', DataTable)
            stage = app.query_one('#gate-stage', Select)
            self.assertEqual(stage.value, 'noncompile')
            self.assertEqual(table.row_count, 4)
            self.assertNotIn(': compile', ' '.join(str(table.get_row_at(i)[0]) for i in range(table.row_count)))
            self.assertIn('4 gates · 1 compile stage hidden (Stage selector)', table.border_title)
            stage.value = 'compile'
            await pilot.pause()
            self.assertEqual([str(table.get_row_at(0)[0])], ['UART directed: compile'])
            self.assertNotIn('hidden', table.border_title)
            stage.value = 'all'
            await pilot.pause()
            self.assertEqual(table.row_count, 5)
            self.assertNotIn('hidden', table.border_title)
            stage.value = 'noncompile'
            app.query_one('#filter-gates', Input).value = 'timing'
            await pilot.pause()
            # Hidden count follows the other filters: no compile row matches "timing".
            self.assertEqual(table.row_count, 1)
            self.assertNotIn('hidden', table.border_title)

    async def test_column_titles_widths_and_command_cells(self):
        app = GatesShell()
        with patch('app.collect_catalog', side_effect=AssertionError('demo must not collect')):
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                view = app.query_one(GatesView)
                table = app.query_one('#table-gates', DataTable)
                labels = [str(column.label) for column in table.columns.values()]
                self.assertEqual(labels, ['Name', 'Latest', 'Result', 'Command', 'Stage', 'Medium', 'Kind', 'Project', 'History', 'Local', 'Profile', 'Area', 'Level', 'Budget', 'Debt / owner', '90d median', '90d range / samples'])
                widths = {str(c.label): c.width for c in table.columns.values()}
                self.assertEqual((widths['Name'], widths['Profile'], widths['Command']), (GatesView.NAME_WIDTH, GatesView.PROFILE_WIDTH, GatesView.COMMAND_WIDTH))
                rows = {str(table.get_row_at(i)[0]): table.get_row_at(i) for i in range(table.row_count)}
                self.assertEqual(str(rows['UART directed'][1]), '00:00:03')
                self.assertEqual(str(rows['UART directed'][3]), 'not standalone; see details')
                # Name, Latest, Result and Command are visible without scrolling at 120 columns
                # (render widths already include cell padding).
                self.assertLessEqual(sum(c.get_render_width(table) for c in list(table.columns.values())[:4]), table.size.width)
                # A long name is clipped in the rendered table but complete in details.
                snapshot = demo_catalog()
                long_name = 'A' * 30 + '_very_long_gate_name_that_exceeds_the_cap'
                snapshot['rows'][0].update(name=long_name, command='python3 tools/build/build.py --registry cfg/targets.json test ' + 'x' * 40)
                view.update_snapshot(snapshot)
                await pilot.pause()
                import html, re
                screen = html.unescape(''.join(re.findall(r'<text[^>]*>(.*?)</text>', app.export_screenshot(), re.S))).replace('\xa0', ' ')
                self.assertNotIn(long_name, screen)
                self.assertIn('A' * 30, screen)
                self.assertIn('…', screen)
                # The Command cell keeps the distinguishing tail (action and target) behind a leading ellipsis.
                command_cell = str(table.get_row_at(0)[3])
                self.assertTrue(command_cell.startswith('…'))
                self.assertTrue(command_cell.endswith('test ' + 'x' * 40))
                self.assertLessEqual(len(command_cell), GatesView.COMMAND_WIDTH)
                self.assertNotIn('python3 tools/build/build.py', command_cell)
                app.push_screen(GateDetails(view.catalog_rows['demo:UART directed']))
                await pilot.pause()
                rendered = '\n'.join(str(w.render()) for w in app.screen.query(Static))
                self.assertIn(long_name, rendered)
                self.assertIn('x' * 40, rendered)
                await pilot.press('escape')


    async def test_navigation_sort_filter_detail_refresh_and_sizes(self):
        app = Dashboard(parser().parse_args(['--demo', '--refresh', '0']))
        with patch('app.collect_catalog', side_effect=AssertionError('demo must not collect')):
            async with app.run_test(size=(80, 24)) as pilot:
                await app.workers.wait_for_complete()
                await pilot.press('7')
                self.assertEqual(app.query_one('#tabs', TabbedContent).active, 'gates')
                view = app.query_one(GatesView)
                table = view.query_one(DataTable)
                self.assertGreater(table.size.height, 0)
                self.assertEqual(table.row_count, 4)
                await pilot.click('#table-gates', offset=(2, 0))
                await pilot.pause()
                self.assertTrue(view.reverse)
                view.query_one('#gate-sort', Select).value = 'duration:desc'
                await pilot.pause()
                self.assertEqual(next(iter(view.catalog_rows)), 'demo:Linux boot')
                await pilot.press('slash')
                self.assertIs(app.focused, view.query_one(Input))
                view.query_one(Input).value = 'linux'
                await pilot.pause()
                self.assertEqual(table.row_count, 1)
                self.assertEqual(table.get_row_at(0)[1], '00:25:00')
                table.focus()
                await pilot.press('enter')
                self.assertIsInstance(app.screen, GateDetails)
                rendered = '\n'.join(str(w.render()) for w in app.screen.query(Static))
                self.assertIn('total_s: 00:25:00 (1500.0 s exact)', rendered)
                self.assertIn('median=00:25:00 (1500.0 s exact)', rendered)
                modal = app.screen
                app.action_refresh()
                await app.workers.wait_for_complete()
                self.assertIs(app.screen, modal)
                await pilot.press('escape')
                self.assertEqual(table.row_count, 1)
                view.query_one(Input).value = ''
                view.query_one('#gate-medium', Select).value = 'FPGA'
                await pilot.pause()
                self.assertEqual(table.row_count, 1)
                await pilot.resize_terminal(120, 40)
                self.assertGreater(table.size.height, 0)
                self.assertEqual(table.row_count, 1)
                view.update_snapshot(view.snapshot, 'offline')
                self.assertIn('STALE', str(view.query_one('#gates-status', Static).render()))
                view.update_snapshot(None, 'offline')
                self.assertEqual(table.row_count, 0)
                self.assertIn('UNAVAILABLE', str(view.query_one('#gates-status', Static).render()))


if __name__ == '__main__':
    unittest.main()
