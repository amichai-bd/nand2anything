"""Synthetic retirement streams prove diagnostic bounds and attribution limits."""
import hashlib
import asyncio
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from src.nand2linux.dv.platform.memset_probe import MemsetProbe, checked_code, next_probe_cycle, CONFIG, decode_shadow, shadow_snapshot


def fixture():
    pins = json.loads(CONFIG.read_text())
    words = [0] * (pins['code_bytes'] // 4)
    for offset, word in [(0, 0x00050293), (0x44, 0x00e286b3), (0x6c, 0x00b2a023),
                         (0xec, 0x08028293), (0x10c, 0x00008067)]:
        words[offset // 4] = word
    return pins, words


def event(probe, offset, rd=0, value=0, store=None):
    inside = 0 <= offset < len(probe.words) * 4
    return {'pc': probe.base + offset, 'instruction': probe.words[offset // 4] if inside else 0,
            'rf_write_en': bool(rd), 'rf_rd': rd, 'rf_data': value, 'trap': 0,
            'mem_valid': store is not None, 'mem_write': store is not None,
            'mem_addr': 0 if store is None else store[0],
            'mem_wdata': 0 if store is None else store[1], 'mem_byte_en': 15}


class MemsetProbeTests(unittest.TestCase):
    def setUp(self):
        self.pins, self.words = fixture()
        self.p = MemsetProbe(self.pins, self.words)
        self.p.begin(100)

    def test_shadow_unknown_zero_and_pinned_range(self):
        self.assertEqual(decode_shadow(0, 1, ('ra', 't0')), {'ra': 0, 't0': None})
        self.assertEqual(decode_shadow(0x1234567800000000, 2, ('ra', 't0')), {'ra': None, 't0': 0x12345678})
        fields = dict(code_base=self.pins['entry_pc'], code_end=self.pins['entry_pc'] + self.pins['code_bytes'],
                      registers=0, known=0, entry_seen=0, inside_seen=0)
        dut = SimpleNamespace(**{'memset_' + k: SimpleNamespace(value=v) for k, v in fields.items()})
        report = shadow_snapshot(dut, self.pins)
        self.assertTrue(all(v is None for v in report['registers'].values()))
        self.assertIsNone(report['entry']); self.assertIsNone(report['last_inside'])
        dut.memset_code_end.value += 4
        with self.assertRaisesRegex(ValueError, 'range'):
            shadow_snapshot(dut, self.pins)

    def test_entry_end_pointer_store_and_observed_return(self):
        p = self.p
        for cycle, offset, rd, value, store in [
            (100, 0, 5, 0xc0400000, None),
            (101, 0x44, 13, 0xc0401000, None),
            (102, 0x6c, 0, 0, (0x80800000, 0xcccccccc)),
            (103, 0xec, 5, 0xc0400080, None),
            (104, 0x10c, 0, 0, None),
            (105, 0x200, 0, 0, None),
        ]:
            p.observe(cycle, cycle, event(p, offset, rd, value, store))
        events = p.report()['windows'][0]['events']
        self.assertTrue(events[0]['entry_observed'])
        self.assertIsNone(events[0]['caller'])
        self.assertEqual(events[2]['store'], {'address': 0x80800000, 'data': 0xcccccccc,
                                             'byte_enable': 15, 'known_t0': 0xc0400000,
                                             'known_end_bound': 0xc0401000})
        self.assertTrue(events[3]['pointer_step']['matches_plus_128'])
        self.assertFalse(events[3]['pointer_step']['wrapped'])
        self.assertTrue(events[4]['return_observed'])
        self.assertEqual(events[5]['observed_return_target'], p.base + 0x200)

    def test_windows_and_missing_retirements_never_inherit_state(self):
        p = self.p
        p.observe(100, 10, event(p, 0, 5, 0x1000))
        p.observe(101, 11, event(p, 0x44, 13, 0x2000))
        p.observe(102, 15, event(p, 0xec, 5, 0x1080))
        step = p.report()['windows'][0]['events'][-1]['pointer_step']
        self.assertIsNone(step['before'])
        self.assertIsNone(step['end_bound'])
        self.assertIsNone(step['matches_plus_128'])
        p.begin(1000)
        p.observe(1000, 100, event(p, 0x6c, store=(0x1080, 0)))
        store = p.report()['windows'][-1]['events'][0]['store']
        self.assertIsNone(store['known_t0'])
        self.assertIsNone(store['known_end_bound'])
        self.assertNotIn('entry_observed', p.report()['windows'][-1]['events'][0])

    def test_gap_after_return_or_trap_does_not_fabricate_caller(self):
        p = self.p
        p.observe(100, 1, event(p, 0x10c))
        p.observe(101, 3, event(p, 0x200))
        self.assertNotIn('observed_return_target', p.report()['windows'][0]['events'][-1])
        p.begin(200)
        trap = event(p, 0x10c)
        trap['trap'] = 1
        self.assertFalse(p.observe(200, 4, trap))
        self.assertNotIn('return_observed', p.report()['windows'][-1]['events'][0])

    def test_pointer_wrap_and_wrong_increment_are_distinct(self):
        p = self.p
        p.observe(100, 1, event(p, 0, 5, 0xffffffc0))
        p.observe(101, 2, event(p, 0xec, 5, 0x40))
        wrapped = p.report()['windows'][0]['events'][-1]['pointer_step']
        self.assertTrue(wrapped['wrapped'])
        self.assertTrue(wrapped['matches_plus_128'])
        p.observe(102, 3, event(p, 0xec, 5, 0x90))
        self.assertFalse(p.report()['windows'][0]['events'][-1]['pointer_step']['matches_plus_128'])

    def test_code_mismatch_cannot_be_labelled_memset(self):
        bad = event(self.p, 0, 5, 123)
        bad['instruction'] ^= 1
        self.assertFalse(self.p.observe(100, 1, bad))
        recorded = self.p.report()['windows'][0]['events'][0]
        self.assertNotIn('entry_observed', recorded)
        self.assertIn('code mismatch', recorded['attribution'])

    def test_fixed_storage_duplicate_and_cycle_bounds(self):
        p = self.p
        p.observe(100, 1, event(p, 0x6c, store=(0x8000, 0)))
        p.observe(101, 1, event(p, 0x6c, store=(0x8000, 0)))
        self.assertEqual(len(p.report()['windows'][0]['events']), 1)
        self.assertFalse(p.observe(357, 2, event(p, 0x6c)))
        for window in range(100):
            p.begin(window * 1000)
            for sample in range(300):
                p.observe(window * 1000 + sample, sample, event(p, 0x6c, store=(sample * 4, 0)))
            p.probe(window, window, event(p, 0))
        report = p.report()
        self.assertEqual(len(report['windows']), 16)
        self.assertEqual(len(report['probes']), 64)
        self.assertEqual(report['discarded_windows'], 85)
        self.assertEqual(report['discarded_probes'], 36)
        self.assertTrue(all(len(w['events']) <= 257 for w in report['windows']))

    def test_cadence_includes_timeout_without_broad_sampling(self):
        for limit in (200_000_000, 300_000_000):
            with self.subTest(limit=limit):
                cycle, deadlines = 0, []
                while (deadline := next_probe_cycle(cycle, limit, self.pins['probe_period_cycles'], self.pins['window_cycles'])) is not None:
                    deadlines.append(deadline)
                    cycle = min(deadline + self.pins['window_cycles'], limit - 1)
                self.assertEqual(len(deadlines), limit // 1_000_000)
                self.assertEqual(deadlines[-1], limit - 257)
                self.assertLessEqual(len(deadlines) * (self.pins['window_cycles'] + 1), (limit // 1_000_000) * 257)
                self.assertIsNone(next_probe_cycle(limit, limit, 1_000_000))

    def test_elf_and_image_binding_reject_missing_changed_and_wrong_code(self):
        root = Path(__file__).resolve().parents[4] / 'workdir/unit-tests'
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as temporary:
            path = Path(temporary)
            code = struct.pack('<' + 'I' * len(self.words), *self.words)
            elf = path / 'vmlinux'
            elf.write_bytes(code)
            pins = dict(self.pins, code_file_offset=0,
                        vmlinux_sha256=hashlib.sha256(code).hexdigest(),
                        code_sha256=hashlib.sha256(code).hexdigest())
            cfg = path / 'pins.json'
            cfg.write_text(json.dumps(pins))
            image = {'components': [{'file': 'Image', 'sha256': pins['kernel_image_sha256']}]}
            with patch('src.nand2linux.dv.platform.memset_probe.CONFIG', cfg):
                self.assertEqual(checked_code(str(elf), image)[1], tuple(self.words))
                for name in (None, 'relative', str(path / 'absent')):
                    with self.assertRaises(ValueError):
                        checked_code(name, image)
                with self.assertRaisesRegex(ValueError, 'image binding'):
                    checked_code(str(elf), {'components': []})
                elf.write_bytes(code + b'!')
                with self.assertRaisesRegex(ValueError, 'vmlinux hash'):
                    checked_code(str(elf), image)
                elf.write_bytes(code)
                pins['code_file_offset'] = 4
                cfg.write_text(json.dumps(pins))
                with self.assertRaisesRegex(ValueError, 'code pin'):
                    checked_code(str(elf), image)


class SamplerCadenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_actual_coroutine_has_bounded_wakeups_and_terminal_probe(self):
        for limit in (200_000_000, 300_000_000):
            with self.subTest(limit=limit):
                await self.exercise_sampler('continuous', limit)

    async def test_invalid_coarse_edges_wait_for_real_retirement(self):
        for limit in (200_000_000, 300_000_000):
            with self.subTest(limit=limit):
                await self.exercise_sampler('delayed', limit)

    async def test_terminal_only_call_is_captured_before_timeout(self):
        for limit in (200_000_000, 300_000_000):
            with self.subTest(limit=limit):
                await self.exercise_sampler('terminal-only', limit)

    async def exercise_sampler(self, mode, limit):
        from src.nand2linux.dv.platform import test_linux_shell_soc as harness
        pins, words = fixture()
        probe = MemsetProbe(pins, words)
        dut = SimpleNamespace(cycles=SimpleNamespace(value=0),
                              retire_count=SimpleNamespace(value=0), clk=object(), rst=object())
        timers, edges = [], []

        async def timer(delay, unit):
            self.assertEqual(unit, 'ns')
            self.assertGreater(delay, 0)
            timers.append(delay)
            dut.cycles.value += delay // 40
            dut.retire_count.value = dut.cycles.value
            await asyncio.sleep(0)

        async def edge(clock):
            self.assertIs(clock, dut.clk)
            edges.append(dut.cycles.value)
            dut.cycles.value += 1
            dut.retire_count.value += 1

        async def settled():
            pass

        async def reset_released(signal):
            self.assertIs(signal, dut.rst)

        def observed(_):
            cycle = dut.cycles.value
            final_start = limit - 1 - pins['window_cycles']
            if mode == 'continuous':
                return event(probe, 0x6c, store=(0x80000000, 0))
            if mode == 'terminal-only' and cycle < final_start:
                return None
            offset = cycle - final_start if cycle >= final_start else cycle % pins['probe_period_cycles']
            # All coarse edges are invalid, as in the failed real run. Later
            # valid retirements establish only actually observed pointer state.
            if offset == 0:
                return None
            if offset == 1:
                return event(probe, 0x6c, store=(0xc0400000, 0))
            if offset == 2:
                return event(probe, 0xec, 5, 0xc0400080)
            if offset == 3:
                return event(probe, 0xec, 5, 0xc0400100)
            return event(probe, 0x200)

        with patch.object(harness, 'Timer', timer), patch.object(harness, 'RisingEdge', edge), \
                patch.object(harness, 'FallingEdge', reset_released), \
                patch.object(harness, 'ReadOnly', settled), \
                patch.object(harness, 'observation', observed):
            await harness.sample_memset(dut, probe, limit)
        probes = limit // pins['probe_period_cycles']
        self.assertEqual(len(timers), probes)
        self.assertLessEqual(len(edges), probes * 256)
        self.assertLessEqual(probe.sample_count, probes * 257)
        self.assertEqual(probe.report()['probes'][-1]['cycle'], limit - 257)
        self.assertLessEqual(dut.cycles.value, limit - 1)
        self.assertEqual(len(probe.report()['windows']), 1 if mode == 'terminal-only' else 16)
        if mode != 'continuous':
            self.assertTrue(all(p['pc'] is None for p in probe.report()['probes']))
            self.assertEqual(probe.report()['windows'][-1]['start_cycle'], limit - 256)
            for window in probe.report()['windows']:
                events = window['events']
                self.assertIsNone(events[0]['store']['known_t0'])
                self.assertIsNone(events[1]['pointer_step']['before'])
                self.assertTrue(events[2]['pointer_step']['matches_plus_128'])
                self.assertIsNone(events[2]['pointer_step']['end_bound'])
                self.assertFalse(any(e.get('entry_observed') for e in events))
