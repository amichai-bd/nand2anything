"""Independent synthetic fit facts reject unsafe or incomplete qualification."""
import copy
import unittest

from src.nand2linux.tools.n2l_sdram_input_budget import audit


def facts():
    measured = 'a'*40
    dq = {'per_DQ_transition': []}
    timing = {'measured': measured, 'timing_failures': [],
              'unconstrained_illegal_all_corners': 0, 'timing': []}
    for corner in ('1','2','3'):
        for pin in range(32):
            for edge in ('rise','fall'):
                for check in ('setup','hold'):
                    pad = f'DRAM_DQ[{pin}]'
                    propagation, terminal, correction = ((3.5,.24,-.9) if check=='setup' else (1.5,.12,.2))
                    full = propagation+terminal
                    relation, external = (13.,7.) if check=='setup' else (3.,1.7)
                    slack = ((relation-external-full) if check=='setup' else (external+full-relation))+correction
                    dq['per_DQ_transition'].append(dict(corner=corner, pad=pad,
                        transition=edge,check=check,pad_to_D_ns=propagation,
                        terminal_register_timing_ns=terminal,timequest_data_delay_ns=full))
                    timing['timing'].append({'key':[corner,edge+'_'+pad,check], 'worst':{
                        'from':pad,'to':f'ctrl|g_fast_io.dq_input_q[{pin}]',
                        'from_clock':'sdram_clk','to_clock':'pll|clk[1]',
                        'data_delay':str(full),'external_input':str(external),
                        'relationship':str(relation),'slack':str(slack),
                        'setup_start':'1','setup_end':'2','hold_start':'0','hold_end':'0'}})
    return dq,timing,measured


class InputBudget(unittest.TestCase):
    def test_all_transitions_and_separate_clock_terminal_terms(self):
        result=audit(*facts())
        self.assertEqual(result['samples'],384)
        self.assertEqual(result['conservative_setup_hold_margin_ps'],[740,400])
        self.assertFalse(result['hold_multicycle'])

    def test_missing_or_duplicate_transition_rejected(self):
        for duplicate in (False,True):
            dq,timing,measured=facts()
            if duplicate:dq['per_DQ_transition'].append(copy.deepcopy(dq['per_DQ_transition'][0]))
            else:dq['per_DQ_transition'].pop()
            with self.assertRaises(AssertionError):audit(dq,timing,measured)

    def test_no_hold_relaxation_or_wrong_clock_admitted(self):
        for field,value in [('hold_end','1'),('from_clock','unrelated'),('slack','-0.01')]:
            dq,timing,measured=facts();timing['timing'][1]['worst'][field]=value
            with self.assertRaises(AssertionError):audit(dq,timing,measured)

    def test_pad_terminal_and_clock_drift_rejected(self):
        for change in ('pad','terminal','clock'):
            dq,timing,measured=facts()
            if change=='pad':
                r=dq['per_DQ_transition'][1];r['pad_to_D_ns']=1.0;r['timequest_data_delay_ns']=1.12
                timing['timing'][1]['worst'].update(data_delay='1.12',slack='0.02')
            elif change=='terminal':
                r=dq['per_DQ_transition'][0];r['terminal_register_timing_ns']=.30;r['timequest_data_delay_ns']=3.8
                timing['timing'][0]['worst'].update(data_delay='3.8',slack='1.3')
            else:timing['timing'][0]['worst']['slack']='0.1'
            with self.assertRaises(AssertionError):audit(dq,timing,measured)

    def test_source_unconstrained_or_timing_failure_rejected(self):
        for key,value in [('measured','b'*40),('unconstrained_illegal_all_corners',1),('timing_failures',['bad'])]:
            dq,timing,measured=facts();timing[key]=value
            with self.assertRaises(AssertionError):audit(dq,timing,measured)
