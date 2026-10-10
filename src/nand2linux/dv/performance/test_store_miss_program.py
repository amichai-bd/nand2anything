"""Independent architectural decoding of fixed cache-performance workloads."""
import unittest

from src.nand2linux.dv.platform.machine_model import Machine
from .store_miss_program import BASE, DEST, SOURCE, KINDS, build


class Programs(unittest.TestCase):
    def test_all_programs_and_roi_counts(self):
        for lines in (4, 16, 32):
            for kind in KINDS:
                with self.subTest(kind=kind, lines=lines):
                    p = build(kind, lines)
                    m = Machine(p['words'], base=BASE, size=0x10000)
                    for address,value in p['initial'].items():
                        m.memory[address//4] = value
                    roi = []
                    for _ in range(2000):
                        if m.pc == p['stop']:
                            break
                        pc = m.pc
                        observation = m.step()
                        self.assertFalse(observation.trap, observation)
                        if p['roi_start'] <= pc < p['roi_end']:
                            roi.append(observation)
                    else:
                        self.fail('program exceeded architectural instruction bound')
                    self.assertEqual(len(roi), p['roi_instructions'])
                    for address,value in p['expected'].items():
                        self.assertEqual(m.memory[address//4], value, hex(address))
                    writes = [r for r in roi if r.memory_write]
                    self.assertEqual(len(writes), lines*(4 if kind in ('cold_zero','cold_copy') else 1))
                    reads = [r for r in roi if r.memory_valid and not r.memory_write]
                    self.assertEqual(len(reads), len(writes) if kind in ('forward_load','cold_copy','hot_control') else 0)
                    if kind == 'mixed_store':
                        self.assertEqual(m.reg[18], 6*lines)
                    if kind == 'cold_copy':
                        self.assertEqual([r.memory_address for r in reads], [SOURCE+4*i for i in range(lines*4)])
                    self.assertTrue(all(DEST <= r.memory_address < DEST+lines*16 for r in writes))

    def test_hot_control_has_identical_measured_instructions(self):
        cold,hot = build('forward_load'),build('hot_control')
        def roi(p):
            return p['words'][(p['roi_start']-BASE)//4:(p['roi_end']-BASE)//4]
        self.assertEqual(roi(cold),roi(hot))
        self.assertEqual(cold['roi_instructions'],hot['roi_instructions'])


if __name__ == '__main__':
    unittest.main()
