"""Source guards for the dead-local removals of the halt-closure lint disposition
(issue #102): the symbols are gone or scoped, and the live logic around them is
intact. Text checks only; no compiler or simulator."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
R = ROOT / 'src/nand2linux/rtl'


def text(rel):
    return (R / rel).read_text()


class DeadLocalTests(unittest.TestCase):
    def test_mmu_vpn_w_removed_vpn0_kept(self):
        t = text('ls/n2l_mmu.sv')
        self.assertNotRegex(t, r'\bVPN_W\b')
        self.assertIn('localparam int VPN0_W', t)


    def test_regfile_enable_declared_in_writable_branch_only(self):
        t = text('core/n2l_regfile.sv')
        self.assertEqual(t.count('logic rf_entry_write_en_Q104H;'), 1)
        gen = t[t.index('gen_writable_reg'):t.index('endgenerate')]
        self.assertIn('logic rf_entry_write_en_Q104H;', gen)
        self.assertIn('(wb2rf_req_Q104H.rd_Q104H === REG_ADDR)', gen)      # case equality kept
        self.assertIn("assign next_rf_Q104H[reg_idx] = '0;", t)             # x0 kept

    def test_clint_write_flags_removed_and_writes_kept(self):
        t = text('other/n2l_clint.sv')
        self.assertNotRegex(t, r'\bmsip_write\b')
        self.assertNotRegex(t, r'\bmtimecmp_write\b')
        self.assertIn('mtime_write', t)
        self.assertEqual(t.count('next_mtimecmp[31:0] = n2l_pkg::mmio_merge_word'), 1)
        self.assertEqual(t.count('next_mtimecmp[63:32] = n2l_pkg::mmio_merge_word'), 1)
        self.assertIn('n2l_pkg::CLINT_MSIP_WR_MASK', t)


if __name__ == '__main__':
    unittest.main()
