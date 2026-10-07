"""Fail-closed warm-only diagnostic admission; no HDL execution."""
from dataclasses import replace
import unittest

from src.nand2linux.tools.tests import test_rtl_paths as paths


class WarmSocAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.targets = paths.build.load_targets(paths.ROOT/'src/nand2linux/cfg/targets.json', paths.ROOT)

    def read(self, name):
        return (paths.ROOT/name).read_bytes()

    def check(self, targets=None, read=None):
        paths.check_warm_soc_admission(self.targets if targets is None else targets, read or self.read)

    def test_exact_current_admission(self):
        self.check()
        body = self.read(paths.WARM_SOC_LINT).decode()
        lines = [line for line in body.splitlines() if line.startswith('lint_off')]
        # #301 pruned the five subjects that match nothing on either warm target (12 -> 2)
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertIsNotNone(paths.HALT_LINT_LINE_RE.fullmatch(line))
        self.assertEqual(sum('-rule SYNCASYNCNET ' in line for line in lines), 2)

    def test_reject_control_broadening_and_changed_subject(self):
        original = self.read(paths.WARM_SOC_LINT)
        variants = [original.replace(b'n2l_soc.sv', b'*.sv'),
                    original.replace(b'rst_func_i', b'rst_func_q'),
                    original.replace(b'SYNCASYNCNET', b'UNUSEDSIGNAL'),
                    original.replace(b'n2l_halt_fixture.u_n2l_soc.rst_func_i', b'*'),
                    original + b'lint_off -rule WIDTH\n',
                    b'\n'.join(original.splitlines()[:-1]) + b'\n']
        for changed in variants:
            with self.subTest(changed=changed), self.assertRaises(AssertionError):
                self.check(read=lambda name: changed if name == paths.WARM_SOC_LINT else self.read(name))

    def test_reject_old_control_or_hdl_or_header_drift(self):
        for changed_path in (paths.HALT_LINT, 'src/nand2linux/rtl/other/n2l_soc.sv',
                             'src/common/rtl/macros.vh', 'src/common/rtl/assertion_macros.vh'):
            with self.subTest(path=changed_path), self.assertRaises(AssertionError):
                self.check(read=lambda name: self.read(name) + (b'\n' if name == changed_path else b''))

    def test_reject_companion_in_other_target(self):
        for name in ('n2l_halt_regression', 'n2l_linux_rom_shell', 'n2l_ps2_soc_fault'):
            target = self.targets[name]
            changed = dict(self.targets, **{name: replace(target, sources=tuple(target.sources) + (paths.WARM_SOC_LINT,))})
            with self.subTest(target=name), self.assertRaises(AssertionError):
                self.check(changed)

    def test_reject_missing_duplicate_reordered_companion(self):
        for name in paths.WARM_HALT_TARGET_NAMES:
            target = self.targets[name]
            sources = list(target.sources)
            variants = [sources[:1] + sources[2:], sources[:1] + [paths.WARM_SOC_LINT] + sources[1:],
                        [sources[1], sources[0]] + sources[2:]]
            for variant in variants:
                with self.subTest(target=name, sources=variant[:3]), self.assertRaises(AssertionError):
                    self.check(dict(self.targets, **{name: replace(target, sources=variant)}))

    def test_reject_missing_target(self):
        for name in paths.WARM_HALT_TARGET_NAMES:
            with self.subTest(target=name), self.assertRaises(AssertionError):
                self.check({key: value for key, value in self.targets.items() if key != name})

    def test_reject_coordinated_peer_top_clock_visibility_drift(self):
        for fields in ({'top': 'wrong_top'}, {'clock_hz': 12500000}, {'public_depth': 2}):
            changed = {name: replace(target, **fields) for name, target in self.targets.items()}
            with self.subTest(fields=fields), self.assertRaises(AssertionError):
                self.check(changed)


if __name__ == '__main__':
    unittest.main()
