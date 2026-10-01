"""Adversaries for exact effects, nonzero SC failure and actual pre-edge driver."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from src.nand2linux.dv.memory.atomic_boundary_oracle import (
    READ, WRITE, LR, SC, ADD, check_events, check_result, check_reset, expected)
from src.nand2linux.dv.memory.test_atomic_boundary import Driver, FIELDS


class Oracle(unittest.TestCase):
    def test_duplicate_missing_wrong_owner_data_and_lanes(self):
        events = [{'command': READ, 'address': 0x80002000, 'data': 0, 'bytes': 15, 'signed': 0},
                  {'command': WRITE, 'address': 0x80002000, 'data': 34, 'bytes': 15, 'signed': 0}]
        wanted = expected(ADD, 0x80002000, 27, 7)
        check_events(events, wanted)
        for bad in (events[:1], events + events[-1:], list(reversed(events))):
            with self.assertRaises(AssertionError): check_events(bad, wanted)
        for key, value in (('command', READ), ('address', 0x80002004),
                           ('data', 35), ('bytes', 7), ('signed', 1)):
            bad = [events[0], dict(events[1], **{key: value})]
            with self.assertRaises(AssertionError): check_events(bad, wanted)

    def test_sc_failure_not_exact_one_and_effects_not_discarded(self):
        sample = dict.fromkeys(FIELDS, 0)
        sample.update(done=1, busy=1, effect_address=0x40002000, effect_bytes=15)
        for failure in (1, 2, 0xffffffff):
            sample['result'] = failure
            check_result(sample, SC, 7, 0x40002000, 27)
        for key, value in (('result', 0), ('done', 0), ('busy', 0),
                           ('effect_command', WRITE), ('effect_address', 0x40002004),
                           ('effect_data', 27), ('effect_bytes', 0),
                           ('effect_signed', 1), ('request_valid', 1)):
            with self.assertRaises(AssertionError):
                check_result(dict(sample, **{key: value}), SC, 7, 0x40002000, 27)

    def test_reset_rejects_each_stale_ownership_effect(self):
        sample = dict.fromkeys(FIELDS, 0)
        check_reset(sample)
        for key in ('busy', 'done', 'request_valid', 'result', 'effect_command',
                    'effect_address', 'effect_data', 'effect_bytes', 'effect_signed'):
            with self.assertRaises(AssertionError): check_reset(dict(sample, **{key: 1}))

    def test_registered_scope_and_bound(self):
        root = Path(__file__).resolve().parents[4]
        target = json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']['n2l_atomic_boundary']
        self.assertEqual((target['clock_hz'], target['max_cycles'], target['timeout_seconds'], target['default_seed']),
                         (25000000, 2000, 60, 85))
        self.assertEqual(target['sources'], ['src/nand2linux/dv/memory/n2l_atomic_boundary_lint.v',
            'src/nand2linux/rtl/core/n2l_pkg.sv',
            'src/nand2linux/rtl/ls/n2l_atomic.sv', 'src/nand2linux/dv/memory/n2l_atomic_boundary_fixture.sv'])
        fixture = (root/target['sources'][-1]).read_text()
        self.assertNotIn('backend_wait', fixture)
        self.assertNotIn('u_atomic.', fixture)


class Signal:
    value = 0


class FakeDut:
    def __getattr__(self, key):
        signal = Signal()
        setattr(self, key, signal)
        return signal


class ActualDriverPhase(unittest.IsolatedAsyncioTestCase):
    async def exercise(self, reset=False, cancel_pending=False):
        dut = FakeDut()
        d = Driver(dut)
        calls = 0
        before_loaded = []

        async def timer(*args, **kwargs):
            nonlocal calls
            calls += 1
            preedge = calls % 2 == 1
            if preedge:
                before_loaded.append(int(dut.loaded_word.value))
            # READ is offered only at E. E+1 is the idle WAIT response edge;
            # every post-edge observation is poisoned with a destructive WRITE.
            dut.request_valid.value = int(calls == 1 or not preedge)
            dut.request_command.value = READ if preedge else WRITE
            dut.request_address.value = 0x80002004 if preedge and calls > 1 else 0x80002000
            dut.request_data.value = 99
            dut.request_bytes.value = 15
            dut.request_signed.value = 0

        with patch('src.nand2linux.dv.memory.test_atomic_boundary.Timer', timer):
            await d.edge(rst=int(reset))
            self.assertEqual(int(dut.loaded_word.value), 0)  # no response after E
            self.assertEqual(d.pending_read, None if reset else 7)
            await d.edge(rst=int(cancel_pending))  # E+1 returns, unless reset cancels it
            wanted = 0 if reset or cancel_pending else 7
            self.assertEqual(int(dut.loaded_word.value), wanted)
            self.assertIsNone(d.pending_read)
            await d.edge(rst=0)  # E+2 MODIFY boundary sees the aligned response
        self.assertEqual(before_loaded, [0, 0, wanted])
        self.assertEqual(d.memory[0x80002000], 7)  # post-edge WRITE never consumed
        self.assertEqual(d.memory[0x80002004], 19)
        self.assertEqual(len(d.events), 0 if reset else 1)
        self.assertEqual(int(dut.loaded_word.value), wanted)
        if not reset:
            self.assertEqual(d.events[0]['command'], READ)
        return d

    async def test_preedge_only_and_reset_priority(self):
        await self.exercise()
        await self.exercise(reset=True)

    async def test_reset_cancels_pending_read_before_response(self):
        await self.exercise(cancel_pending=True)

    async def test_finite_cycle_ceiling(self):
        d = Driver(FakeDut())
        d.cycles = 2000
        with self.assertRaises(AssertionError): await d.edge()


if __name__ == '__main__': unittest.main()
