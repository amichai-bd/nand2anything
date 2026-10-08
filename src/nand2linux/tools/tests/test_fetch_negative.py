"""Reject unrelated failures as invalid-cancel negative evidence."""
import unittest
from src.nand2linux.tools.n2l_fetch_negative import HIERARCHY,NAME,qualifies


def sample():
    return (f'[460000] %Error: n2l_icache_tq.sv:269: Assertion failed in {HIERARCHY}: '
            f'N2A_ASSERT {HIERARCHY}.{NAME} failed\n'
            '%Error: /root/src/nand2linux/rtl/ls/n2l_icache_tq.sv:269: Verilog $stop\n')


class InvalidCancelQualification(unittest.TestCase):
    def test_exact_witness_and_meaningful_negatives(self):
        text=sample()
        self.assertTrue(qualifies(text,0,1))
        for mutant in (text.replace(NAME,'another'),text.replace('269','270',1),
                       text.replace('n2l_icache_tq.sv','other.sv'),text.replace('%Error','%Fatal'),
                       text+'%Warning-WIDTH: another\n',text+'%Error: another\n'):
            self.assertFalse(qualifies(mutant,0,1))
        for comp,test in ((1,1),(0,0),(0,2),(0,75),(0,124),(0,130),(0,-9),(0,-15),(0,255)):
            self.assertFalse(qualifies(text,comp,test))
