"""Deterministic structural timing binding tests; no EDA or network dependency."""
from copy import deepcopy
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from tools.asic.soc_baseline import bindings as b

LIBERTY = '''library (fixture) {
  cell (FF) {
    ff (IQ, IQN) { clocked_on : "CLK"; next_state : "D"; clear : "RN'"; }
    pin (CLK) { direction : input; }
    pin (D) { direction : input; }
    pin (RN) { direction : input; }
    pin (Q) { direction : output; function : "IQ"; }
    pin (QN) { direction : output; function : "IQN"; }
  }
  cell (BUF) { pin (A) { direction : input; } pin (Y) { direction : output; function : "A"; } }
  cell (INV) { pin (A) { direction : input; } pin (Y) { direction : output; function : "A'"; } }
  cell (TIE) { pin (Y) { direction : output; function : "1"; } }
  cell (AND) {
    pin (A) { direction : input; } pin (B) { direction : input; }
    pin (Y) { direction : output; function : "A*B"; }
  }
}'''


def fixture():
    data = {'modules': {'top': {
        'ports': {'clk': {'direction': 'input', 'bits': [2]},
                  'rx': {'direction': 'input', 'bits': [3]},
                  'rst_n': {'direction': 'input', 'bits': [4]}},
        'netnames': {'meta': {'bits': [10]}, 'sync': {'bits': [11]},
                     'record': {'bits': [10, '1', 10, 11]}},
        'cells': {
            'first': {'type': 'FF', 'connections': {'CLK': [2], 'RN': [4], 'D': [3], 'Q': [10], 'QN': []}},
            'second': {'type': 'FF', 'connections': {'CLK': [2], 'RN': [4], 'D': [10], 'Q': [11], 'QN': []}},
        },
    }}}
    contract = {'schema': 'n2a-soc-timing-binding/1', 'top': 'top',
                'bindings': [
                    {'key': 'first_d', 'kind': 'd', 'clock': 'clk', 'pin_count': 1,
                     'signals': [{'net': 'meta', 'width': 1}]},
                    {'key': 'second_d', 'kind': 'd', 'clock': 'clk', 'pin_count': 1,
                     'signals': [{'net': 'sync', 'width': 1}]},
                ],
                'chains': [{'first': 'first_d', 'second': 'second_d'}],
                'fanout_checks': [{'port': 'rx', 'allow_bindings': ['first_d']}]}
    return data, contract


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.data, self.contract = fixture()
        self.models = b.liberty_models(LIBERTY)
        self.top = self.data['modules']['top']

    def run_binding(self):
        return b.bind(self.data, self.contract, self.models)

    def test_exact_pins_and_topology(self):
        result = self.run_binding()
        self.assertEqual(['first/D'], result['bindings']['first_d']['pins'])
        self.assertEqual(2, len(result['checks']))
        self.assertIn('structural', result['qualification'])

    def test_missing_logical_name(self):
        del self.top['netnames']['meta']
        with self.assertRaisesRegex(b.BindingError, 'Missing retained logical net'):
            self.run_binding()

    def test_width_drift(self):
        self.top['netnames']['meta']['bits'].append(11)
        with self.assertRaisesRegex(b.BindingError, 'width drift'):
            self.run_binding()

    def test_required_stage_constant_rejected(self):
        self.top['netnames']['meta']['bits'] = ['0']
        with self.assertRaisesRegex(b.BindingError, 'witness optimized'):
            self.run_binding()

    def test_constants_and_aliases_account_for_every_bit(self):
        self.contract['bindings'].append({'key': 'record_q', 'kind': 'q', 'clock': 'clk',
            'allow_constants': True, 'signals': [{'net': 'record', 'width': 4}]})
        records = self.run_binding()['bindings']['record_q']['records']
        self.assertEqual(4, len(records))
        self.assertEqual('constant', records[1]['kind'])
        self.assertEqual('meta[0]', records[2]['register_alias_of'])
        self.assertEqual(['first/Q', 'second/Q'], self.run_binding()['bindings']['record_q']['pins'])

    def test_x_is_never_a_constant_proof(self):
        self.top['netnames']['meta']['bits'] = ['x']
        with self.assertRaisesRegex(b.BindingError, 'Unknown/high-impedance'):
            self.run_binding()

    def test_multiple_driver_rejected(self):
        self.top['cells']['other'] = deepcopy(self.top['cells']['first'])
        with self.assertRaisesRegex(b.BindingError, 'expected one driver'):
            self.run_binding()

    def test_wrong_clock_rejected(self):
        self.top['cells']['second']['connections']['CLK'] = [3]
        with self.assertRaisesRegex(b.BindingError, 'expected input clk'):
            self.run_binding()

    def test_inverted_clock_rejected(self):
        self.top['cells']['clock_inv'] = {'type': 'INV', 'connections': {'A': [2], 'Y': [12]}}
        self.top['cells']['second']['connections']['CLK'] = [12]
        with self.assertRaisesRegex(b.BindingError, 'wrong clock edge'):
            self.run_binding()

    def test_buffered_clock_and_stage_connection(self):
        self.top['cells']['clock_buf'] = {'type': 'BUF', 'connections': {'A': [2], 'Y': [12]}}
        self.top['cells']['second']['connections']['CLK'] = [12]
        self.top['cells']['data_buf'] = {'type': 'BUF', 'connections': {'A': [10], 'Y': [13]}}
        self.top['cells']['second']['connections']['D'] = [13]
        self.assertEqual('bound', self.run_binding()['status'])

    def test_qn_and_external_inverter_preserve_polarity(self):
        self.top['cells']['first']['connections']['Q'] = []
        self.top['cells']['first']['connections']['QN'] = [12]
        self.top['cells']['data_inv'] = {'type': 'INV', 'connections': {'A': [12], 'Y': [10]}}
        record = self.run_binding()['bindings']['first_d']['records'][0]
        self.assertEqual('first/QN', record['q_pin'])
        self.assertEqual(0, record['polarity'])

    def test_non_identity_logic_on_selected_register_is_blocked(self):
        self.top['netnames']['meta']['bits'] = [12]
        self.top['cells']['and_gate'] = {'type': 'AND', 'connections': {'A': [10], 'B': [3], 'Y': [12]}}
        with self.assertRaisesRegex(b.BindingError, 'Non-identity combinational'):
            self.run_binding()

    def test_collapsed_stages_rejected(self):
        self.top['netnames']['sync']['bits'] = [10]
        with self.assertRaisesRegex(b.BindingError, 'Collapsed synchronizer'):
            self.run_binding()

    def test_bypass_to_second_stage_rejected(self):
        self.top['cells']['second']['connections']['D'] = [3]
        with self.assertRaisesRegex(b.BindingError, 'Broken synchronizer'):
            self.run_binding()

    def test_first_stage_extra_fanout_rejected(self):
        self.top['ports']['debug'] = {'direction': 'output', 'bits': [10]}
        with self.assertRaisesRegex(b.BindingError, 'Unexpected first-stage fanout'):
            self.run_binding()

    def test_async_input_extra_sink_rejected(self):
        self.top['ports']['debug'] = {'direction': 'output', 'bits': [3]}
        with self.assertRaisesRegex(b.BindingError, 'async fanout mismatch'):
            self.run_binding()
        self.contract['fanout_checks'][0]['allow_ports'] = ['debug']
        self.assertEqual('bound', self.run_binding()['status'])

    def test_exact_bit_blasted_layout(self):
        del self.top['netnames']['record']
        for index, bit in enumerate([10, '1', 10, 11]):
            self.top['netnames'][f'record[{index}]'] = {'bits': [bit]}
        self.contract['bindings'].append({'key': 'record_q', 'kind': 'q', 'clock': 'clk',
            'allow_constants': True, 'signals': [{'net': 'record', 'width': 4, 'layout': 'vector_or_bits'}]})
        self.assertEqual(4, len(self.run_binding()['bindings']['record_q']['records']))
        del self.top['netnames']['record[1]']
        with self.assertRaisesRegex(b.BindingError, r'Missing retained logical bit record\[1\]'):
            self.run_binding()

    def test_upward_and_offset_indices(self):
        self.top['netnames']['up'] = {'bits': [10, 11], 'offset': 4, 'upto': 1}
        self.contract['bindings'].append({'key': 'up', 'kind': 'q', 'clock': 'clk',
            'signals': [{'net': 'up', 'width': 2, 'indices': [4]}]})
        self.assertEqual(['second/Q'], self.run_binding()['bindings']['up']['pins'])

    def test_missing_async_control_rejected(self):
        self.contract['bindings'][0]['kind'] = 'async'
        self.models['FF'].async_controls = ()
        with self.assertRaisesRegex(b.BindingError, 'one asynchronous control'):
            self.run_binding()

    def test_unmapped_cell_rejected(self):
        self.top['cells']['first']['type'] = '$_DFF_P_'
        with self.assertRaisesRegex(b.BindingError, 'No Liberty model'):
            self.run_binding()

    def test_tcl_names_cannot_execute_commands(self):
        value = '$auto$ff[7];[exec bad]/Q'
        escaped = b.tcl_word(value)
        self.assertIn('\\$', escaped)
        self.assertIn('\\[', escaped)
        self.assertTrue(escaped.startswith('"'))
        with self.assertRaisesRegex(b.BindingError, 'control character'):
            b.tcl_word('x\nexit')

    def test_cli_fresh_directory_receipt_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'mapped.json').write_text(json.dumps(self.data))
            (root / 'mapped.v').write_text('// supplied source identity only\n')
            (root / 'contract.json').write_text(json.dumps(self.contract))
            (root / 'cells.lib').write_text(LIBERTY)
            output = root / 'workdir/result'
            args = ['--mapped-json', str(root/'mapped.json'), '--mapped-verilog', str(root/'mapped.v'),
                    '--contract', str(root/'contract.json'), '--liberty', str(root/'cells.lib'),
                    '--output-dir', str(output)]
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(0, b.main(args))
                self.assertEqual(1, b.main(args))
            receipt = json.loads((output/'binding-receipt.json').read_text())
            self.assertEqual(4, len(receipt['inputs']))
            self.assertIn('first/D', (output/'bindings.tcl').read_text())

    def test_ihp_parenthesized_inverter(self):
        self.models = b.liberty_models(LIBERTY.replace('function : "A\'"', 'function : "!(A)"'))
        self.top['cells']['first']['connections']['Q'] = []
        self.top['cells']['first']['connections']['QN'] = [12]
        self.top['cells']['inv'] = {'type': 'INV', 'connections': {'A': [12], 'Y': [10]}}
        self.assertEqual('bound', self.run_binding()['status'])

    def test_synchronous_reset_chain_proved_for_all_inputs(self):
        self.top['netnames']['reset'] = {'bits': [4]}
        self.top['cells']['reset_inv'] = {'type': 'INV', 'connections': {'A': [4], 'Y': [12]}}
        self.top['cells']['reset_mux'] = {'type': 'AND', 'connections': {'A': [10], 'B': [12], 'Y': [13]}}
        self.top['cells']['second']['connections']['D'] = [13]
        self.contract['chains'][0]['synchronous_reset'] = {
            'signal': {'net': 'reset', 'width': 1}, 'active': 1, 'values': [0]}
        self.assertEqual('bound', self.run_binding()['status'])
        self.contract['chains'][0]['synchronous_reset']['values'] = [1]
        with self.assertRaisesRegex(b.BindingError, 'Incorrect synchronous-reset'):
            self.run_binding()

    def test_sync_reset_extra_input_cannot_hide_in_mux(self):
        self.top['netnames']['reset'] = {'bits': [4]}
        self.top['cells']['mux'] = {'type': 'AND', 'connections': {'A': [10], 'B': [3], 'Y': [13]}}
        self.top['cells']['second']['connections']['D'] = [13]
        self.contract['chains'][0]['synchronous_reset'] = {
            'signal': {'net': 'reset', 'width': 1}, 'active': 1, 'values': [0]}
        with self.assertRaisesRegex(b.BindingError, 'Unexpected unbound input'):
            self.run_binding()

    def test_liberty_boolean_precedence_and_no_code_execution(self):
        for a in (0, 1):
            for c in (0, 1):
                for select in (0, 1):
                    values = {'A': a, 'C': c, 'S': select}
                    self.assertEqual(a if select == 0 else c,
                        b.logic_value('(!S*A)+(S*C)', values.__getitem__))
                    self.assertEqual(a ^ c, b.logic_value('!(A^C)\'', values.__getitem__))
        with self.assertRaisesRegex(b.BindingError, 'Unsupported Liberty Boolean'):
            b.logic_value('A;exec(bad)', lambda _: 0)

    def test_memory_bus_model_is_boundary_not_register(self):
        memory = b.liberty_models('''library (ram) {
          type (word) { base_type: array; data_type: bit; bit_width: 2; }
          cell (RAM) { memory() { type: ram; address_width: 1; word_width: 2; }
            bus (DATA) { bus_type: word; direction: input; }
            bus (Q) { bus_type: word; direction: output; }
          }
        }''')
        self.models.update(memory)
        self.top['cells']['ram'] = {'type': 'RAM', 'connections': {'DATA': ['0', '0'], 'Q': [30, 31]}}
        self.assertEqual('bound', self.run_binding()['status'])
        self.top['netnames']['meta']['bits'] = [30]
        with self.assertRaisesRegex(b.BindingError, 'Unsupported sequential output'):
            self.run_binding()

    def test_liberty_optional_semicolons_and_escaped_newline(self):
        text = 'library(x) { cell(B) { pin(A) { direction: input } pin(Y) { direction: output function: "A" } } }'
        self.assertEqual('A', b.liberty_models(text)['B'].functions['Y'])
        text = 'library(x) { cell(G) { statetable("A", "Q") { table: "L : \\\n L"; } } }'
        self.assertTrue(b.liberty_models(text)['G'].sequential)

    def test_malformed_liberty_rejected(self):
        with self.assertRaises(b.BindingError):
            b.liberty_models('library (bad) { cell (unterminated) {')


if __name__ == '__main__':
    unittest.main()
