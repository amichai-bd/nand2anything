"""Adverse result XML cannot become green regression evidence."""
from contextlib import redirect_stderr
import io
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools/build"))
from cocotb_driver import check_results


class ResultTests(unittest.TestCase):
    def check(self, xml):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.xml"
            path.write_text(xml)
            with redirect_stderr(io.StringIO()):
                return check_results(path)

    def test_clean_case_passes(self):
        self.assertEqual(self.check('<testsuite tests="1"><testcase name="x"/></testsuite>'), 0)

    def test_nested_suites_validate_every_declared_result(self):
        clean = '<testsuite tests="1"><testsuite tests="1"><testcase/></testsuite></testsuite>'
        self.assertEqual(self.check(clean), 0)
        for attribute in ('errors="1"', 'failures="1"', 'skipped="1"', 'tests="2"'):
            nested = f'<testsuite tests="1"><testsuite {attribute}><testcase/></testsuite></testsuite>'
            self.assertEqual(self.check(nested), 1)

    def test_suite_and_case_failure_error_skip_all_rejected(self):
        for tag in ("failure", "error", "skipped"):
            with self.subTest(tag=tag):
                self.assertEqual(self.check(f'<testsuite tests="1"><testcase><{tag}/></testcase></testsuite>'), 1)
        for tag in ("failures", "errors", "skipped"):
            with self.subTest(tag=tag):
                self.assertEqual(self.check(f'<testsuite tests="1" {tag}="1"><testcase/></testsuite>'), 1)

    def test_missing_and_malformed_cases_rejected(self):
        for xml in ('<testsuite tests="1"/>', '<testsuite tests="0"><testcase/></testsuite>',
                    '<testsuites><testsuite tests="1"><testcase/></testsuite><testsuite tests="1"/></testsuites>',
                    '<testsuite tests="oops"><testcase/></testsuite>', '<broken', '<testsuites/>'):
            with self.subTest(xml=xml):
                self.assertEqual(self.check(xml), 1)
