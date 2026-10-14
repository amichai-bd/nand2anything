"""Packed selector and common reference profile tests; no EDA tools."""
from pathlib import Path
import unittest
from tools.asic.soc_baseline.bindings import BindingError
from tools.asic.soc_baseline.profiles import packed_fields, profile, integer_parameter

ROOT = Path(__file__).resolve().parents[3]


class Profiles(unittest.TestCase):
    def test_packed_fields_declaration_order(self):
        text = '''typedef enum logic [1:0] {A,B} mode_t;
                  typedef struct packed { logic [3:0] a,b; mode_t mode; logic c; } record_t;'''
        width, fields = packed_fields(text, 'record_t')
        self.assertEqual(11, width)
        self.assertEqual([0], fields['c'])
        self.assertEqual([1, 2], fields['mode'])
        self.assertEqual([3, 4, 5, 6], fields['b'])
        self.assertEqual([7, 8, 9, 10], fields['a'])

    def test_unknown_packed_type_is_not_guessed(self):
        with self.assertRaisesRegex(BindingError, 'Unsupported packed field type'):
            packed_fields('typedef struct packed { new_type field; } changed_t;', 'changed_t')

    def test_literal_parameters(self):
        self.assertEqual(112, integer_parameter("parameter logic [31:0] COLOR = 32'h0000_0070;", 'COLOR'))
        self.assertEqual(0, integer_parameter('parameter int ENABLE_BIT = 0;', 'ENABLE_BIT'))
        with self.assertRaisesRegex(BindingError, 'literal parameter'):
            integer_parameter('parameter int DEPTH = OTHER + 1;', 'DEPTH')

    def test_doom_source_fields_and_two_stage_counts(self):
        result = profile('n2d', ROOT)
        groups = {entry['key']: entry for entry in result['bindings']}
        self.assertEqual(27, len(groups))
        self.assertEqual([78, 141], [groups['jtag_command_q']['signals'][0]['indices'][i] for i in (0, -1)])
        self.assertEqual(206, groups['jtag_command_q']['signals'][0]['width'])
        self.assertEqual([187, 250], [groups['jtag_command_d']['signals'][0]['indices'][i] for i in (0, -1)])
        self.assertEqual(254, groups['jtag_command_d']['signals'][0]['width'])
        self.assertEqual('u_system.u_debug.uart_rx.rx_synchronizer.stages_q', groups['uart_first_d']['signals'][0]['net'])
        self.assertEqual(8, len(result['chains']))

    def test_linux_two_uarts_related_memory_and_sync_resets(self):
        result = profile('n2l', ROOT)
        groups = {entry['key']: entry for entry in result['bindings']}
        self.assertEqual(36, len(groups))
        self.assertEqual(2, groups['uart_first_d']['pin_count'])
        self.assertEqual(2, len(groups['uart_first_d']['signals']))
        self.assertEqual(173, groups['memory_request_q']['signals'][0]['width'])
        self.assertEqual(168, groups['memory_hold_view_q']['signals'][0]['width'])
        self.assertEqual('clk_mem', groups['memory_hold_view_q']['clock'])
        chains = {chain['first']: chain for chain in result['chains']}
        self.assertEqual([0,0,0,0,1,1,1,0,1], chains['pixel_settings_first_d']['synchronous_reset']['values'])
        self.assertEqual([0,0,0], chains['pixel_status_first_d']['synchronous_reset']['values'])
        self.assertNotIn('synchronous_reset', chains['pixel_reset_first_d'])


if __name__ == '__main__':
    unittest.main()
