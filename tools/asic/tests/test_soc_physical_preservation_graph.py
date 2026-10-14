"""Tiny bounded-transform qualification; no full-product input is loaded."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from tools.asic.soc_baseline import bindings as binding, preserve_graph as p

LIB='''library(test) {
cell(BUF1) { pin(A) {direction:input;} pin(X) {direction:output; function:"A";} }
cell(BUF4) { pin(A) {direction:input;} pin(X) {direction:output; function:"A";} }
cell(TRI) { pin(A) {direction:input;} pin(EN) {direction:input;} pin(X) {direction:output; function:"A"; three_state:"!EN";} }
cell(INV1) { pin(A) {direction:input;} pin(X) {direction:output; function:"!A";} }
cell(AND1) { pin(A) {direction:input;} pin(B) {direction:input;} pin(X) {direction:output; function:"A & B";} }
cell(AND4) { pin(A) {direction:input;} pin(B) {direction:input;} pin(X) {direction:output; function:"B * A";} }
cell(OR1) { pin(A) {direction:input;} pin(B) {direction:input;} pin(X) {direction:output; function:"A | B";} }
cell(TIE0) { pin(X) {direction:output; function:"0";} }
cell(TIE1) { pin(X) {direction:output; function:"1";} }
cell(FF) { ff(IQ,IQ_N) {clocked_on:"CLK"; next_state:"D"; clear:"!R";}
 pin(CLK) {direction:input;} pin(D) {direction:input;} pin(R) {direction:input;}
 pin(Q) {direction:output; function:"IQ";} }
cell(FF_OTHER) { ff(IQ,IQ_N) {clocked_on:"CLK"; next_state:"D"; clear:"R";}
 pin(CLK) {direction:input;} pin(D) {direction:input;} pin(R) {direction:input;}
 pin(Q) {direction:output; function:"IQ";} }
cell(SRAM) { memory(mem) {address_width:1; word_width:1;}
 pin(CLK) {direction:input;} pin(A) {direction:input;} pin(B) {direction:input;}
 pin(D) {direction:input;} pin(WE) {direction:input;} pin(Q) {direction:output;} }
}'''
MODELS=p.load_models([LIB],binding)
CONTRACT={'schema':'n2a-soc-timing-binding/1','top':'top','bindings':[
 {'key':'state_q','kind':'q','clock':'clk','pin_count':1,'signals':[{'net':'witness_q','width':1}]}]}


def cell(kind,**connections):
    return {'type':kind,'parameters':{},'connections':{p:[v] for p,v in connections.items()}}


def fixture():
    return {'modules':{'top':{'ports':{
        'a':{'direction':'input','bits':[2]},'b':{'direction':'input','bits':[3]},
        'clk':{'direction':'input','bits':[4]},'rst':{'direction':'input','bits':[5]},
        'y':{'direction':'output','bits':[8]}},'netnames':{'witness_q':{'bits':[6]}},
        'cells':{'g':cell('AND1',A=2,B=3,X=7),'old_buffer':cell('BUF1',A=7,X=10),
        'state':cell('FF',CLK=4,D=10,R=5,Q=6),'mem':cell('SRAM',CLK=4,A=2,B=3,D=6,WE='0',Q=8),
        'dead':cell('OR1',A=2,B=3,X=9)}}}}


def positive():
    data=fixture();cells=data['modules']['top']['cells']
    del cells['old_buffer']; del cells['dead']
    cells['g']=cell('AND4',A=3,B=11,X=7)
    cells['pre']=cell('BUF4',A=2,X=11)
    cells['post']=cell('BUF1',A=7,X=12)
    cells['fanout']=cell('BUF4',A=6,X=13)
    cells['zero']=cell('TIE0',X=14)
    cells['state']['connections']['D']=[12]
    cells['mem']['connections']['D']=[13];cells['mem']['connections']['WE']=[14]
    return data


class Proof(unittest.TestCase):
    def prove(self,other,reference=None,contract=None,models=None):
        return p.prove(reference or fixture(),other,contract or CONTRACT,models or MODELS,{'SRAM'},binding)
    def test_identical(self):
        self.assertEqual('PASS',self.prove(fixture())['status'])
    def test_buffer_tie_resize_swap_and_dead_cleanup(self):
        result=self.prove(positive())
        self.assertEqual('PASS',result['status']);self.assertEqual(['dead'],result['removed_dead_combinational'])
        self.assertEqual([{'instance':'g','before':'AND1','after':'AND4'}],result['resized'])
        self.assertEqual((1,1,5),(result['sequential_cells'],result['macros'],result['ports']))
    def reject(self,edit,pattern):
        data=positive();edit(data['modules']['top'])
        with self.assertRaisesRegex(p.PreservationError,pattern):self.prove(data)
    def test_lost_sink(self):
        self.reject(lambda t:t['cells']['state']['connections'].__setitem__('D',[2]),'connectivity')
    def test_lost_input_pin(self):
        self.reject(lambda t:t['cells']['state']['connections'].pop('D'),'Missing input')
    def test_polarity_changed(self):
        self.reject(lambda t:t['cells']['pre'].__setitem__('type','INV1'),'connectivity|drift|Unsupported')
    def test_reset_rewired(self):
        self.reject(lambda t:t['cells']['state']['connections'].__setitem__('R',[2]),'reset|connectivity')
    def test_reset_semantics_changed(self):
        self.reject(lambda t:t['cells']['state'].__setitem__('type','FF_OTHER'),'state')
    def test_clock_rewired(self):
        self.reject(lambda t:t['cells']['state']['connections'].__setitem__('CLK',[5]),'connectivity')
    def test_macro_input_swapped(self):
        def swap(t):t['cells']['mem']['connections'].update(A=[3],B=[2])
        self.reject(swap,'macro input connectivity')
    def test_macro_removed(self):
        self.reject(lambda t:t['cells'].pop('mem'),'Floating|inventory')
    def test_state_added(self):
        self.reject(lambda t:t['cells'].__setitem__('extra',cell('FF',CLK=4,D=2,R=5,Q=20)),'inventory')
    def test_state_removed(self):
        self.reject(lambda t:t['cells'].pop('state'),'Floating|inventory')
    def test_top_port_changed(self):
        self.reject(lambda t:t['ports']['a'].__setitem__('offset',1),'port inventory')
    def test_witness_changed(self):
        self.reject(lambda t:t['netnames']['witness_q'].__setitem__('bits',[7]),'protected|connectivity')
    def test_missing_witness(self):
        self.reject(lambda t:t['netnames'].pop('witness_q'),'Missing retained')
    def test_unknown_master(self):
        self.reject(lambda t:t['cells']['g'].__setitem__('type','UNKNOWN'),'No Liberty')
    def test_wrong_gate_function(self):
        self.reject(lambda t:t['cells']['g'].__setitem__('type','OR1'),'Non-equivalent')
    def test_unsupported_cloning(self):
        self.reject(lambda t:t['cells'].__setitem__('clone',cell('AND1',A=2,B=3,X=40)),'Unsupported new')
    def test_dead_buffer_loop(self):
        def edit(t):t['cells'].update(loop0=cell('BUF1',A=31,X=30),loop1=cell('BUF1',A=30,X=31))
        self.reject(edit,'loop')
    def test_dead_nonbuffer_loop(self):
        def edit(t):t['cells'].update(loop0=cell('AND1',A=31,B=2,X=30),loop1=cell('OR1',A=30,B=3,X=31))
        self.reject(edit,'loop')
    def test_multiple_drivers(self):
        self.reject(lambda t:t['cells'].__setitem__('extra',cell('BUF1',A=2,X=7)),'multiple-driver')
    def test_undefined_signal(self):
        self.reject(lambda t:t['cells']['g']['connections'].__setitem__('A',['x']),'Unknown/high-Z')
    def test_parameter_change(self):
        self.reject(lambda t:t['cells']['state'].__setitem__('parameters',{'RESET_VALUE':'1'}),'Parameterized')
    def test_initial_value_drift(self):
        gold=fixture();gold['modules']['top']['netnames']['witness_q']['attributes']={'init':'0'}
        gate=copy.deepcopy(gold);gate['modules']['top']['netnames']['witness_q']['attributes']={'init':'1'}
        with self.assertRaisesRegex(p.PreservationError,'connectivity'):self.prove(gate,gold)
    def test_tristate_function_rejected(self):
        self.reject(lambda t:t['cells'].__setitem__('tri',cell('TRI',A=2,EN=3,X=40)),'tri-state')
    def test_wrong_tie_value(self):
        self.reject(lambda t:t['cells']['zero'].__setitem__('type','TIE1'),'connectivity')
    def test_stale_view_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'view.lib';path.write_text(LIB)
            record={'path':str(path),'sha256':p.hashlib.sha256(path.read_bytes()).hexdigest()}
            path.write_text(LIB.replace('A & B','A | B'))
            with self.assertRaisesRegex(p.PreservationError,'hash mismatch'):p.checked(record)
    def test_stale_netlist_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'netlist.json';path.write_text(json.dumps(fixture()))
            record={'path':str(path),'sha256':p.hashlib.sha256(path.read_bytes()).hexdigest()}
            path.write_text(json.dumps(positive()))
            with self.assertRaisesRegex(p.PreservationError,'hash mismatch'):p.checked(record)

if __name__=='__main__':unittest.main()
