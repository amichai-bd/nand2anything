"""Bind the conservative drain-only predicate and pre-consumption DV taps."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RESIDUE = ('iss_valid_Q2H', 'iss_valid_Q3H', 'fill_installing_Q3H', 'evict_request',
           'cache2core_rsp.valid', 'write_complete', 'forwarded_hold_valid')


def compact(text):
    return re.sub(r'\s+', '', re.sub(r'//[^\n]*', '', text))


def check_source(text):
    text = compact(text)
    # pipe_drained is the access-side predicate (busy_access is busy_Q102H
    # without the fence.i clean); drained also waits for the clean (#241)
    old = '''assign pipe_drained = !busy_access &&
        (tq_free_count == ($bits(tq_free_count))'(n2l_cache_pkg::DCACHE_NUM_TQ_ENTRY)) &&
        !iprobe_pending_Q1H && !host_pending_Q1H && !fill_outstanding_Q1H'''
    assert compact(old) + ''.join('&&!'+term for term in RESIDUE) + ';' in text
    assert 'assigndrained=pipe_drained&&!clean_busy;' in text
    assert 'assignbusy_Q102H=busy_access||clean_busy;' in text
    assert ('`N2A_ASSERT_ERROR(dcache_drained_no_admission,clk,rst,'
            'drained|->!(line_req.valid||fill_req.valid||wr_req_Q103H.wr_en||wr_line_req.valid))') in text
    assert 'assignwr_line_req.valid=evict_request;' in text, 'do not suppress admitted writes'


def check_taps(text):
    expected = '''always @(posedge clk) begin
        warm_drain_sample <= {rst, rst_func,
            u_n2l_soc.ram_wr_req_Q103H.wr_en, u_n2l_soc.fill_line_req.valid,
            u_n2l_soc.data_line_req.valid, u_n2l_soc.fetch_line_req.valid,
            u_n2l_soc.ram_wr_line_req.valid, u_n2l_soc.u_rv_dcache.evict_request,
            u_n2l_soc.u_rv_dcache.write_complete, u_n2l_soc.u_rv_dcache.cache2core_rsp.valid,
            u_n2l_soc.u_rv_dcache.iss_valid_Q3H, u_n2l_soc.u_rv_dcache.iss_valid_Q2H,
            u_n2l_soc.u_rv_dcache.fill_installing_Q3H,
            u_n2l_soc.mc_drained, u_n2l_soc.dcache_drained,
            u_n2l_soc.warm_producers_stopped, warm_busy};
        warm_drain_evictions <= u_n2l_soc.u_rv_dcache.evict_count;
        warm_drain_posts <= u_n2l_soc.u_n2l_mem_ctrl.line_write_count;
    end'''
    assert compact(expected) in compact(text)


class DcacheDrainTests(unittest.TestCase):
    def setUp(self):
        self.source = (ROOT/'src/nand2linux/rtl/ls/n2l_dcache.sv').read_text()
        self.fixture = (ROOT/'src/nand2linux/dv/platform/n2l_halt_fixture.sv').read_text()

    def test_exact_predicate_and_taps(self):
        check_source(self.source)
        check_taps(self.fixture)

    def test_reject_missing_residue_assertion_or_gated_write(self):
        for term in RESIDUE:
            with self.subTest(term=term), self.assertRaises(AssertionError):
                check_source(self.source.replace('!' + term, "1'b1"))
        for old, new in (('dcache_drained_no_admission', 'removed'),
                         ('pipe_drained && !clean_busy', 'pipe_drained'),
                         ('wr_line_req.valid     = evict_request', 'wr_line_req.valid = evict_request && !drained')):
            with self.subTest(old=old), self.assertRaises(AssertionError):
                check_source(self.source.replace(old, new))

    def test_reject_postedge_wrong_counter_or_substituted_observation(self):
        for old, new in (('always @(posedge clk)', 'always @(negedge clk)'),
                         ('u_n2l_soc.u_n2l_mem_ctrl.line_write_count', 'u_n2l_soc.u_rv_dcache.evict_count'),
                         ('u_n2l_soc.ram_wr_line_req.valid', 'u_n2l_soc.u_rv_dcache.evict_request'),
                         ('u_n2l_soc.mc_drained', "1'b1"),
                         ('u_n2l_soc.u_rv_dcache.fill_installing_Q3H', "1'b0"),
                         ('u_n2l_soc.u_rv_dcache.iss_valid_Q3H', "1'b0")):
            with self.subTest(old=old), self.assertRaises(AssertionError):
                check_taps(self.fixture.replace(old, new))


if __name__ == '__main__':
    unittest.main()
