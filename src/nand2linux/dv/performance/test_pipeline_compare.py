"""Adversarial comparison checks: reject changed work and dropped side effects."""

import copy
import unittest

from .pipeline_compare import compare


class Comparison(unittest.TestCase):
    def setUp(self):
        self.report = dict(metadata=dict(source_sha256='a', binary_sha256='b',
            compiler='fixed', repetitions=[1, 7], environment='ideal memory',
            seed=101, max_cycles=100000), results=[dict(kernel=str(i), n=1,
            checksum=42, kernel_retired=5, instret_observed=8, instret_expected=8,
            cycles=10) for i in range(28)])
        self.trace = [dict(order=0, cycle=1, pc=0, instruction=0x202023,
            rf_write=0, rd=0, data=0, memory_valid=1, memory_write=1,
            address=64, wdata=42)]

    def test_equal_work_can_have_different_cycles(self):
        candidate = copy.deepcopy(self.report)
        candidate['results'][0]['cycles'] = 12
        trace = copy.deepcopy(self.trace)
        trace[0]['cycle'] = 5
        result = compare(self.report, candidate, self.trace, trace)
        self.assertEqual(result['results'][0]['cycle_delta'], 2)

    def test_rejects_changed_binary_or_memory(self):
        for key in ('binary_sha256', 'environment', 'repetitions'):
            candidate = copy.deepcopy(self.report)
            candidate['metadata'][key] = 'different'
            with self.subTest(key=key), self.assertRaisesRegex(AssertionError, 'changed condition'):
                compare(self.report, candidate, self.trace, self.trace)

    def test_rejects_missing_duplicate_reordered_and_wrong_address(self):
        for change in ('missing', 'duplicate', 'order', 'address', 'instruction'):
            trace = copy.deepcopy(self.trace)
            if change == 'missing':
                trace.clear()
            elif change == 'duplicate':
                trace.append(dict(trace[0]))
            else:
                trace[0][change] += 4
            with self.subTest(change=change), self.assertRaises(AssertionError):
                compare(self.report, self.report, self.trace, trace)

    def test_rejects_changed_checksum_and_counter_oracle_failure(self):
        for key in ('checksum', 'instret_expected'):
            candidate = copy.deepcopy(self.report)
            candidate['results'][0][key] += 1
            with self.subTest(key=key), self.assertRaises(AssertionError):
                compare(self.report, candidate, self.trace, self.trace)
