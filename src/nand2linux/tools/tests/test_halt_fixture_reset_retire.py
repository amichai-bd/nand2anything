"""Synchronous cold-reset edge contract and adverse pre-edge schedules."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[4]


def compact(text):
    return re.sub(r'\s+', '', re.sub(r'//[^\n]*', '', text))


def check_source(text):
    text = compact(text)
    assert "`N2A_ASSERT_ERROR(no_retire_in_reset,clk,1'b0,rst|=>!retire_valid)" in text
    assert ("`N2A_ASSERT_ERROR(reset_clears_retire_evidence,clk,1'b0,"
            "rst|=>((retire_count==0)&&(retire_tail==0)))") in text
    assert ('if(rst)begincycles<=0;retire_count<=0;retire_tail<=0;'
            'console_count<=0;console_byte<=0;endelsebegin') in text


def check_commit_source(ctrl, rf):
    """Q104 data and Q105 commit both clear on reset, including under hold."""
    ctrl, rf = compact(ctrl), compact(rf)
    assert 'assignpipe_advance=!pipe_hold;' in ctrl
    # Q104 takes the Q103 slot unless its late verdict replays or retries it (a bubble)
    assert 'assignnext_ctrl_valid_Q104H=ctrl_valid_Q103H&&!q103_replay&&!q103_retry;' in ctrl
    assert "`N2A_DFF_RST_EN(ctrl_valid_Q104H,next_ctrl_valid_Q104H,clk,pipe_advance,rst,1'b0)" in ctrl
    assert "`N2A_DFF_RST_EN(ctrl_valid_Q105H,ctrl_valid_Q104H,clk,pipe_advance,rst,1'b0)" in ctrl
    assert 'assignretire_valid_Q105H=ctrl_valid_Q105H&&!pipe_hold;' in ctrl
    assert "`N2A_DFF_ARRAY_RST_EN(rf,next_rf_Q105H,clk,1'b1,rst)" in rf


def check_samples(samples):
    """SVA samples precede each edge's synchronous reset/commit updates.

    Each row is (rst, retire_valid, retire_count, retire_tail). The preceding
    reset requires cleared state NOW, independently of the current reset.
    """
    previous_reset = False
    for rst, valid, count, tail in samples:
        if previous_reset:
            assert not valid, 'retirement offer survived synchronous reset'
            assert count == 0 and tail == 0, 'reset committed or retained retirement evidence'
        previous_reset = bool(rst)


class ResetRetireTests(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT/'src/nand2linux/dv/platform/n2l_halt_fixture.sv').read_text()

    def test_exact_unconditional_next_edge_and_reset_priority(self):
        check_source(self.text)
        check_commit_source((ROOT/'src/nand2linux/rtl/core/n2l_ctrl.sv').read_text(),
                            (ROOT/'src/nand2linux/rtl/core/n2l_regfile.sv').read_text())

    def test_reject_early_commit_hold_bypass_or_reset_loss(self):
        ctrl = compact((ROOT/'src/nand2linux/rtl/core/n2l_ctrl.sv').read_text())
        rf = compact((ROOT/'src/nand2linux/rtl/core/n2l_regfile.sv').read_text())
        for old, new in (
                ('ctrl_valid_Q105H,ctrl_valid_Q104H', 'ctrl_valid_Q105H,ctrl_valid_Q103H'),
                ('ctrl_valid_Q104H,next_ctrl_valid_Q104H', 'ctrl_valid_Q104H,ctrl_valid_Q103H'),
                ('=ctrl_valid_Q103H&&!q103_replay&&!q103_retry;', '=ctrl_valid_Q103H;'),
                ('=ctrl_valid_Q103H&&!q103_replay&&!q103_retry;', '=ctrl_valid_Q103H&&!q103_replay;'),
                ('assignretire_valid_Q105H=ctrl_valid_Q105H&&!pipe_hold;',
                 'assignretire_valid_Q105H=ctrl_valid_Q104H&&!pipe_hold;'),
                ('assignretire_valid_Q105H=ctrl_valid_Q105H&&!pipe_hold;',
                 'assignretire_valid_Q105H=ctrl_valid_Q105H;'),
                ("clk,pipe_advance,rst,1'b0", "clk,pipe_advance,rst&&!pipe_hold,1'b0"),
                ('assignpipe_advance=!pipe_hold;', "assignpipe_advance=1'b1;"),
                ('assignpipe_advance=!pipe_hold;', 'assignpipe_advance=pipe_hold;'),
                ("clk,pipe_advance,rst,1'b0", "clk,1'b1,rst,1'b0")):
            self.assertIn(old, ctrl)
            with self.subTest(old=old), self.assertRaises(AssertionError):
                check_commit_source(ctrl.replace(old, new), rf)
        for old, new in (('next_rf_Q105H', 'next_rf_Q104H'),
                         ("clk,1'b1,rst", "clk,1'b1,1'b0")):
            self.assertIn(old, rf)
            with self.subTest(old=old), self.assertRaises(AssertionError):
                check_commit_source(ctrl, rf.replace(old, new))

    def test_first_reset_edge_old_offer_is_not_postreset_commit(self):
        check_samples([(0, 1, 7, 0x1234), (1, 1, 8, 0x5678),
                       (1, 0, 0, 0), (0, 0, 0, 0), (0, 1, 0, 0)])

    def test_one_cycle_reset_still_checks_release_edge(self):
        check_samples([(1, 1, 42, 0xCAFE), (0, 0, 0, 0)])
        for invalid in ((0, 1, 0, 0), (0, 0, 42, 0), (0, 0, 0, 0xCAFE)):
            with self.subTest(invalid=invalid), self.assertRaises(AssertionError):
                check_samples([(1, 1, 42, 0xCAFE), invalid])

    def test_reject_lingering_offer_incremented_or_stale_evidence(self):
        for invalid in ((1, 1, 0, 0), (1, 0, 43, 0), (1, 0, 42, 0),
                        (1, 0, 0, 0xCAFE), (1, 0, 0, 0xBEEF)):
            with self.subTest(invalid=invalid), self.assertRaises(AssertionError):
                check_samples([(1, 1, 42, 0xCAFE), invalid])

    def test_reject_disabling_reset_wrong_edge_or_deleted_evidence_assertion(self):
        for old, new in (("clk, 1'b0, rst |=> !retire_valid", 'clk, rst, rst |=> !retire_valid'),
                         ('rst |=> !retire_valid', 'rst |-> !retire_valid'),
                         ('rst |=> !retire_valid', "rst |=> 1'b1"),
                         ('reset_clears_retire_evidence', 'removed'),
                         ('retire_count  <= 0;', 'retire_count <= retire_count + 1;'),
                         ('retire_tail   <= 0;', 'retire_tail <= retire_tail;')):
            with self.subTest(old=old), self.assertRaises(AssertionError):
                check_source(self.text.replace(old, new))


if __name__ == '__main__':
    unittest.main()
