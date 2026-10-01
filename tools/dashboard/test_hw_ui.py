import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from textual.app import App
from textual.widgets import DataTable, Select, Input, Static, LoadingIndicator
from hw_ui import HWView
from hw_data import HWStore, VIEWS
from test_hw import FIT, TIMING, PATH


class HWApp(App):
    def __init__(self,root,store):
        super().__init__()
        self.root,self.store=root,store
    def compose(self):
        yield HWView(self.root,store=self.store)


class UITests(unittest.IsolatedAsyncioTestCase):
    async def test_loading_feedback_discovery_parse_failure_and_cancellation(self):
        import hw_ui
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'chip.fit.rpt').write_text(FIT)
            store=HWStore(root,root/'saved')
            store.save_preferences({'folders':[str(root)]})
            app=HWApp(root,store)
            discovery_entered,discovery_release=asyncio.Event(),asyncio.Event()
            parse_entered,parse_release=asyncio.Event(),asyncio.Event()
            reads_entered,reads_release=asyncio.Event(),asyncio.Event()
            block_reads=False

            async def slow_io(function,*args):
                if function is hw_ui.discover:
                    discovery_entered.set()
                    await discovery_release.wait()
                if function is hw_ui.parse_reports:
                    parse_entered.set()
                    await parse_release.wait()
                if block_reads and function == store.snapshots:
                    reads_entered.set()
                    await reads_release.wait()
                return function(*args)

            with patch('hw_data.checkouts',return_value=[]), patch('hw_ui.asyncio.to_thread',side_effect=slow_io):
                async with app.run_test(size=(80,24)) as pilot:
                    view=app.query_one(HWView)
                    indicator=app.query_one('#hw-loading',LoadingIndicator)
                    self.assertFalse(indicator.display)
                    view.refresh_reports()
                    await asyncio.wait_for(discovery_entered.wait(),5)
                    await pilot.pause()
                    self.assertTrue(indicator.display)
                    self.assertGreater(indicator.size.width,0)
                    self.assertIn('Loading',str(app.query_one('#hw-status',Static).renderable))
                    discovery_release.set()
                    await asyncio.wait_for(parse_entered.wait(),5)
                    self.assertTrue(indicator.display)
                    parse_release.set()
                    await app.workers.wait_for_complete()
                    self.assertFalse(indicator.display)
                    self.assertTrue(view.rows)

                    # A replacement load remains busy after the old worker is cancelled.
                    block_reads=True
                    old=view.load_run()
                    await asyncio.wait_for(reads_entered.wait(),5)
                    reads_entered.clear()
                    new=view.load_run()
                    await asyncio.wait_for(reads_entered.wait(),5)
                    self.assertTrue(old.is_cancelled)
                    self.assertTrue(indicator.display)
                    new.cancel()
                    await pilot.pause()
                    self.assertFalse(indicator.display)
                    block_reads=False
                    with patch.object(store,'snapshots',side_effect=OSError('unreadable snapshot')):
                        view.load_run()
                        await app.workers.wait_for_complete()
                    self.assertFalse(indicator.display)
                    self.assertIn('unreadable snapshot',view.status)
                    with patch('hw_ui.discover',side_effect=OSError('unreadable folder')):
                        view.refresh_reports()
                        await app.workers.wait_for_complete()
                    self.assertFalse(indicator.display)
                    self.assertIn('unreadable folder',view.status)

    async def test_selection_filters_subtree_exports_and_narrow_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'chip.fit.rpt').write_text(FIT)
            (root/'chip.sta.summary').write_text(TIMING)
            (root/'paths_slow_85_setup.rpt').write_text(PATH)
            store=HWStore(root,root/'saved')
            store.save_preferences({'folders':[str(root)]})
            app=HWApp(root,store)
            with patch('hw_data.checkouts',return_value=[]):
                async with app.run_test(size=(120,40)) as pilot:
                    view=app.query_one(HWView)
                    view.refresh_reports()
                    await app.workers.wait_for_complete()
                    await pilot.pause()
                    self.assertIsNotNone(view.run)
                    self.assertGreaterEqual(app.query_one('#hw-details').size.height,9)
                    app.query_one('#hw-view-select',Select).value='Hierarchy'
                    await pilot.pause()
                    self.assertEqual(len(view.rows),2)
                    view.show_detail(view.rows[1])
                    await pilot.click('#hw-rams')
                    await pilot.pause()
                    self.assertEqual(len(view.rows),1)
                    self.assertIn('unit:ram',view.subtree)
                    await pilot.click('#hw-clear')
                    app.query_one('#hw-view-select',Select).value='Timing'
                    await pilot.pause()
                    self.assertEqual(len(view.rows),3)
                    await pilot.click('#hw-filters')
                    app.query_one('#hw-check',Select).value='setup'
                    app.query_one('#hw-corner',Select).value='slow_85'
                    app.query_one('#hw-launch',Select).value='clk_a'
                    await pilot.pause()
                    self.assertEqual(len(view.rows),1)
                    await pilot.click('#hw-csv')
                    await pilot.click('#hw-json')
                    self.assertEqual(len(list((store.path/'exports').glob('*'))),2)
                    await pilot.click('#hw-filters')
                    await pilot.resize_terminal(80,24)
                    await pilot.pause()
                    self.assertGreater(app.query_one('#hw-table',DataTable).size.height,2)
                    await pilot.click('#hw-expand')
                    await pilot.pause()
                    self.assertIn('0.225',str(app.screen.query_one(Static).renderable))
                    await pilot.press('escape')
                    view.refresh_reports()
                    await app.workers.wait_for_complete()
                    self.assertEqual(view.value('view-select'),'Summary')

    async def test_full_dashboard_demo_narrow_manual_refresh_and_search(self):
        from app import Dashboard
        from dashboard import parser
        from textual.widgets import TabbedContent, Checkbox
        app=Dashboard(parser().parse_args(['--demo','--refresh','0']))
        with patch('hw_extract.subprocess.run',side_effect=AssertionError('demo must not invoke tools')):
            async with app.run_test(size=(80,24)) as pilot:
                await app.workers.wait_for_complete()
                await pilot.press('8')
                await app.workers.wait_for_complete()
                await pilot.pause()
                self.assertEqual(app.query_one('#tabs',TabbedContent).active,'hw')
                view=app.query_one(HWView)
                self.assertEqual(len(view.runs),1)
                table=app.query_one('#hw-table',DataTable)
                self.assertGreaterEqual(table.size.height,3)
                self.assertLessEqual(app.query_one('#hw-details').region.bottom,view.region.bottom)
                self.assertGreaterEqual(app.query_one('#hw-details').size.height,3)
                await pilot.resize_terminal(120,50)
                await pilot.pause()
                self.assertGreaterEqual(app.query_one('#hw-details').size.height,9)
                self.assertGreaterEqual(table.size.height,3)
                await pilot.resize_terminal(80,24)
                await pilot.pause()
                app.query_one('#hw-view-select',Select).value='Timing'
                await pilot.pause()
                self.assertEqual(len(view.rows),2)
                app.set_focus(None)
                await pilot.press('/')
                await pilot.pause()
                self.assertTrue(app.query_one('#hw-filters').has_class('visible'))
                self.assertEqual(app.focused.id,'filter-hw')
                app.query_one('#hw-violations',Checkbox).value=True
                await pilot.pause()
                self.assertEqual([r['slack'] for r in view.rows],[-.25])
                app.query_one('#hw-violations',Checkbox).value=False
                await pilot.pause()
                view.show_detail(view.rows[-1])
                selected=view.selected
                view.render_rows()
                self.assertEqual(view.selected,selected)
                with patch.object(view,'refresh_reports') as refresh:
                    app.refresh_all()
                    await app.workers.wait_for_complete()
                    refresh.assert_not_called()
                    app.action_refresh_all()
                    refresh.assert_called_once()
