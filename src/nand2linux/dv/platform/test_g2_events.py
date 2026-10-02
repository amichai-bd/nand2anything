"""Host-only adversarial checks; no compiler or simulator invoked."""
import unittest
import asyncio
import copy
import os
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import AsyncMock, patch

from .g2_events import BASE, Pins, apply_store, check_write, load_value, one_retirement, read_window
from src.nand2linux.dv.cache.cache_geometry import DE10_LITE, PRODUCT
from .g2_programs import ALLOCATE, ATOMIC, DIRTY, LEAF_PTE, ROOT_PTE, TRANSLATED, VIRTUAL, program_a, program_b


class EventTests(unittest.TestCase):
    def write(self, count=8, mask=0):
        pins = Pins()
        pins.sample(0, 3, 2, 3, 0, 0)
        pins.sample(1, 4, 2, 16, 0x100, mask, event_count=1)
        for i in range(1, count):
            pins.sample(1 + i, 7, 2, 0, 0x100 + i, mask, event_count=1)
        return pins

    def test_full_write_and_bank_row_address(self):
        pins = self.write()
        pins.sample(9, 2, 2, 1024, 0, 0, event_count=1)
        write = pins.writes[0]
        self.assertEqual(write['offset'], (2 << 24) + (3 << 11) + 32)
        memory = {}
        for i in range(8):
            apply_store(memory, BASE + write['offset'] + i * 2, 2, 0x100 + i)
        check_write(write, memory)
        memory[BASE + write['offset'] + 15] ^= 1
        with self.assertRaises(AssertionError):
            check_write(write, memory)

    def test_seven_beats_and_early_command_rejected(self):
        pins = self.write(7)
        with self.assertRaises(AssertionError):
            pins.sample(8, 2, 2, 1024, 0, 0)

    def test_missing_and_duplicate_event(self):
        for count in (0, 2):
            pins = Pins()
            pins.sample(0, 3, 0, 0, 0, 0)
            with self.assertRaises(AssertionError):
                pins.sample(1, 5, 0, 0, 0, 0, event_count=count)

    def test_masked_dirty_write_rejected(self):
        pins = self.write(mask=1)
        pins.sample(9, 2, 2, 1024, 0, 0)
        with self.assertRaises(AssertionError):
            check_write(pins.writes[0], {})

    def test_read_window_is_strict(self):
        for events in ([], [(10, 0x100)], [(20, 0x100)], [(15, 0x110)],
                       [(15, 0x100), (16, 0x100)]):
            with self.assertRaises(AssertionError):
                read_window(events, BASE + 0x100, 10, 20)
        self.assertEqual(read_window([(15, 0x100)], BASE + 0x104, 10, 20), [(15, 0x100)])

    def test_unique_retire_not_final_value(self):
        record = dict(pc=BASE, trap=0)
        self.assertEqual(one_retirement([(5, record)], BASE), (5, record))
        for records in ([], [(5, record), (6, record)], [(5, dict(pc=BASE, trap=1))]):
            with self.assertRaises(AssertionError):
                one_retirement(records, BASE)

    def test_all_byte_lanes_and_signed_load(self):
        memory = {i: 0 for i in range(4)}
        for lane in range(4):
            apply_store(memory, lane, 1, 0x80 + lane)
            self.assertEqual(load_value(memory, lane, 1, True), 0xffffff80 + lane)
        self.assertEqual(load_value(memory, 0, 4), 0x83828180)
        apply_store(memory, 2, 2, 0x9282)
        self.assertEqual(load_value(memory, 2, 2, True), 0xffff9282)

    def test_two_program_inputs_and_pte_encoding(self):
        a, names, effects = program_a()
        b, atom_names = program_b()
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(atom_names), 6)
        self.assertEqual([e[2] & 3 for e in effects if e[0].startswith('sb_')], list(range(4)))
        for geometry in (PRODUCT, DE10_LITE):
            self.assertEqual({geometry.set_of(address) for address in (*DIRTY, ALLOCATE)},
                             {geometry.set_of(ALLOCATE)})
            self.assertEqual(len({geometry.tag_of(address) for address in (*DIRTY, ALLOCATE)}), 5)
        self.assertEqual(ROOT_PTE, 0x80008000 + ((VIRTUAL >> 22) & 1023) * 4)
        self.assertEqual(LEAF_PTE, 0x80009000 + ((VIRTUAL >> 12) & 1023) * 4)
        self.assertEqual(((0x200028c7 >> 10) << 12) + (VIRTUAL & 4095), TRANSLATED)
        self.assertIn(f'li s0,{ATOMIC}', b)
        self.assertNotIn('sw ', b)  # no software warming of atomic/PTE lines
        self.assertIn('.org 0x6210', a)
        self.assertIn('.org 0xa210', b)

    def test_compiler_warning_is_retained_and_fatal_without_compilation(self):
        from .test_linux_extensions import compile_program
        old = Path.cwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                with patch('src.nand2linux.dv.platform.test_linux_extensions.check_tool'), \
                     patch('src.nand2linux.dv.platform.test_linux_extensions.subprocess.run',
                           return_value=subprocess.CompletedProcess(['fake'], 0, '', 'warning: fake\n')) as run:
                    with self.assertRaises(AssertionError):
                        compile_program('j pass', strict_log='compiler.log')
                    self.assertEqual(run.call_count, 1)
                    self.assertIn('warning: fake', Path('compiler.log').read_text())
            finally:
                os.chdir(old)

    def test_cold_atomic_and_pte_gates(self):
        from .test_g2_cache_events import check_b
        names = ['atomic_add', 'atomic_lr', 'atomic_sc', 'atomic_load', 'translated', 'translated_again']
        symbols = {name: BASE + 4 * i for i, name in enumerate(names)}
        records = []
        for i, value in enumerate((7, 16, 0, 27, 0x76543210, 0x76543210)):
            records.append((100 + i * 100, dict(pc=BASE + 4 * i, trap=0,
                rf_write_en=1, rf_data=value, mem_valid=1, mem_write=int(i in (0, 2)),
                mem_addr=ATOMIC if i < 4 else VIRTUAL, mem_byte_en=15,
                mem_wdata=16 if i == 0 else 27 if i == 2 else 0)))
        pins = Pins(reads=[(50, ATOMIC - BASE), (410, ROOT_PTE - BASE & ~15),
                          (420, LEAF_PTE - BASE & ~15), (430, TRANSLATED - BASE)])
        check_b(records, pins, symbols)
        for name in ('atomic_lr', 'atomic_load', 'translated', 'translated_again'):
            for field, value in (('rf_write_en', 0), ('mem_valid', 0), ('mem_write', 1),
                                 ('mem_addr', 0xdeadbeef), ('mem_byte_en', 0)):
                mutated = copy.deepcopy(records)
                next(r for _, r in mutated if r['pc'] == symbols[name])[field] = value
                with self.subTest(load=name, field=field), self.assertRaises(AssertionError):
                    check_b(mutated, pins, symbols)
        for index in range(4):
            altered = Pins(reads=pins.reads[:index] + pins.reads[index + 1:])
            with self.assertRaises(AssertionError):
                check_b(records, altered, symbols)
        with self.assertRaises(AssertionError):
            check_b(records + [records[0]], pins, symbols)
        records[0][1]['mem_wdata'] = 15
        with self.assertRaises(AssertionError):
            check_b(records, pins, symbols)

    def test_actual_execute_samples_before_commit(self):
        from . import test_g2_cache_events as runner
        class Signal:
            def __init__(self, value=0):
                self.value = value
        class DUT:
            pass
        dut = DUT()
        for name in ('clk', 'sdram_pin_clock', 'sdram_pin_command', 'sdram_pin_bank',
                     'sdram_pin_address', 'sdram_pin_data', 'sdram_pin_mask',
                     'sdram_pin_cke', 'sdram_pin_cs_n', 'sdram_event_count',
                     'retire_count', 'retire_valid', 'tx_valid', 'tx_byte'):
            setattr(dut, name, Signal())
        dut.sdram_pin_clock.value = 1
        dut.sdram_pin_command.value = 7
        dut.sdram_pin_cke.value = 1
        dut.retire_valid.value = 1
        records = [dict(pc=BASE, trap=0, mem_valid=1, mem_write=1,
                        mem_addr=BASE + 0x3000, mem_wdata=0x600d0060),
                   dict(pc=BASE + 4, trap=0, mem_valid=0, mem_write=0)]
        index = [-1]
        phase = ['initial']
        async def falling(_):
            index[0] += 1
            phase[0] = 'falling'
        async def timer(*_, **__):
            self.assertEqual(phase[0], 'falling')
            phase[0] = 'settled'
        async def readonly():
            pass
        def sample(_):
            self.assertEqual(phase[0], 'settled')
            return records[index[0]].copy()
        async def rising(_):
            self.assertEqual(phase[0], 'settled')
            dut.retire_count.value += 1
            phase[0] = 'committed'
        with patch.object(runner, 'load_words', AsyncMock()), \
             patch.object(runner, 'FallingEdge', falling), patch.object(runner, 'Timer', timer), \
             patch.object(runner, 'ReadOnly', readonly), patch.object(runner, 'RisingEdge', rising), \
             patch.object(runner, 'retire', sample):
            actual, pins, tx = asyncio.run(runner.execute(dut, [], BASE + 4))
        self.assertEqual([r for _, r in actual], records)
        self.assertEqual(dut.retire_count.value, 2)
        self.assertEqual(pins.index, 0)
        self.assertEqual(tx, [])

    def test_actual_cache_checker_rejects_wrong_effects_and_incomplete_write(self):
        from .test_g2_cache_events import check_a, memory_image
        from .g2_programs import ALLOCATE, DATA
        _, names, effects = program_a()
        symbols = {name: BASE + 4 * i for i, name in enumerate(names)}
        words = [0] * (0x6220 // 4)
        words[0x6100 // 4] = 0x12345678
        memory = memory_image(words)
        records = []
        def record(name, cycle, **fields):
            r = dict(pc=symbols[name], trap=0, mem_valid=1, mem_write=0,
                     mem_addr=DATA, rf_write_en=1, rf_data=0, mem_byte_en=15, mem_wdata=0)
            r.update(fields)
            records.append((cycle, r))
        record('cold', 10, rf_data=0x12345678)
        record('warm', 20, rf_data=0x12345678)
        record('uart_a', 30, mem_addr=0x10000000, mem_write=1, mem_byte_en=1, mem_wdata=65)
        cycle = 40
        fourth = None
        for name, kind, address, size, value in effects:
            if name == 'reload_0':
                cycle += 30
            if kind == 'store':
                record(name, cycle, mem_addr=address, mem_write=1,
                       mem_byte_en=(1 << size) - 1,
                       mem_wdata=value)
                apply_store(memory, address, size, value)
            else:
                record(name, cycle, mem_addr=address, mem_byte_en=(1 << size) - 1,
                       rf_data=load_value(memory, address, size, kind == 'load_signed'))
            if name == 'dirty_3':
                fourth = cycle
            cycle += 10
        record('evict', fourth + 20, mem_addr=ALLOCATE)
        record('uart_b', cycle, mem_addr=0x10000000, mem_write=1, mem_byte_en=1, mem_wdata=66)
        record('scratch_store', cycle + 5, mem_addr=0x10000007, mem_write=1, mem_byte_en=1, mem_wdata=165)
        record('scratch_load', cycle + 10, mem_addr=0x10000007, mem_byte_en=1, rf_data=165)
        write = dict(cycle=fourth + 1, offset=DIRTY[0] - BASE, precharge=fourth + 9,
                     beats=[(load_value(memory, DIRTY[0] + i * 2, 2), 0) for i in range(8)])
        pins = Pins(reads=[(5, DATA - BASE), (fourth + 15, ALLOCATE - BASE),
                          (fourth + 25, DIRTY[0] - BASE)], writes=[write])
        tx = [(31, 65), (cycle + 1, 66)]
        check_a(records, pins, tx, symbols, words, effects)
        # A posted victim may legally drain after the allocation retires.
        delayed = copy.deepcopy(pins)
        delayed.writes[0].update(cycle=fourth + 21, precharge=fourth + 29)
        delayed.reads[-1] = (fourth + 31, DIRTY[0] - BASE)
        check_a(records, delayed, tx, symbols, words, effects)
        reload_cycle = next(c for c, r in records if r['pc'] == symbols['reload_0'])
        for mutation in ('missing', 'early', 'late', 'unrelated', 'seven',
                         'wrong_data', 'masked', 'early_precharge',
                         'read_before_precharge', 'missing_read', 'wrong_read', 'late_read'):
            broken = copy.deepcopy(delayed)
            w = broken.writes[0]
            if mutation == 'missing':
                broken.writes.clear()
            elif mutation == 'early':
                w['cycle'] = fourth
            elif mutation == 'late':
                w['cycle'] = reload_cycle
            elif mutation == 'unrelated':
                w['offset'] = ALLOCATE - BASE
            elif mutation == 'seven':
                w['beats'].pop()
            elif mutation == 'wrong_data':
                w['beats'][-1] = (w['beats'][-1][0] ^ 1, 0)
            elif mutation == 'masked':
                w['beats'][-1] = (w['beats'][-1][0], 1)
            elif mutation == 'early_precharge':
                w['precharge'] = w['cycle'] + 7
            elif mutation == 'read_before_precharge':
                broken.reads[-1] = (w['precharge'], DIRTY[0] - BASE)
            elif mutation == 'missing_read':
                broken.reads.pop()
            elif mutation == 'wrong_read':
                broken.reads[-1] = (fourth + 31, DIRTY[1] - BASE)
            elif mutation == 'late_read':
                broken.reads[-1] = (reload_cycle, DIRTY[0] - BASE)
            with self.subTest(posted_write=mutation), self.assertRaises(AssertionError):
                check_a(records, broken, tx, symbols, words, effects)
        # Every named load must reject matching stale payloads with missing or
        # wrong architectural effects, including non-word lane selection.
        loads = ['cold', 'warm', 'scratch_load'] + [name for name, kind, *_ in effects if kind != 'store']
        for name in loads:
            for field, value in (('rf_write_en', 0), ('mem_valid', 0), ('mem_write', 1),
                                 ('mem_addr', 0xdeadbeef), ('mem_byte_en', 0)):
                mutated = copy.deepcopy(records)
                next(r for _, r in mutated if r['pc'] == symbols[name])[field] = value
                with self.subTest(load=name, field=field), self.assertRaises(AssertionError):
                    check_a(mutated, pins, tx, symbols, words, effects)
        for field, value in (('mem_valid', 0), ('mem_write', 0), ('mem_addr', 0xdeadbeef),
                             ('mem_byte_en', 8), ('mem_wdata', 165 << 24)):
            mutated = copy.deepcopy(records)
            next(r for _, r in mutated if r['pc'] == symbols['scratch_store'])[field] = value
            with self.subTest(store=field), self.assertRaises(AssertionError):
                check_a(mutated, pins, tx, symbols, words, effects)
        broken = copy.deepcopy(pins)
        broken.writes[0]['beats'].pop()
        with self.assertRaises(AssertionError):
            check_a(records, broken, tx, symbols, words, effects)
        with self.assertRaises(AssertionError):
            check_a(records, pins, tx + [tx[-1]], symbols, words, effects)
        bad_records = copy.deepcopy(records)
        next(r for _, r in bad_records if r['pc'] == symbols['sb_1'])['mem_byte_en'] = 2
        with self.assertRaises(AssertionError):
            check_a(bad_records, pins, tx, symbols, words, effects)
        for name, kind, address, size, value in effects:
            if kind != 'store':
                continue
            for field, wrong in (('mem_byte_en', 15 if size != 4 else 1),
                                  ('mem_wdata', value ^ 1), ('mem_addr', address ^ 1)):
                altered = copy.deepcopy(records)
                next(r for _, r in altered if r['pc'] == symbols[name])[field] = wrong
                with self.subTest(store=name, field=field), self.assertRaises(AssertionError):
                    check_a(altered, pins, tx, symbols, words, effects)


if __name__ == '__main__':
    unittest.main()
