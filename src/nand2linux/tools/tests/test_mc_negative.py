"""Negative qualification cannot turn arbitrary failures into MC acceptance."""
import unittest
from src.nand2linux.tools.n2l_mc_negative import ASSERTIONS, qualifies


class NegativeWitness(unittest.TestCase):
    def test_exact_and_unrelated_outcomes(self):
        for name,(file,instance) in ASSERTIONS.items():
            hierarchy=f'n2l_mc_cross_fixture.{instance}.{name}'
            text=f'[115000] %Error: {file}:42: Assertion failed in {hierarchy}: N2A_ASSERT {hierarchy}.{name} failed\n%Error: /repo/{file}:42: Verilog $stop\n'
            with self.subTest(name=name):
                self.assertTrue(qualifies(text,name,0,1))
                for code in (0,75,124,130,137,143):self.assertFalse(qualifies(text,name,0,code))
                self.assertFalse(qualifies(text,name,1,1))
                self.assertFalse(qualifies(text+'%Warning-WIDTH: unrelated\n',name,0,1))
                self.assertFalse(qualifies(text.replace('Verilog $stop','Verilog $fatal'),name,0,1))
                self.assertFalse(qualifies(text.replace(':42: Verilog',':43: Verilog'),name,0,1))
                self.assertFalse(qualifies(text.replace(hierarchy,hierarchy+'_other'),name,0,1))
                self.assertFalse(qualifies(text+text,name,0,1))
                self.assertFalse(qualifies('timeout',name,0,1))
