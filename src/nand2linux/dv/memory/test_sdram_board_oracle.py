"""Host adverse checks of board device and actual driver timing, not RTL proof."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src.nand2linux.dv.memory.sdram_board_device import (
    Device, POISON, NOP, READ, WRITE, ACT, PRE, REF, MRS, captured)
from src.nand2linux.dv.memory.sdram_g3_oracle import pattern


def initialized(delay=1):
    m = Device(delay)
    m.pins(5000, PRE, 0x400, 0, 0, 0)
    for n in range(8):
        m.pins(5003 + 4 * n, REF, 0, 0, 0, 0)
    m.pins(5035, MRS, 0x22, 0, 0, 0)
    return m


def written(delay=1):
    m = initialized(delay)
    m.pins(5040, ACT, 0, 0, 0, 0)
    value = pattern(17)
    for i in range(4):
        m.pins(5043 + i, WRITE if i == 0 else NOP, 0, 0,
               (value >> (32 * i)) & 0xffffffff, 0)
    m.pins(5052, PRE, 0x400, 0, 0, 0)
    return m, value


class BoardDeviceTests(unittest.TestCase):
    def test_independent_delay_and_poison(self):
        for delay in (1, 2):
            m, value = written(delay)
            m.pins(5055, ACT, 0, 0, 0, 0)
            self.assertEqual(m.pins(5058, READ, 0, 0, 0, 0), POISON)
            # The controller's PRECHARGE ALL at READ + BL overlaps the last
            # beats without truncating them
            samples = [m.pins(5058 + n, PRE if n == 4 else NOP, 0x400 if n == 4 else 0, 0, 0, 0)
                       for n in range(1, 7)]
            self.assertEqual(samples[delay - 1:delay + 3],
                             [(value >> (32 * i)) & 0xffffffff for i in range(4)])
            self.assertEqual(samples[-1], POISON)
            for capture in (1, 2):
                self.assertEqual(captured(value, delay, capture) == value, delay == capture)

    def test_masked_write_retains_other_byte(self):
        m, value = written()
        m.pins(5055, ACT, 0, 0, 0, 0)
        for i in range(4):
            m.pins(5058 + i, WRITE if i == 0 else NOP, 0, 0, 0x12345678, 14)
            self.assertEqual(m.memory[(0, 0, i)], ((value >> (32 * i)) & 0xffffff00) | 0x78)

    def test_unwritten_and_timing_adversaries(self):
        for mutation in ('powerup', 'mode', 'deadline', 'unwritten', 'early_column', 'interrupted',
                         'truncating_precharge'):
            with self.subTest(mutation=mutation), self.assertRaises(AssertionError):
                if mutation == 'powerup':
                    Device(1).pins(2500, PRE, 0x400, 0, 0, 0)
                elif mutation == 'mode':
                    Device(1).pins(5000, MRS, 0x22, 0, 0, 0)
                else:
                    m = initialized()
                    if mutation == 'deadline':
                        m.pins(m.last_ref + 98, NOP, 0, 0, 0, 0)
                    else:
                        m.pins(5040, ACT, 0, 0, 0, 0)
                        if mutation == 'unwritten':
                            m.pins(5043, READ, 0, 0, 0, 0)
                        elif mutation == 'early_column':
                            m.pins(5041, WRITE, 0, 0, 0, 0)
                        elif mutation == 'truncating_precharge':
                            m, _ = written()
                            m.pins(5055, ACT, 0, 0, 0, 0)
                            m.pins(5058, READ, 0, 0, 0, 0)
                            m.pins(5061, PRE, 0x400, 0, 0, 0)
                        else:
                            m.pins(5043, WRITE, 0, 0, 0, 0)
                            m.pins(5044, PRE, 0x400, 0, 0, 0)

    def test_actual_driver_80ns_period(self):
        from src.nand2linux.dv.memory import test_sdram_board as driver
        elapsed = 0
        edges = []

        class Signal:
            def __init__(self, name):
                self.name, self.current = name, 0

            @property
            def value(self):
                return self.current

            @value.setter
            def value(self, value):
                if self.name == 'clk':
                    edges.append((elapsed, value))
                self.current = value

        async def timer(delay, unit):
            nonlocal elapsed
            self.assertEqual(unit, 'ns')
            elapsed += delay

        names = ('clk request_valid request_write request_address request_data request_mask '
                 'dram_ras_n dram_cas_n dram_we_n device_drive').split()
        dut = SimpleNamespace(**{name: Signal(name) for name in names})
        d = driver.Driver(dut)
        d.model = Device(1)
        async def run():
            for _ in range(3):
                await d.step(reset=True)
        with patch.object(driver, 'Timer', timer):
            asyncio.run(run())
        self.assertEqual(elapsed, 240)
        self.assertEqual(edges, [(35, 1), (75, 0), (115, 1), (155, 0), (195, 1), (235, 0)])

    def test_actual_write_completion_is_idle_not_response(self):
        from src.nand2linux.dv.memory.test_sdram_board import Driver
        from src.nand2linux.dv.memory.sdram_g3_oracle import Operation
        for extra in (False, True):
            d = Driver(SimpleNamespace(idle=SimpleNamespace(value=0)))
            d.model = SimpleNamespace(read_commands=0, write_commands=0)
            calls = 0

            async def step(op=None, valid=False):
                nonlocal calls
                calls += 1
                d.cycle += 1
                if valid:
                    d.model.write_commands += 1
                    return True
                d.d.idle.value = 1
                if extra:
                    d.responses.append(0)
                return False

            d.step = step
            if extra:
                with self.assertRaises(AssertionError):
                    asyncio.run(d.operation(Operation(0, True, 0)))
            else:
                self.assertIsNone(asyncio.run(d.operation(Operation(0, True, 0))))
                self.assertEqual(calls, 2)

    def test_registry_finite_controlled_closure(self):
        root = Path(__file__).resolve().parents[4]
        targets = json.loads((root / 'src/nand2linux/cfg/targets.json').read_text())['targets']
        common = ['src/nand2linux/dv/memory/n2l_sdram_board_lint.v',
                  'src/nand2linux/rtl/core/n2l_pkg.sv',
                  'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv',
                  'src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv',
                  'src/nand2linux/dv/memory/n2l_sdram_board_fixture.sv']
        for suffix, case in (('capture', 'canonical_board_capture'),
                             ('wrong_capture', 'canonical_wrong_capture')):
            t = targets['n2l_sdram_board_' + suffix]
            self.assertEqual((t['clock_hz'], t['max_cycles'], t['timeout_seconds'],
                              t['default_seed'], t['testcase']), (12500000, 20000, 60, 102, case))
            expected = common + ([] if suffix == 'capture' else
                                 ['src/nand2linux/dv/memory/n2l_sdram_board_wrong_fixture.sv'])
            self.assertEqual(t['sources'], expected)


if __name__ == '__main__':
    unittest.main()
