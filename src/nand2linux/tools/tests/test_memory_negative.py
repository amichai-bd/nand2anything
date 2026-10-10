"""A different RTL error must not qualify the intentional peer fault."""
import unittest
from src.nand2linux.tools.n2l_memory_negative import qualifies,NAMES


def sample(name):
    hierarchy=f'n2l_sdram_fast_fixture.u_crossing.{name}'
    return (f'[200890000] %Error: n2l_sdram_crossing.sv:122: Assertion failed in {hierarchy}: '
            f'N2A_ASSERT {hierarchy}.{name} failed\n'
            '%Error: /root/src/nand2linux/rtl/ls/n2l_sdram_crossing.sv:122: Verilog $stop\n')


class NegativeQualification(unittest.TestCase):
    def test_named_errors_only(self):
        for name in NAMES:
            text=sample(name)
            self.assertTrue(qualifies(text,name,0,1))
            for mutant in (text.replace(name,'different'),text.replace('122','123',1),
                           text.replace('n2l_sdram_crossing.sv','other.sv'),
                           text+'%Warning-WIDTH: other\n',text+'%Error: other\n',text.replace('%Error','%Fatal')):
                with self.subTest(name=name,mutant=mutant):
                    self.assertFalse(qualifies(mutant,name,0,1))
            for compile_status,test_status in ((1,1),(0,0),(0,75),(0,124),(0,130)):
                self.assertFalse(qualifies(text,name,compile_status,test_status))


if __name__=='__main__':
    unittest.main()
