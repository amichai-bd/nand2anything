"""Adverse checks of the actual phase-placement coroutine, no HDL."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

try:
    import stall_observation as obs
except ImportError:
    from src.nand2linux.dv.reset import stall_observation as obs


class Wait:
    def __init__(self, kind): self.kind = kind
    def __await__(self):
        yield self.kind


class PlacementTests(unittest.TestCase):
    def run_schedule(self, *, live=12, accepted_live=None, accepts=1, ran=True,
                     name='dirty_eviction', console=1, status=1):
        values = dict(clk=0, retire_count=int(ran), warm_live=live, console_count=console,
                      warm_accept_count=0, warm_accept_live=0, warm_accept_writes=0,
                      host_address=0, host_data=0, host_mask=0, host_cmd=0, host_status=status)
        dut = SimpleNamespace(**{key: SimpleNamespace(value=value) for key, value in values.items()})
        program = SimpleNamespace(name=name, settle_cycles=3)
        timeline = []
        writes = 10
        falling = 0
        with (patch.object(obs, 'FallingEdge', lambda clk: Wait('fall')),
             patch.object(obs, 'RisingEdge', lambda clk: Wait('rise')),
             patch.object(obs, 'ReadOnly', lambda: Wait('readonly')),
              patch.object(obs, 'Timer', lambda n, unit: Wait('settle'))):
            coro = obs.request_when_live(dut, program, 0x20000108, 0x5741524d, 0, 0)
            try:
                while True:
                    event = coro.send(None)
                    timeline.append((event, dut.host_cmd.value))
                    if event == 'fall':
                        falling += 1
                        # A write BEFORE host acceptance must enter the baseline,
                        # and cannot satisfy a post-acceptance drain delta.
                        if falling == 1: writes += 1
                    elif event == 'rise' and dut.host_cmd.value == 2:
                        dut.warm_accept_count.value += accepts
                        dut.warm_accept_live.value = live if accepted_live is None else accepted_live
                        dut.warm_accept_writes.value = writes
            except StopIteration as end:
                return end.value, timeline, dut
            finally:
                coro.close()

    def test_actual_coroutine_acceptance_edge_baseline_and_single_write(self):
        result, timeline, dut = self.run_schedule()
        self.assertEqual(result, (1, 11))
        self.assertEqual(sum(event == 'rise' and cmd == 2 for event, cmd in timeline), 1)
        self.assertEqual(dut.host_cmd.value, 0)
        self.assertEqual(timeline[:3], [('fall', 0), ('readonly', 0), ('settle', 0)])
        self.assertEqual(11 - result[1], 0, 'a pre-acceptance write is not drain progress')

    def test_actual_coroutine_phase_disappears_or_acceptance_wrong(self):
        for kwargs in ({'accepted_live': 0}, {'accepted_live': 4}, {'accepts': 0}, {'accepts': 2}, {'status': 2}):
            with self.subTest(kwargs=kwargs), self.assertRaises(AssertionError):
                self.run_schedule(**kwargs)

    def test_actual_coroutine_bounded_absent_phase_or_no_program_activity(self):
        # dirty_eviction needs both the queued writeback and the store fill.
        for kwargs in ({'live': 0}, {'live': 4}, {'live': 8}, {'ran': False},
                       {'name': 'uart_tx', 'console': 0}):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(AssertionError, 'not found in 3 cycles'):
                self.run_schedule(**kwargs)

    def test_actual_coroutine_each_exact_live_phase(self):
        for name, mask in obs.LIVE_MASK.items():
            with self.subTest(name=name):
                result, _, _ = self.run_schedule(name=name, live=mask)
                self.assertEqual(result, (1, 11))

    def test_first_retire_exact_entry_instruction_and_no_trap(self):
        correct = dict(pc=0x80000000, instruction=0x80010537, trap=0)
        obs.first_retire_check(True, correct, 0x80000000, 0x80010537)
        for seen, record in ((False, correct), (True, dict(correct, pc=0x80000004)),
                             (True, dict(correct, instruction=0)), (True, dict(correct, trap=1))):
            with self.subTest(seen=seen, record=record), self.assertRaises(AssertionError):
                obs.first_retire_check(seen, record, 0x80000000, 0x80010537)


if __name__ == '__main__': unittest.main()
