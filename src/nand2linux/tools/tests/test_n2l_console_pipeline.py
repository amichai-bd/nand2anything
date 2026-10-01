"""Pipeline model: chip truth, remembered estimates and the background step runner. Offline, fast."""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from src.nand2linux.tools import n2l_console_pipeline as p
from src.nand2linux.tools import n2l_workbench as host

host.WORKDIR.mkdir(exist_ok=True)


def controller(connection='disconnected', mode='unknown', health='ok', port='COM9', fault=None, busy=False):
    status = SimpleNamespace(connection=connection, mode=mode, health=health, port=port, baud=115200, fault=fault)
    return SimpleNamespace(model=SimpleNamespace(status=status), busy=busy, live_controls=None)


class HistoryTests(unittest.TestCase):
    def test_defaults_then_median_and_last_result(self):
        with tempfile.TemporaryDirectory(dir=host.WORKDIR) as d:
            h = p.History(Path(d) / 'pipeline.json')
            self.assertEqual((h.estimate('connect'), h.source('connect')), (20, 'default'))
            for s in (10, 30, 20):
                h.record('connect', s, True, 'ok')
            h.record('connect', None, False, 'refused')          # failures never enter the estimate
            again = p.History(Path(d) / 'pipeline.json')
            self.assertEqual((again.estimate('connect'), again.source('connect')), (20, 'history'))
            self.assertEqual(again.last('connect')['ok'], False)
            self.assertIn('ago', p.age_text(again.last('connect')['when']))


class StepRunTests(unittest.TestCase):
    def test_progress_log_and_error_reporting(self):
        gate = threading.Event()
        def work(step):
            step.note('start'); gate.wait(2); step.fraction = 0.5; return 'fine'
        run = p.StepRun('verify-sdk', work, 10)
        time.sleep(0.05)
        self.assertFalse(run.done); self.assertIsNone(run.progress()); self.assertEqual(run.tail(), ['start'])
        gate.set(); run.thread.join(2)
        self.assertTrue(run.done); self.assertEqual((run.result, run.error, run.progress()), ('fine', None, 0.5))
        failed = p.StepRun('verify-sdk', lambda step: 1 / 0, 10); failed.thread.join(2)
        self.assertIn('division', failed.error)


class EvaluateTests(unittest.TestCase):
    def chips(self, ctl, wb=None, **kw):
        with tempfile.TemporaryDirectory(dir=host.WORKDIR) as d:
            h = p.History(Path(d) / 'pipeline.json')
            return {c['key']: c for c in p.evaluate(ctl, wb or SimpleNamespace(remote=None, result=None), h, **kw)}

    def test_disconnected_synced_and_live_states(self):
        c = self.chips(controller())
        # fpga sof programmed uart monitor linux bridge screen sdk program (the Monitor chip landed with #171)
        self.assertEqual([c[k]['state'] for k in p.ORDER], ['unknown'] * 3 + ['unknown', 'unknown', 'unknown', 'unknown', 'unknown', 'bad', 'unknown'])
        self.assertEqual(c['uart']['action'], 'connect'); self.assertEqual(c['uart']['estimate'], 20)
        self.assertEqual(c['sdk']['action'], 'settings')
        c = self.chips(controller('connected', 'linux'), sdk_manifest=__file__)
        self.assertEqual((c['uart']['state'], c['linux']['state'], c['screen']['state'], c['sdk']['state']), ('ok', 'ok', 'bad', 'ok'))
        self.assertEqual((c['bridge']['state'], c['bridge']['action'], c['bridge']['estimate']), ('unknown', 'bridge-probe', 2))
        ctl = controller('connected', 'linux'); ctl.bridge_present, ctl.bridge_info = True, {'version': 1, 'mode': 0}
        c = self.chips(ctl, sdk_manifest=__file__)
        self.assertEqual((c['bridge']['state'], c['bridge']['detail'], c['bridge']['action']), ('ok', 'bridge v1 present, mode 0', None))
        ctl = controller('connected', 'bridge'); ctl.bridge_present, ctl.bridge_info = True, {'version': 1, 'mode': 0, 'token': 'c0ffee01'}
        c = self.chips(ctl, sdk_manifest=__file__)
        self.assertEqual((c['bridge']['state'], c['screen']['state']), ('ok', 'ok'))
        self.assertIn('token c0ffee01', c['bridge']['detail']); self.assertIn('hardware bridge', c['screen']['detail'])
        ctl = controller('connected', 'linux'); ctl.bridge_present = False
        c = self.chips(ctl, sdk_manifest=__file__)
        self.assertEqual((c['bridge']['state'], c['bridge']['detail'], c['bridge']['action']), ('ok', 'no bridge in this bitstream: relay path', 'bridge-probe'))
        self.assertEqual((c['screen']['action'], c['screen']['estimate']), ('screen', 25))
        c = self.chips(controller('connected', 'live', 'busy'))
        self.assertEqual((c['linux']['state'], c['screen']['state'], c['screen']['action']), ('ok', 'ok', 'return'))
        c = self.chips(controller('connected', 'linux'), screen_running=True)
        self.assertEqual(c['screen']['state'], 'running')
        c = self.chips(controller('connected', 'unknown', 'faulted', fault='parse error'))
        self.assertEqual((c['linux']['state'], c['linux']['action']), ('bad', 'recover'))
        c = self.chips(controller('close-unknown'))
        self.assertEqual((c['uart']['state'], c['uart']['action']), ('bad', None))

    def test_monitor_chip_states_and_gating(self):
        """Monitor (#171): its action is offered only where the boot ROM still listens (connected, mode
        unknown/loader, idle); results are remembered with their age; in mode monitor the chip is live
        truth and Linux/Screen say the ROM is gone; once Linux is loaded the monitor is not offered."""
        with tempfile.TemporaryDirectory(dir=host.WORKDIR) as d:
            h = p.History(Path(d) / 'pipeline.json')
            wb = SimpleNamespace(remote=None, result=None)
            def chips(ctl, **kw):
                return {c['key']: c for c in p.evaluate(ctl, wb, h, **kw)}
            self.assertEqual(list(p.ORDER).index('monitor'), list(p.ORDER).index('uart') + 1)
            self.assertEqual(p.LABELS['monitor'], 'Monitor')
            c = chips(controller())['monitor']
            self.assertEqual((c['state'], c['action'], c['source']), ('unknown', None, '?')); self.assertIn('connect first', c['detail'])
            self.assertIn('fast SoC-level check before loading Linux', c['detail'])
            c = chips(controller('connected', 'unknown'))['monitor']
            self.assertEqual((c['state'], c['action'], c['action_label'], c['estimate']), ('unknown', 'monitor', 'Run monitor', 30))
            self.assertIn('not run', c['detail'])
            self.assertEqual(chips(controller('connected', 'loader'))['monitor']['action'], 'monitor')
            self.assertIsNone(chips(controller('connected', 'unknown', busy=True))['monitor']['action'])
            # Same guards as the app's can_run_monitor: faulted, quarantined/passive or live-blocked never offer it
            self.assertIsNone(chips(controller('connected', 'unknown', 'faulted', fault='x'))['monitor']['action'])
            self.assertIsNone(chips(controller('connected', 'unknown', 'passive'))['monitor']['action'])
            blocked = controller('connected', 'unknown'); blocked.live_blocked = True
            self.assertIsNone(chips(blocked)['monitor']['action'])
            passive = controller('connected', 'unknown'); passive.session = SimpleNamespace(passive_only=True)
            self.assertIsNone(chips(passive)['monitor']['action'])
            c = chips(controller('connected', 'linux'))['monitor']
            self.assertEqual((c['state'], c['action']), ('unknown', None)); self.assertIn('runs before Linux', c['detail'])
            c = chips(controller('connected', 'unknown'), monitor_running=True)['monitor']
            self.assertEqual((c['state'], c['action']), ('running', None))
            # A result is remembered: ok with its digest and age, offered again where the ROM listens
            h.record('monitor', 12.5, True, '9/9 PASS ac54112d', digest='ac54112d')
            c = chips(controller())['monitor']
            self.assertEqual((c['state'], c['source'], c['action']), ('ok', 'last known', None)); self.assertIn('9/9 PASS ac54112d', c['detail']); self.assertIn('ago', c['age'])
            c = chips(controller('connected', 'unknown'))['monitor']
            self.assertEqual((c['state'], c['action'], c['estimate']), ('ok', 'monitor', 12.5))
            c = chips(controller('connected', 'monitor'))
            self.assertEqual((c['monitor']['state'], c['monitor']['action'], c['monitor']['source']), ('ok', None, 'live'))
            self.assertIn('boot ROM again', c['monitor']['detail'])
            self.assertEqual((c['programmed']['state'], c['linux']['state'], c['linux']['action'], c['screen']['state']), ('ok', 'unknown', None, 'unknown'))
            self.assertIn('monitor report answered', c['programmed']['detail']); self.assertIn('boot ROM again', c['linux']['detail'])
            h.record('monitor', None, False, '2 FAIL: sdram, clint ac54112d', failed='sdram,clint')
            c = chips(controller('connected', 'unknown'))['monitor']
            self.assertEqual((c['state'], c['action'], c['estimate']), ('bad', 'monitor', 12.5)); self.assertIn('run again', c['detail'])
            self.assertEqual(chips(controller('connected', 'monitor'))['monitor']['state'], 'bad')
            self.assertEqual(chips(controller('connected', 'linux'))['monitor']['action'], None)
            self.assertIn('✘ Monitor', p.strip_text(list(chips(controller('connected', 'unknown')).values())))

    def test_sof_chip_names_stale_boot_inputs_and_offers_the_rebuild(self):
        """A configured boot ROM directory whose declared inputs changed turns the SOF chip bad in every SOF
        state, appends the named inputs and relabels the one action; a fresh or blank one changes nothing."""
        stale = {'path': '/w/boot166-01', 'name': 'boot166-01', 'detail': 'boot inputs stale: memory_map.h (cae536bce62a → 1a2b3c4d5e6f) — boot166-01 was built before they changed',
                 'stale': [{'name': 'src/nand2linux/sw/include/n2l/memory_map.h', 'recorded': 'c' * 64, 'current': '1' * 64}]}
        fresh = dict(stale, stale=[], detail='boot166-01: boot inputs fresh (9 recorded)')
        sof = {'path': '/w/a.sof', 'name': 'a.sof', 'mtime': 0, 'stale': False, 'detail': 'sources unchanged (3 recorded)'}
        for boot in (None, {'path': '', 'stale': [], 'detail': 'build'}, fresh, dict(fresh, stale=None)):
            c = self.chips(controller(), sof=sof, boot=boot)['sof']
            self.assertEqual((c['state'], c['action'], c['action_label']), ('ok', 'synth', 'Synthesize'))
            self.assertNotIn('boot inputs stale', c['detail'])
            self.assertEqual(self.chips(controller(), boot=boot)['sof']['state'], 'unknown')
        c = self.chips(controller(), sof=sof, boot=stale)['sof']
        self.assertEqual((c['state'], c['action'], c['action_label'], c['estimate']), ('bad', 'synth', 'Rebuild boot dir and synthesize', 152))
        self.assertTrue(c['detail'].startswith('a.sof')); self.assertIn('; boot inputs stale: memory_map.h (cae536bce62a → 1a2b3c4d5e6f)', c['detail'])
        c = self.chips(controller(), boot=stale)['sof']                                   # no SOF yet
        self.assertEqual((c['state'], c['action_label']), ('bad', 'Rebuild boot dir and synthesize')); self.assertIn('boot inputs stale', c['detail'])
        self.assertIn('✘ SOF', p.strip_text(list(self.chips(controller(), boot=stale).values())))

    def test_program_chip_follows_build_upload_and_child(self):
        wb = SimpleNamespace(remote=None, result={'status': 'validated'})
        self.assertEqual(self.chips(controller(), wb)['program']['state'], 'ok')
        wb = SimpleNamespace(remote=SimpleNamespace(child_state='State.RUNNING', uploaded=None), result=None)
        self.assertEqual(self.chips(controller(), wb)['program']['state'], 'running')
        wb = SimpleNamespace(remote=SimpleNamespace(child_state=None, uploaded={'path': '/host/hello', 'bytes': 12}), result=None)
        self.assertIn('/host/hello', self.chips(controller(), wb)['program']['detail'])
        self.assertIn('✔ UART', p.strip_text(list(self.chips(controller('connected', 'linux')).values())))


if __name__ == '__main__':
    unittest.main()
