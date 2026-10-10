"""n2l FPGA history: report parsers against real Quartus 25.1std excerpts (the #384 merge fit)."""
import json
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path

from src.nand2linux.tools import n2l_fpga_history as fh
from src.nand2linux.tools import n2l_perf_update as up

FIT_SUMMARY = """Fitter Status : Successful - Sat Oct 10 08:13:45 2026
Quartus Prime Version : 25.1std.0 Build 1129 10/21/2025 SC Lite Edition
Revision Name : n2l_de2_115
Top-level Entity Name : n2l_de2_115
Family : Cyclone IV E
Device : EP4CE115F29C7
Timing Models : Final
Total logic elements : 67,507 / 114,480 ( 59 % )
    Total combinational functions : 62,236 / 114,480 ( 54 % )
    Dedicated logic registers : 30,251 / 114,480 ( 26 % )
Total registers : 30370
Total pins : 176 / 529 ( 33 % )
Total virtual pins : 0
Total memory bits : 1,526,784 / 3,981,312 ( 38 % )
Embedded Multiplier 9-bit elements : 8 / 532 ( 2 % )
Total PLLs : 1 / 4 ( 25 % )
"""

FIT_RPT_M9K = "; M9Ks                                        ; 190 / 432 ( 44 % )             ;\n"

STA = """+-------------------------------------------------------------------------------+
; Slow 1200mV 85C Model Setup Summary                                            ;
+-------------------------------------------------------+--------+---------------+
; Clock                                                 ; Slack  ; End Point TNS ;
+-------------------------------------------------------+--------+---------------+
; u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[1] ; 0.725  ; 0.000         ;
; sdram_clk                                             ; 1.588  ; 0.000         ;
; u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[0] ; 3.544  ; 0.000         ;
+-------------------------------------------------------+--------+---------------+

+-------------------------------------------------------------------------------+
; Slow 1200mV 85C Model Hold Summary                                             ;
+-------------------------------------------------------+--------+---------------+
; Clock                                                 ; Slack  ; End Point TNS ;
+-------------------------------------------------------+--------+---------------+
; u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[0] ; 0.188  ; 0.000         ;
; sdram_clk                                             ; -0.250 ; -1.500        ;
+-------------------------------------------------------+--------+---------------+

+-------------------------------------------------------------------------------+
; Slow 1200mV 85C Model Fmax Summary                                                                                                                    ;
+-------------+-----------------+-------------------------------------------------------+---------------------------------------------------------------+
; Fmax        ; Restricted Fmax ; Clock Name                                            ; Note                                                          ;
+-------------+-----------------+-------------------------------------------------------+---------------------------------------------------------------+
; 27.43 MHz   ; 27.43 MHz       ; u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[0] ;                                                               ;
; 1148.11 MHz ; 250.0 MHz       ; clk_50                                                ; limit due to minimum period restriction (max I/O toggle rate) ;
+-------------+-----------------+-------------------------------------------------------+---------------------------------------------------------------+
This panel reports FMAX for every clock in the design, regardless of the user-specified clock periods.

+-------------------------------------------------------------------------------+
; Fast 1200mV 0C Model Setup Summary                                             ;
+-------------------------------------------------------+--------+---------------+
; Clock                                                 ; Slack  ; End Point TNS ;
+-------------------------------------------------------+--------+---------------+
; u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[1] ; 2.859  ; 0.000         ;
+-------------------------------------------------------+--------+---------------+

+------------------------------------------------+
; Unconstrained Paths Summary                    ;
+---------------------------------+-------+------+
; Property                        ; Setup ; Hold ;
+---------------------------------+-------+------+
; Illegal Clocks                  ; 0     ; 0    ;
; Unconstrained Input Port Paths  ; 3     ; 2    ;
+---------------------------------+-------+------+
"""

COMPILE_LOG = """Critical Warning (332012): Synopsys Design Constraints File file not found
Info (293000): Quartus Prime Full Compilation was successful. 0 errors, 179 warnings
"""

PATHS = ('{"clock":"sdram_clk","slack":1.588,"from":"n2l_soc:u_n2l_soc|n2l_sdram_ctrl:u_n2l_sdram_ctrl|pins_q.data[10]",'
         '"to":"DRAM_DQ[10]","from_clock":"u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[1]",'
         '"to_clock":"sdram_clk","data_delay":3.094,"levels":0}\n'
         '{"clock":"jtag_tck","slack":22.343,"from":"sld_hub:auto_hub|alt_sld_fab_with_jtag_input:\\\\instrumentation_fabric|tdo",'
         '"to":"altera_reserved_tdo","from_clock":"jtag_tck","to_clock":"jtag_tck","data_delay":12.031,"levels":1}\n')


class ParserTests(unittest.TestCase):
    def test_fit_summary(self):
        fit = fh.parse_fit_summary(FIT_SUMMARY)
        self.assertEqual(fit['status'], 'Successful')
        self.assertEqual(fit['device'], 'EP4CE115F29C7')
        self.assertEqual(fit['version'], '25.1std.0 Build 1129 10/21/2025 SC Lite Edition')
        u = fit['utilization']
        self.assertEqual(u['le'], {'used': 67507, 'total': 114480, 'pct': 59.0})
        self.assertEqual(u['registers'], {'used': 30370, 'total': 114480, 'pct': 26.5})
        self.assertEqual(u['memory_bits']['used'], 1526784)
        self.assertEqual(u['multipliers'], {'used': 8, 'total': 532, 'pct': 1.5})
        self.assertEqual(u['plls'], {'used': 1, 'total': 4, 'pct': 25.0})
        self.assertEqual(fh.parse_m9k(FIT_RPT_M9K), {'used': 190, 'total': 432, 'pct': 44.0})

    def test_sta_tables(self):
        sta = fh.parse_sta(STA)
        slow = sta['corners']['slow_1200mv_85c']
        self.assertEqual(slow['setup']['sdram_clk'], {'slack': 1.588, 'tns': 0.0})
        self.assertEqual(slow['hold']['sdram_clk'], {'slack': -0.25, 'tns': -1.5})
        self.assertEqual(slow['fmax_mhz'], {'u_n2l_de2_115_pll|u_altpll|auto_generated|pll1|clk[0]': 27.43,
                                            'clk_50': 1148.11})
        self.assertEqual(slow['restricted_fmax_mhz']['clk_50'], 250.0)
        self.assertEqual(sta['corners']['slow_1200mv_0c'], {'setup': {}, 'hold': {}, 'fmax_mhz': {},
                                                            'restricted_fmax_mhz': {}})
        self.assertEqual(sta['unconstrained']['Unconstrained Input Port Paths'], {'setup': 3, 'hold': 2})
        worst = fh.summarize(sta)
        self.assertEqual(worst['by_corner']['slow_1200mv_85c'],
                         {'setup': 0.725, 'setup_tns': 0.0, 'hold': -0.25, 'hold_tns': -1.5})
        self.assertEqual(worst['by_corner']['slow_1200mv_0c']['setup'], None)
        self.assertEqual((worst['setup_ns'], worst['hold_ns'], worst['min_ns']), (0.725, -0.25, -0.25))

    def test_compile_log_and_paths(self):
        self.assertEqual(fh.parse_compile_log(COMPILE_LOG),
                         {'success': True, 'errors': 0, 'warnings': 179, 'critical_warnings': 1})
        self.assertFalse(fh.parse_compile_log('Error: nothing ran')['success'])
        paths = fh.parse_worst_paths(PATHS)
        self.assertEqual([p['clock'] for p in paths], ['sdram_clk', 'jtag_tck'])
        self.assertEqual(paths[0]['levels'], 0)
        self.assertIn('\\instrumentation_fabric', paths[1]['from'])

    def test_section_and_tables(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / 'n2l_de2_115.fit.summary').write_text(FIT_SUMMARY)
            (out / 'n2l_de2_115.fit.rpt').write_text(FIT_RPT_M9K)
            (out / 'n2l_de2_115.sta.rpt').write_text(STA)
            sec = fh.section(out, COMPILE_LOG, PATHS, measured='d' * 40, seconds=2444.4,
                             host={'system': 'Linux', 'machine': 'x86_64', 'cpus': 4})
        self.assertEqual(sec['fit_status'], 'Successful')
        self.assertEqual(sec['utilization']['m9k']['used'], 190)
        self.assertEqual(sec['health']['compile_s'], 2444)
        self.assertEqual(sec['health']['unconstrained']['Illegal Clocks'], {'setup': 0, 'hold': 0})
        row = {'pr': 384, 'fpga': sec}
        t = up.fpga_tables([row, {'pr': 33, 'fpga': {'measured': 'e' * 40, 'na': 'stage failed'}}, {'pr': 60}])
        self.assertEqual(len(t['FPGA']), 3)
        self.assertIn('67,507 (59%)', t['FPGA'][2])
        self.assertIn('| 0.725 | n/a | 2.859 | -0.250 | 0 / 179 / 1 | 3 | 41 min |', t['FPGA'][2])
        self.assertTrue(any('`sdram_clk`' in line and '-0.250' in line for line in t['FPGACLOCKS']))
        self.assertEqual(t['FPGAPATHS'][2].split(' | ')[1], '`sdram_clk`')
        self.assertTrue(any('`u_n2l_de2_115_pll\\|u_altpll\\|auto_generated\\|pll1\\|clk[1]`' in line
                            for line in t['FPGACLOCKS']))
        self.assertFalse(any(line.count('|') - line.count('\\|') != t['FPGACLOCKS'][0].count('|')
                             for line in t['FPGACLOCKS']), 'every row keeps the header column count')
        na = up.tables([dict(row, **{w: {} for w in up.WORKLOADS}, date='d', sha='a' * 40, change='c',
                             fast_record=None),
                        dict({w: {} for w in up.WORKLOADS}, pr=33, date='d', sha='b' * 40, change='c',
                             fast_record=None, fpga={'measured': 'e' * 40, 'na': 'stage failed'})])['NA']
        self.assertIn('- [#33](https://github.com/amichai-bd/nand2anything/pull/33) fpga: stage failed', na)

    def test_compile_timeout_kills_the_process_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            fake = tmp / 'quartus_sh'
            pid_file = tmp / 'child.pid'
            # A stand-in quartus_sh whose child (like quartus_fit) outlives a plain kill.
            fake.write_text(f'#!/bin/sh\nsleep 60 &\necho $! > {pid_file}\nwait\n')
            fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
            self.assertIsNone(fh._compile(fake, tmp, tmp / 'compile.log', dict(os.environ), timeout=1))
            child = int(pid_file.read_text())
            for _ in range(50):
                try:
                    os.kill(child, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.1)
            else:
                self.fail('the compile child survived the timeout')
            ok = tmp / 'ok'
            ok.write_text('#!/bin/sh\nexit 3\n')
            ok.chmod(ok.stat().st_mode | stat.S_IEXEC)
            self.assertEqual(fh._compile(ok, tmp, tmp / 'compile.log', dict(os.environ), timeout=10), 3)

    def test_failure_reason(self):
        log = ('Error (10170): Verilog HDL syntax error at n2l_cache_pipe_wrap.sv(119) near text: "genvar";  '
               'expecting an identifier ("genvar" is a reserved keyword ). Check for and fix any syntax errors '
               'that appear immediately before or at the specified keyword. The Intel FPGA Knowledge Database '
               'contains many articles. File: /w/stage/src/nand2linux/rtl/ls/n2l_cache_pipe_wrap.sv Line: 119\n'
               'Error (293001): Quartus Prime Full Compilation was unsuccessful. 4 errors, 11 warnings\n')
        self.assertEqual(fh.failure_reason(log, 3),
                         'Quartus compile failed (exit 3, 4 errors): Error (10170) Verilog HDL syntax error at '
                         'n2l_cache_pipe_wrap.sv(119) near text: "genvar";  expecting an identifier ("genvar" is a '
                         'reserved keyword ). [src/nand2linux/rtl/ls/n2l_cache_pipe_wrap.sv:119]')
        self.assertEqual(fh.failure_reason('', 1), 'Quartus compile failed (exit 1, None errors)')
        # A later error's location is not attached to the first error's message.
        two = ('Error (12006): Node instance "u" instantiates undefined entity "x"\n'
               'Error (10170): syntax error File: /w/src/a.sv Line: 7\n')
        self.assertEqual(fh.failure_reason(two, 2), 'Quartus compile failed (exit 2, None errors): '
                         'Error (12006) Node instance "u" instantiates undefined entity "x"')

    def test_store_result_checks_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / 'r.json'
            bad.write_text(json.dumps({'measured': '0' * 40}))
            with self.assertRaises(SystemExit):
                up.fpga(384, result=bad)


if __name__ == '__main__':
    unittest.main()
