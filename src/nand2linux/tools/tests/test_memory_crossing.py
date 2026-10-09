"""Independent negative cases for crossing/SDC admission."""
import copy
from collections import defaultdict
from pathlib import Path
import unittest

from src.nand2linux.tools.n2l_memory_crossing import (
    Netlist, BitCones, check_sdc, dq_input_boundary, bit_pair_inventory)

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
                 text.replace('-setup -end 2','-setup -end 3'),
                 text.replace('-setup -end 2','-setup -start 2'),
                 text.replace('set_multicycle_path -setup -end 2 -from [get_clocks sdram_clk] -to $captures',''),
                 text+'\nset_multicycle_path -setup -end 4 -from $qualified -to [get_clocks $clk_mem]\n',
                 text+'\nset_multicycle_path -hold -end 3 -from $qualified -to [get_clocks $clk_mem]\n',
                 text+'\nset_multicycle_path -setup -start 4 -from $views -to [get_clocks $clk_cpu]\n',
                 text+'\nset_multicycle_path -hold -start 3 -from $views -to [get_clocks $clk_cpu]\n',
                 text+'\nset_multicycle_path -hold -end 1 -from [get_clocks sdram_clk] -to $captures\n',
                 text+'\nset_multicycle_path -setup -end 4 -from [get_clocks $clk_cpu] -to [get_clocks $clk_mem]\n',
                 text.replace('clk[1] u_n2l_de2_115_pll','clk[9] u_n2l_de2_115_pll')]
        for mutant in mutants:
            self.assertNotEqual(mutant, text, 'negative must change actual SDC')
            with self.subTest(mutant=mutant[-90:]), self.assertRaises(AssertionError): check_sdc(mutant)


if __name__=='__main__':
    unittest.main()


class RegisterDiscovery(unittest.TestCase):
    def test_clocked_array_index_is_not_a_register(self):
        tree=[{'type':'VAR','addr':'clock','name':'clk'},
              {'type':'VAR','addr':'array','name':'top.u_n2l_soc.entries'},
              {'type':'VAR','addr':'index','name':'top.u_n2l_soc.loop_index'},
              {'type':'VAR','addr':'value','name':'data'},
              {'type':'ALWAYS','sentreep':[{'type':'SENITEM','edgeType':'POS','sensp':[ref('clock')]}],
               'stmtsp':[{'type':'ASSIGNDLY','lhsp':[{'type':'ARRAYSEL',
                   'fromp':[dict(ref('array'),access='WR')],
                   'bitp':[dict(ref('index'),access='RD')]}],
                   'rhsp':[dict(ref('value'),access='RD')]}]}]
        net=Netlist(tree)
        self.assertEqual(net.regs,{'array':'cpu'})


class AssignmentDependencies(unittest.TestCase):
    def test_branch_decode_and_dynamic_index_are_launch_controls(self):
        write=lambda key: dict(ref(key),access='WR')
        tree=[{'type':'IF','condp':[ref('selector')],
               'thensp':[{'type':'ASSIGN','lhsp':[write('a')],'rhsp':[ref('payload_a')]}],
               'elsesp':[{'type':'CASE','exprp':[ref('decode')],'itemsp':[
                   {'type':'CASEITEM','stmtsp':[{'type':'ASSIGN',
                    'lhsp':[{'type':'ARRAYSEL','fromp':[write('b')],'bitp':[ref('index')]}],
                    'rhsp':[ref('payload_b')]}]}]}]}]
        deps=dict(Netlist.assignment_dependencies(tree))
        self.assertEqual(deps['a'],{'selector','payload_a'})
        self.assertEqual(deps['b'],{'selector','decode','index','payload_b'})
        self.assertNotIn('payload_b',deps['a'])


def bit_fixture():
    types=[{'type':'BASICDTYPE','addr':'w1','keyword':'logic'},
           {'type':'BASICDTYPE','addr':'w8','keyword':'logic','range':'7:0'},
           {'type':'BASICDTYPE','addr':'w64','keyword':'logic','range':'63:0'},
           {'type':'BASICDTYPE','addr':'w32','keyword':'logic','range':'31:0'}]
    variables=[{'type':'VAR','addr':key,'name':key,'dtypep':dtype}
               for key,dtype in [('hold','w64'),('prod','w8'),('selector','w1'),
                                 ('raw','w8'),('wire','w8'),('index','w8')]]
    net=Netlist(types+variables)
    net.regs.update(hold='mem',prod='cpu',selector='cpu',index='cpu')
    return net


class PackedBitLaunchCones(unittest.TestCase):
    @staticmethod
    def read(key,dtype='w8'):
        return dict(ref(key),dtypep=dtype)

    @staticmethod
    def select(key,lsb,width=1):
        return {'type':'SEL','dtypep':'w1','widthConst':width,
                'fromp':[PackedBitLaunchCones.read(key,'w64')],
                'lsbp':[{'type':'CONST','dtypep':'w32','name':f"32'h{lsb:x}"}]}

    @staticmethod
    def assign(rhs,lhs=None):
        return {'type':'ASSIGN','dtypep':'w8','lhsp':[lhs or
                dict(PackedBitLaunchCones.read('wire'),access='WR')],'rhsp':[rhs]}

    def test_exact_held_credit_bit_and_payload_bit(self):
        net=bit_fixture();b=BitCones(net)
        b.collect(self.assign({'type':'COND','dtypep':'w8',
            'condp':[self.select('hold',43)],'thenp':[self.read('prod')],
            'elsep':[{'type':'CONST','dtypep':'w8','name':"8'h0"}]}))
        regs,ext=b.leaves('wire',[2])
        self.assertEqual(regs,{('hold',43),('prod',2)})
        self.assertFalse(ext)

        self.assertNotIn(('hold',35),regs)  # drain shares the register, not this path

    def test_case_selector_and_external_input_cannot_disappear(self):
        b=BitCones(bit_fixture())
        b.collect({'type':'CASE','exprp':[self.read('selector','w1')],
            'itemsp':[{'type':'CASEITEM','stmtsp':[self.assign(self.read('raw'))]}]})
        regs,ext=b.leaves('wire',[3])
        self.assertEqual(regs,{('selector',0)})
        self.assertEqual(ext,{('raw',3)})

    def test_concat_select_does_not_copy_other_fields(self):
        b=BitCones(bit_fixture())
        b.collect(self.assign({'type':'CONCAT','dtypep':'w8',
            'lhsp':[self.select('hold',40,4)],'rhsp':[self.select('hold',8,4)]}))
        self.assertEqual(b.leaves('wire',[0,7]),({('hold',8),('hold',43)},set()))

    def test_dynamic_destination_joins_data_and_index_explicitly(self):
        b=BitCones(bit_fixture())
        lhs={'type':'SEL','dtypep':'w1','widthConst':1,
             'fromp':[dict(self.read('wire'),access='WR')],
             'lsbp':[self.read('index')]}
        b.collect(self.assign(self.select('hold',41),lhs))
        regs,ext=b.leaves('wire',[6])
        self.assertIn(('hold',41),regs)
        self.assertEqual({bit for var,bit in regs if var=='index'},set(range(8)))
        self.assertEqual(b.joined_dynamic_destinations,{'wire'})
        self.assertFalse(ext)

    def test_embedded_function_assignment_keeps_formal_launch(self):
        net=bit_fixture()
        net.nodes.append({'type':'VAR','addr':'formal','name':'formal','dtypep':'w8'})
        net.names['formal']='formal'
        b=BitCones(net)
        arg={'type':'ASSIGN','dtypep':'w8','lhsp':[dict(self.read('formal'),access='WR')],
             'rhsp':[self.read('prod')]}
        expr={'type':'STMTEXPR','dtypep':'w8','stmtsp':[arg],
              'exprp':[self.read('formal')]}
        b.collect(self.assign(expr))
        regs,ext=b.leaves('wire',[4])
        self.assertEqual(regs,{('prod',bit) for bit in range(8)})
        self.assertFalse(ext)

    def test_function_argument_inside_branch_selector_is_resolved(self):
        net=bit_fixture()
        net.nodes.append({'type':'VAR','addr':'formal','name':'formal','dtypep':'w8'})
        net.names['formal']='formal'
        b=BitCones(net)
        expression={'type':'EXPRSTMT','dtypep':'w8','stmtsp':[
            {'type':'ASSIGN','dtypep':'w8',
             'lhsp':[dict(self.read('formal'),access='WR')],'rhsp':[self.read('prod')]},
            self.read('formal')]}
        b.collect({'type':'IF','condp':[expression],
                   'thensp':[self.assign(self.read('raw'))],'elsesp':[]})
        regs,external=b.leaves('wire',[3])
        self.assertEqual(regs,{('prod',bit) for bit in range(8)})
        self.assertEqual(external,{('raw',3)})


class PhysicalInputInventory(unittest.TestCase):
    @staticmethod
    def fixture(expression=None):
        read=lambda key: dict(ref(key),dtypep='w32')
        nodes=[{'type':'BASICDTYPE','addr':'w32','keyword':'logic','range':'31:0'},
               {'type':'VAR','addr':'pin','name':'fixture.dram_dq','dtypep':'w32'},
               {'type':'VAR','addr':'capture',
                'name':'fixture.u_soc.u_n2l_sdram_ctrl.g_fast_io.dq_input_q','dtypep':'w32'},
               {'type':'ALWAYS','stmtsp':[{'type':'ASSIGNDLY','dtypep':'w32',
                'lhsp':[dict(read('capture'),access='WR')],
                'rhsp':[expression or read('pin')]}]}]
        net=Netlist(nodes)
        net.regs['capture']='mem'
        return net

    def test_flattened_pin_alias_is_retained_as_external_pairs(self):
        report=bit_pair_inventory(self.fixture())
        self.assertEqual(report['register_pair_count'],0)
        self.assertEqual(len(report['external_pairs']),1)
        pair=report['external_pairs'][0]
        self.assertEqual(pair['source_kind'],'physical_dq_input')
        self.assertEqual(pair['destination_bits'],{str(bit):[bit] for bit in range(32)})

    def test_pin_boundary_cannot_hide_a_combinational_model_cone(self):
        net=self.fixture({'type':'NOT','dtypep':'w32',
                          'lhsp':[dict(ref('pin'),dtypep='w32')]})
        with self.assertRaisesRegex(AssertionError,'not a direct 32-bit pin net'):
            dq_input_boundary(net,BitCones(net))
