"""Source-bound committed-fill assertion history; no simulator substitute."""
from pathlib import Path
import hashlib
import unittest

ROOT = Path(__file__).resolve().parents[4]

def history_contract(text, signal):
    assert f'$past(!rst && {signal})' in text
    assert f'$past({signal})' not in text

class ResetHistory(unittest.TestCase):

    def test_exact_current_sources_with_reset_predicates_normalized(self):
        for file,signals,digest in (
            ('n2l_tlb.sv',('fill_lands',), '669f24cd73b88af8227121b9f81911eaed23ec7e1df0414bb6ea6371ab856d75'),
            ('n2l_mmu.sv',('dtlb_fill_Q102H','itlb_fill_Q100H'), 'dd7049236e2df5b8b78e8374437f3fccb72694f5f1625f6d425a45d3e4337dd0')):
            text=(ROOT/'src/nand2linux/rtl/ls'/file).read_text()
            self.assertEqual(sum(text.count(f'$past(!rst && {s})') for s in signals),2)
            for signal in signals:text=text.replace(f'$past(!rst && {signal})',f'$past({signal})')
            self.assertEqual(hashlib.sha256(text.encode()).hexdigest(),digest)


    def test_source_assertions_use_committed_not_reset_edge_fill(self):
        tlb = (ROOT/'src/nand2linux/rtl/ls/n2l_tlb.sv').read_text()
        for name in ('tlb_fill_hits_next', 'tlb_fill_lands_in_victim'):
            body = tlb.split('`N2A_ASSERT_ERROR('+name+',',1)[1].split('`N2A_ASSERT_ERROR',1)[0]
            history_contract(body,'fill_lands')
            with self.assertRaises(AssertionError):
                history_contract(body.replace('!rst && ',''),'fill_lands')
        mmu = (ROOT/'src/nand2linux/rtl/ls/n2l_mmu.sv').read_text()
        for name,signal in (('mmu_dtlb_fill_answers_walk_address','dtlb_fill_Q102H'),
                            ('mmu_itlb_fill_answers_walk_address','itlb_fill_Q100H')):
            body = mmu.split('`N2A_ASSERT_ERROR('+name+',',1)[1].split('`N2A_ASSERT_ERROR',1)[0]
            history_contract(body,signal)
            with self.assertRaises(AssertionError):history_contract(body.replace('!rst && ',''),signal)


if __name__=='__main__':unittest.main()
