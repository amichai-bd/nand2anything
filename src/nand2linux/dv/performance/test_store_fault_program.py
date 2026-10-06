"""Independent precise-fault effects before scheduling the real SoC witness."""
import unittest

from src.nand2linux.dv.platform.machine_model import Machine
from .store_miss_program import BASE, DEST
from .store_fault_program import build, check_readback


class FaultProgram(unittest.TestCase):
    def test_post_fill_readback_rejects_corruption_in_every_word(self):
        p = build()
        good = [[a,v] for a,v in sorted(p['expected'].items())]
        self.assertEqual(len(good),20)
        check_readback(p,good)
        for i in range(len(good)):
            bad = [row[:] for row in good]
            bad[i][1] ^= 1
            with self.subTest(word=i), self.assertRaises(AssertionError):
                check_readback(p,bad)
        for bad in (good[:-1],good+[good[-1]],list(reversed(good))):
            with self.assertRaises(AssertionError):
                check_readback(p,bad)

    def test_older_stores_survive_and_younger_poison_is_absent(self):
        p = build()
        self.assertEqual(p['fault'] >> 4, p['store_pcs'][-1] >> 4)
        self.assertEqual(p['fault'] >> 4, p['store_pcs'][1] >> 4)
        m = Machine(p['words'],base=BASE,size=0x10000)
        for address,value in p['initial'].items():
            m.memory[address//4] = value
        records = []
        for _ in range(100):
            if m.pc == p['stop']:
                break
            records.append(m.step())
        else:
            self.fail('fault handler failed to terminate')
        traps = [r for r in records if r.trap]
        self.assertEqual([(r.pc,r.cause,r.trap_value) for r in traps],[(p['fault'],2,0xffffffff)])
        self.assertNotIn(p['poison'],[r.pc for r in records])
        stores = [r for r in records if r.memory_valid and r.memory_write]
        self.assertEqual([r.pc for r in stores],p['store_pcs'])
        self.assertEqual([(r.memory_address,r.memory_write_data,r.memory_write_mask) for r in stores],
                         [(DEST+16*i,v,15) for i,v in enumerate(p['values'])])
        self.assertTrue(all(r.order<traps[0].order for r in stores))
        loads = [r for r in records if r.memory_valid and not r.memory_write]
        self.assertEqual([r.rd_write_data for r in loads],list(p['values'])+[p['initial'][DEST+64]])
        self.assertEqual(m.csr[0x341],p['fault'])
        for address,value in p['expected'].items():
            self.assertEqual(m.memory[address//4],value,hex(address))


if __name__ == '__main__':
    unittest.main()
