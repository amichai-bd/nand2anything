"""Independent negative cases for crossing/SDC admission."""
import copy
from collections import defaultdict
from pathlib import Path
import unittest

from src.nand2linux.tools.n2l_memory_crossing import Netlist, check_sdc

ROOT = Path(__file__).resolve().parents[4]


def ref(key):
    return {'type': 'VARREF', 'varp': key, 'access': 'RD'}


def fixture():
    net = object.__new__(Netlist)
    base = 'top.u_n2l_soc.'
    names = {
        'reset': 'top.soc_rst',
        'phase': base+'g_controller_crossing.u_crossing.phase_toggle_q',
        'request': base+'g_controller_crossing.u_crossing.request_q',
        'commit': base+'u_n2l_warm_reset.reset_commit_q',
        'pending': base+'warm_commit_pending',
        'quiesce': base+'warm_mem_quiesce',
        'hold': base+'g_controller_crossing.u_crossing.xdom_hold_view',
        'last': base+'g_controller_crossing.unused_mem_last',
        'mc': base+'u_n2l_mem_ctrl.state',
        'state': base+'u_n2l_sdram_ctrl.state_Q1H',
        'next_state': base+'u_n2l_sdram_ctrl.next_state',
        'pins': base+'u_n2l_sdram_ctrl.pins_q',
        'controller_take': base+'u_n2l_sdram_ctrl.take',
        'seen_d': base+'g_controller_crossing.u_crossing.seen_d',
        'write_d': base+'g_controller_crossing.u_crossing.write_d',
        'active_d': base+'g_controller_crossing.u_crossing.active_d',
        'valid': base+'ctrl_valid',
        'take': base+'g_controller_crossing.u_crossing.fast_take',
        'ctrl_commit': base+'ctrl_commit',
        'view': base+'g_controller_crossing.u_crossing.view_d',
    }
    net.names = names
    net.regs = {key: 'cpu' for key in ('reset','phase','request','commit','pending','quiesce','mc')}
    net.regs.update({key: 'mem' for key in ('hold','last','state')})
    net.graph = defaultdict(set, state={'reset','phase','request','commit','pending','quiesce'}, mc={'hold'})
    expr = [{'type':'AND','lhsp':[ref('last')],'rhsp':[ref('request')]}]
    net.guard_maps = {}
    net.expressions = {k:copy.deepcopy(expr) for k in ('valid','take','ctrl_commit','controller_take','seen_d','write_d','active_d')}
    net.procedures = {'hold': {'type':'ALWAYS','stmtsp':[
        {'type':'IF','condp':[ref('last')],'thensp':[
            {'type':'ASSIGNDLY','lhsp':[ref('hold')],'rhsp':[ref('view')]}],'elsesp':[]}]}}
    net.nodes = [{'type':'ALWAYS','sentreep':[],'stmtsp':[{'type':'IF','condp':[ref('last')],
                 'thensp':[{'type':'ASSIGN','lhsp':[ref('next_state')],'rhsp':[ref('request')]}], 'elsesp':[]}]}]
    return net


class CrossingAdmission(unittest.TestCase):
    def test_registered_paths_and_enable(self):
        self.assertEqual(len(fixture().check()), 7)

    def test_unregistered_or_new_control(self):
        net = fixture()
        net.names['extra']='top.u_n2l_soc.extra'
        net.regs['extra']='cpu'
        net.graph['state'].add('extra')
        with self.assertRaises(AssertionError): net.check()

    def test_dependency_cycle_cannot_hide_raw_request(self):
        net = fixture()
        net.names.update({'a':'wire_a','b':'wire_b','c':'wire_c'})
        net.graph['a']={'b','request'};net.graph['b']={'a'};net.graph['c']={'b'}
        self.assertFalse(net.request_guarded([ref('c')],'request','last'))

    def test_state_payload_bypass_rejected(self):
        net = fixture();net.nodes[0]['stmtsp'][0]['condp']=[ref('pending')]
        with self.assertRaises(AssertionError):net.check()

    def test_direct_fast_state_return(self):
        net = fixture();net.graph['mc'].add('state')
        with self.assertRaises(AssertionError): net.check()

    def test_unqualified_take(self):
        for signal in ('valid','take','ctrl_commit'):
            net = fixture();net.expressions[signal][0]['type']='OR'
            with self.subTest(signal=signal), self.assertRaises(AssertionError): net.check()

    def test_unqualified_hold_write(self):
        net = fixture();net.procedures['hold']['stmtsp'][0]['condp']=[ref('request')]
        with self.assertRaises(AssertionError): net.check()

    def test_mc_clock_move_rejected(self):
        net = fixture();net.regs['mc']='mem'
        with self.assertRaises(AssertionError): net.check()

    def test_sdc_and_missing_membership(self):
        text=(ROOT/'src/nand2linux/fpga/n2l_de2_115.sdc').read_text()
        names=['top.u_crossing.request_q','top.u_crossing.xdom_hold_view',
               'top.u_n2l_sdram_ctrl.g_fast_io.dq_input_q']
        check_sdc(text,names)
        for name in names:
            with self.subTest(missing=name), self.assertRaises(AssertionError):
                check_sdc(text,[n for n in names if n!=name])

    def test_sdc_relaxation_rejected(self):
        text=(ROOT/'src/nand2linux/fpga/n2l_de2_115.sdc').read_text()
        mutants=[text.replace('*u_crossing*request_q*','*u_crossing*'),
                 text.replace('-setup -end 4','-setup -end 5'),
                 text.replace('-hold -end 3','-hold -end 4'),
                 text+'\nset_multicycle_path -hold -end 1 -from [get_clocks sdram_clk] -to $captures\n',
                 text+'\nset_multicycle_path -setup -end 4 -from [get_clocks $clk_cpu] -to [get_clocks $clk_mem]\n',
                 text.replace('clk[1] u_n2l_de2_115_pll','clk[9] u_n2l_de2_115_pll')]
        for mutant in mutants:
            with self.subTest(mutant=mutant[-90:]), self.assertRaises(AssertionError): check_sdc(mutant)


if __name__=='__main__':
    unittest.main()
