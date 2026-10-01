"""The shared monitor report oracle (#171): the same parser judges Verilator and board reports."""
import unittest

from src.nand2linux.tools import n2l_monitor_report as rep


def lines(digest8='ac54112d', *, echo=True, fail=(), summary=None, report=None, extra=()):
    checks = [f"{name} {'FAIL' if name in fail else 'PASS'} key=1" for name in rep.CHECKS]
    banner = f'MONITOR 1 {digest8}'
    summary = summary or f'SUMMARY pass={len(rep.CHECKS) - len(fail)} fail={len(fail)}'
    report = report or 'REPORT ' + rep.report_digest([banner, *checks, summary])
    return ['', banner, *([chr(rep.ECHO_BYTE)] if echo else []), *checks, summary, report, *extra]


class ReportTests(unittest.TestCase):
    def test_check_list_and_digest_rule_are_the_specified_ones(self):
        self.assertEqual(rep.CHECKS, ('uart', 'vga', 'ps2', 'mailbox', 'window', 'sdram', 'clint', 'plic', 'warm_reset'))
        self.assertEqual(rep.ECHO_BYTE, 0x21)
        self.assertEqual(rep.report_digest(['a', 'b']), __import__('hashlib').sha256(b'a\nb\n').hexdigest())

    def test_pass_report_with_and_without_echo(self):
        for echo in (True, False):
            result = rep.parse(lines(echo=echo), expected_digest8='ac54112d')
            self.assertTrue(result['ok']); self.assertEqual(result['echo'], echo)
            self.assertEqual((result['passed'], result['failed'], result['digest8']), (9, [], 'ac54112d'))
            self.assertEqual([name for name, _, _ in result['checks']], list(rep.CHECKS))
            self.assertEqual(result['checks'][0], ('uart', True, 'key=1'))
            self.assertEqual(rep.summary_text(result), '9/9 PASS ac54112d')
        self.assertTrue(rep.is_complete(lines())); self.assertFalse(rep.is_complete(lines()[:-1]))

    def test_fail_lines_are_a_result_not_an_error(self):
        result = rep.parse(lines(fail=('sdram', 'clint')))
        self.assertFalse(result['ok']); self.assertEqual(result['failed'], ['sdram', 'clint']); self.assertEqual(result['passed'], 7)
        self.assertEqual(rep.summary_text(result), '2 FAIL: sdram, clint ac54112d')

    def test_malformed_reports_are_rejected(self):
        good = lines()
        bad = {
            'no banner': good[2:],
            'version': ['', 'MONITOR 2 ac54112d'] + good[2:],
            'digest8': (good, {'expected_digest8': 'deadbeef'}),
            'missing check': [l for l in good if not l.startswith('ps2 ')],
            'reordered': good[:3] + [good[4], good[3]] + good[5:],
            'unknown check': good[:3] + ['bogus PASS x'] + good[3:],
            'no summary': [l for l in good if not l.startswith('SUMMARY')],
            'summary mismatch': lines(summary='SUMMARY pass=8 fail=1'),
            'no report': good[:-1],
            'wrong digest': lines(report='REPORT ' + '0' * 64),
            'trailing line': lines(extra=['KEY 01c']),
            'trap': ['', 'MONITOR 1 ac54112d', 'TRAP cause=2 epc=80200010 tval=0'],
            'runaway': ['x'] * (rep.MAX_LINES + 1),
            'empty': [],
        }
        for name, case in bad.items():
            case, kwargs = case if isinstance(case, tuple) else (case, {})
            with self.subTest(name=name), self.assertRaises(ValueError):
                rep.parse(case, **kwargs)
        self.assertEqual(rep.trap(bad['trap']), 'TRAP cause=2 epc=80200010 tval=0')
        self.assertIsNone(rep.trap(good))


if __name__ == '__main__':
    unittest.main()
