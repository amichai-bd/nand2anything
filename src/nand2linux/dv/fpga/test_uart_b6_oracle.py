"""Host framing adversaries, not a substitute for actual PHY qualification."""
import copy
import json
from pathlib import Path
import unittest
from .uart_b6_oracle import bits, check_received, FRAME_NS


def example(bit_clocks=6):
    sent, received = [], []
    frame_ns = 10 * bit_clocks * 40
    for index in range(512):
        start = index * frame_ns + (1 if index < 256 else 521)
        sent.append(dict(value=index % 256, phase_ns=0 if index < 256 else 20,
                         start_ns=start, end_ns=start + frame_ns))
        received.append(dict(value=index % 256, time_ns=start + frame_ns - 1))
    return sent, received


class Framing(unittest.TestCase):
    def test_b5_schedule_and_reject_wrong_divisor(self):
        for phase, first_edge in ((0, 20), (20, 60)):
            start = 1 + phase
            for bit, consuming_edge in enumerate((4, *range(9, 45, 5), 49)):
                physical_sample = first_edge + (consuming_edge - 2) * 40
                left = start + bit * 200
                self.assertGreaterEqual(physical_sample - left, 80)
                self.assertGreaterEqual(left + 200 - physical_sample, 80)
            self.assertLess(first_edge + 49 * 40, start + 2000)
        check_received(*example(5), bit_clocks=5)
        with self.assertRaises(AssertionError): check_received(*example(6), bit_clocks=5)
        with self.assertRaises(AssertionError): check_received(*example(5), bit_clocks=6)
        with self.assertRaises(AssertionError): check_received(*example(5), bit_clocks=4)
        sent, received = example(5)
        for bad in (received[:-1], received + received[-1:], list(reversed(received))):
            with self.assertRaises(AssertionError): check_received(sent, bad, 5)
        for key, value in (('value', 99), ('time_ns', 1), ('time_ns', 2082)):
            bad = copy.deepcopy(received);bad[0][key] = value
            with self.assertRaises(AssertionError): check_received(sent, bad, 5)
    def test_b6_sample_schedule_has_start_data_stop_margin(self):
        # Static feasibility audit of the actual two-flop/synchronous FSM
        # schedule, not the behavior scoreboard's independent byte oracle.
        for phase, first_edge in ((0, 20), (20, 60)):
            start = 1 + phase
            # meta N, sync N+1, detect N+2; START qualifies N+5,
            # DATA0..7 N+11..53; STOP/output N+59. Each uses old sync,
            # the physical sample two rising edges earlier.
            for bit, consuming_edge in enumerate((5, *range(11, 54, 6), 59)):
                physical_sample = first_edge + (consuming_edge - 2) * 40
                left = start + bit * 240
                right = left + 240
                self.assertGreaterEqual(physical_sample - left, 120)
                self.assertGreaterEqual(right - physical_sample, 80)
            self.assertLess(first_edge + 59 * 40, start + FRAME_NS)

    def test_all_bytes_and_bit_order(self):
        for value in range(256):
            wire = bits(value)
            self.assertEqual((len(wire), wire[0], wire[-1]), (10, 0, 1))
            self.assertEqual(sum(v << i for i, v in enumerate(wire[1:9])), value)
        check_received(*example())

    def test_missing_duplicate_corrupt_reordered_and_early_late(self):
        sent, good = example()
        for bad in (good[:-1], good + good[-1:], list(reversed(good))):
            with self.assertRaises(AssertionError): check_received(sent, bad)
        for key, value in (('value', 99), ('time_ns', 1), ('time_ns', FRAME_NS + 82)):
            bad = copy.deepcopy(good)
            bad[0][key] = value
            with self.assertRaises(AssertionError): check_received(sent, bad)

    def test_wire_gaps_wrong_phase_and_bad_stop_duration(self):
        good, received = example()
        for index, key, value in ((1, 'start_ns', FRAME_NS + 2),
                                  (256, 'phase_ns', 0), (0, 'end_ns', FRAME_NS)):
            bad = copy.deepcopy(good)
            bad[index][key] = value
            with self.assertRaises(AssertionError): check_received(bad, received)

    def test_registry_public_source_and_bound(self):
        root = Path(__file__).resolve().parents[4]
        target = json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']['n2l_uart_b6_framing']
        self.assertEqual(target['sources'], ['src/nand2linux/rtl/other/n2l_uart_phy.sv'])
        self.assertEqual((target['clock_hz'], target['max_cycles'], target['timeout_seconds'], target['default_seed']),
                         (25000000, 40000, 60, 85))
        self.assertEqual(target['top'], 'n2l_uart_phy')
        other = json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']['n2l_uart_b5_framing']
        self.assertEqual({k:v for k,v in other.items() if k not in ('description','testcase')},
                         {k:v for k,v in target.items() if k not in ('description','testcase')})
        self.assertEqual(other['testcase'], 'uart_b5_framing')

    def check_composed_stress_source(self, source):
        # Composition policy supplements public test_uart_2m's independent
        # 12.5 MHz qualification. The separate 25 MHz B5/B6 oracle stays 5/6.
        self.assertIn("Clock(dut.clk,80,unit='ns')", source)
        required = (
            "await send(b'B\\x04\\x00');await expect(b'\\x06')",
            'console_bit_clks.value)==4;period[0]=4',
            "(4 if scenario=='w_receive' else 25)",
        )
        for contract in required:
            self.assertIn(contract, source, 'unqualified composed W stress divisor')
        self.assertIn("assert not ENTRY <= event['pc'] < ENTRY+32,'queued G executed'", source)
        self.assertIn("assert witness.oe_cycle is None,'OE during spaced W header'", source)

    def test_composed_stress_uses_qualified_divisor_only(self):
        source = Path(__file__).with_name('test_loader_observed_oe.py').read_text()
        self.check_composed_stress_source(source)

    def test_coherent_unsupported_composed_stress_is_rejected(self):
        source = Path(__file__).with_name('test_loader_observed_oe.py').read_text()
        # Change selection, public divisor/host period and final observation
        # together: reject unsupported timing, not an inconsistent stimulus.
        replacements = (
            ("await send(b'B\\x04\\x00');await expect(b'\\x06')",
             "await send(b'B\\x03\\x00');await expect(b'\\x06')"),
            ('console_bit_clks.value)==4;period[0]=4',
             'console_bit_clks.value)==3;period[0]=3'),
            ("(4 if scenario=='w_receive' else 25)",
             "(3 if scenario=='w_receive' else 25)"),
        )
        for qualified, unsupported in replacements:
            self.assertEqual(source.count(qualified), 1)
            source = source.replace(qualified, unsupported)
        for _, unsupported in replacements:
            self.assertIn(unsupported, source)
        with self.assertRaisesRegex(AssertionError, 'unqualified composed W stress divisor'):
            self.check_composed_stress_source(source)


if __name__ == '__main__': unittest.main()
