"""Adverse and positive cases for the central RTL style checker."""
from pathlib import Path
import re
import subprocess
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools/style'))
import rtl_style  # noqa: E402

PRODUCT = 'src/nand2mario/rtl/core/example.sv'
DV = 'src/nand2mario/dv/core/example_fixture.sv'


def rules(text, path=PRODUCT, file_class='product'):
    return sorted({f.rule for f in rtl_style.check_text(path, text, file_class)})


class ClassificationTests(unittest.TestCase):
    def test_classes(self):
        cases = {
            'src/common/rtl/macros.vh': 'macro',
            'src/common/rtl/assertion_macros.vh': 'macro',
            'src/common/rtl/n2a_uart_rx.sv': 'product',
            'src/nand2linux/rtl/core/n2l_cpu.sv': 'product',
            'src/nand2doom/rtl/ls/n2d_dcache.sv': 'product',
            'src/nand2mario/rtl/memory/n2m_dual_port_ram.sv': 'product',
            'src/common/dv/clock_reset/n2a_nba_fixture.sv': 'dv',
            'src/nand2doom/dv/platform/n2d_integrated_system.sv': 'dv',
            'src/nand2linux/sw/boot.S': None,
            'tools/build/fixtures/build_fixture.sv': None,
            'wiki/bkm/bkm_rtl.md': None,
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertEqual(expected, rtl_style.classify(path))


class NonblockingDetectionTests(unittest.TestCase):
    def test_comparisons_are_not_assignments(self):
        text = """
        module m; logic [7:0] a, b; logic c;
        always_comb begin
          if (a <= b) c = 1'b1; else c = 1'b0;
          for (int i = 0; i <= 7; i++) c = c;
          c = (a <= 8'd3) ? 1'b1 : 1'b0;
        end
        assign c = a <= b;
        `N2A_ASSERT(p, clk, rst, a <= b)
        `N2A_ASSERT_PROPERTY(q, clk, rst, (a <= b) |=> c)
        localparam bit LE = 3 <= 4;
        endmodule
        """
        self.assertEqual([], rules(text))

    def test_assignments_are_detected(self):
        for body in ('q <= d;', 'mem[i] <= d;', 'regs.f <= 8\'h0;',
                     '{a, b} <= {b, a};', 'if (en) q <= d;', 'else q <= d;',
                     'begin q[3:0] <= d; end'):
            with self.subTest(body=body):
                text = f'module m; always_ff @(posedge clk) begin {body} end endmodule'
                self.assertIn('nonblocking-assignment', rules(text))

    def test_strings_and_comments_are_ignored(self):
        text = """
        module m;
        // always_ff @(posedge clk) q <= d; FROG_ASSERT wire
        /* initial begin assert(0); end `ifndef SYNTHESIS */
        `N2A_ASSERT_CLOCKED_FATAL(clk, rst, ok, "always_ff q <= d FROG_ wire initial assert")
        endmodule
        """
        self.assertEqual([], rules(text))


class ProductRuleTests(unittest.TestCase):
    def test_each_rule_fires(self):
        cases = {
            'legacy-name': '`FROG_ASSERT(x, clk, rst, 1)',
            'clocked-process': 'always_ff @(posedge clk) begin end',
            'clocked-process ': 'always @(posedge clk) begin end',
            'clocked-process  ': 'always_latch begin end',
            'net-declaration': 'wire w;',
            'net-declaration ': 'reg [3:0] r;',
            'net-declaration  ': 'tri [15:0] dq;',
            'net-declaration   ': 'inout logic [15:0] dq,',
            'synthesis-guard': '`ifndef SYNTHESIS\n`endif',
            'synthesis-guard ': '`ifdef SYNTHESIS\n`endif',
            'module-function': 'function automatic logic f(input logic a); return a; endfunction',
            'module-function ': 'task t(); endtask',
            'module-typedef': 'typedef logic [3:0] nibble_t;',
            'module-typedef ': 'typedef struct packed { logic a; logic [2:0] b; } pair_t;',
            'module-typedef  ': 'typedef enum logic [1:0] {IDLE, BUSY} state_t;',
            'raw-initial': 'initial $fatal(1, "x");',
            'raw-assert': 'assert property (@(posedge clk) a);',
            'transition-macro': '`N2A_NBA(q, d);',
            'transition-macro ': '`N2A_COMPAT_DFF_RST(q, d, clk, rst)',
            'pragma-prose': '// synthesis rejects this construct',
        }
        for rule, snippet in cases.items():
            with self.subTest(rule=rule.strip(), snippet=snippet):
                text = f'module m;\n{snippet}\nendmodule\n'
                self.assertIn(rule.strip(), rules(text))

    def test_always_comb_and_macro_calls_are_clean(self):
        text = """
        `include "src/common/rtl/macros.vh"
        module m (input logic clk, rst, d, output logic q);
          logic d_next;
          always_comb begin d_next = d ^ q; end
          `N2A_DFF_RST(q, d_next, clk, rst)
          `N2A_MEM_WRITE(mem, clk, we, addr, data)
          `N2A_MEM_WRITE_ARST_GATED(fifo, clk, rst, push, wptr, data)
          `N2A_DFF_ARRAY_RST_EN_RANGE(palette[1], palette_next[1], clk, 1'b1, rst, 0, 255)
          `N2A_DFF_ARRAY_RST_RANGE(palette[0], palette_next[0], clk, rst, 0, 255)
          `N2A_ASSERT_PARAM(g_bad, WIDTH > 0, "WIDTH must be positive")
          `N2A_ASSERT_CLOCKED_ARST_FATAL(clk, rst, !$isunknown(d), "unknown")
          `N2A_ASSERT_ERROR_STABLE_WHEN(hold, clk, rst, h, q)
        endmodule
        """
        self.assertEqual([], rules(text))

    def test_package_functions_are_allowed(self):
        text = 'package p; function automatic logic f(input logic a); return a; endfunction endpackage'
        self.assertEqual([], rules(text, 'src/nand2mario/rtl/core/p_pkg.sv'))

    def test_package_typedefs_are_allowed(self):
        text = ('package p_pkg; typedef struct packed { logic a; } s_t; typedef enum logic {A, B} e_t;\n'
                'endpackage')
        self.assertEqual([], rules(text, 'src/nand2mario/rtl/core/p_pkg.sv'))

    def test_inventoried_typedef_passes_by_file_and_name(self):
        # The inventory is empty (#274); a synthetic entry keeps the file and
        # name matching it would apply covered.
        path, names = 'src/nand2doom/rtl/ls/n2d_dcache.sv', ('state_t',)
        patch = mock.patch.dict(rtl_style.TYPEDEF_INVENTORY, {path: names})
        patch.start()
        self.addCleanup(patch.stop)
        listed = f'module m; typedef logic [3:0] {names[0]}; endmodule'
        self.assertEqual([], rules(listed, path))
        unlisted = 'module m; typedef logic [3:0] brand_new_t; endmodule'
        self.assertEqual(['module-typedef'], rules(unlisted, path))           # same file, new name
        self.assertEqual(['module-typedef'], rules(listed, PRODUCT))         # same name, other file
        self.assertEqual([], rules(unlisted, DV, 'dv'))                      # DV fixtures are not product RTL

    def test_typedef_name_ignores_nested_dimensions(self):
        cases = {
            'typedef logic brand_new_t [LUT[$bits(state_t)]];': 'brand_new_t',
            'typedef logic state_t [LUT[0]];': 'state_t',
            'typedef logic [W-1:0] word_t [$clog2(DEPTH)][2];': 'word_t',
            'typedef logic [$bits(other_t)-1:0] packed_t;': 'packed_t',
            'typedef struct packed { logic [A[1]:0] f; inner_t g; } outer_t;': 'outer_t',
            'typedef enum logic [$clog2(N)-1:0] {S0 = (1), S1} fsm_t;': 'fsm_t',
            "typedef n2l_pkg::t_word scoped_t [{W, 2'b0}];": 'scoped_t',
        }
        for text, name in cases.items():
            with self.subTest(text=text):
                self.assertEqual([name], [n for _, n in rtl_style.typedef_names(text)])
        # The review repros against an inventoried name in a real product
        # file (a synthetic entry: the inventory itself is empty since #274).
        path = 'src/nand2doom/rtl/ls/n2d_dcache.sv'
        with mock.patch.dict(rtl_style.TYPEDEF_INVENTORY, {path: ('state_t',)}):
            self.assertEqual(['module-typedef'],
                             rules('module m; typedef logic brand_new_t [LUT[$bits(state_t)]]; endmodule', path))
            self.assertEqual([], rules('module m; typedef logic state_t [LUT[0]]; endmodule', path))

    def test_typedef_inventory_only_shrinks(self):
        # Pinned at the rule's introduction (#272) and lowered by migrations
        # (#288: n2d_if t_btb_entry/t_ras_regs moved by #278; #273 part 1: the
        # n2l boot DMA, boot UART handoff, host bridge, UART mux, PS/2 and warm
        # reset typedefs moved into their packages; #274 nand2mario: every n2m
        # typedef moved into n2m_timer_pkg, n2m_ppu_pkg or n2m_display_pkg;
        # #384 removed n2l_icache and its three typedefs; #273 part 2: the
        # n2l MC read-queue entry moved into n2l_mc_types_pkg and the
        # parameter-dependent cache-pipe typedefs became
        # PARAMETER_TYPEDEF_EXCEPTIONS; #274 common: the UART, PS/2 and JTAG
        # keyboard records moved into n2a_types_pkg with their parameter-sized
        # fields split into registers, and the register-file word alias was
        # dropped; #274 nand2doom: every n2d typedef moved into n2d_core_pkg,
        # n2d_core_types_pkg, n2d_ls_types_pkg or n2d_types_pkg, with their
        # parameter-sized fields split into registers).
        # The inventory is now empty in every project; any entry is a new
        # module-local typedef.
        self.assertEqual({}, rtl_style.TYPEDEF_INVENTORY)
        self.assertEqual({}, rtl_style.typedef_inventory_counts())

    def test_typedef_inventory_entries_are_live(self):
        # A migrated typedef must leave the inventory: every entry still names
        # a typedef declared outside a package in that product file.
        for path, names in rtl_style.TYPEDEF_INVENTORY.items():
            with self.subTest(path=path):
                self.assertEqual('product', rtl_style.classify(path))
                text = rtl_style.strip_comments_and_strings((ROOT / path).read_text())
                spans = rtl_style._package_spans(text)
                live = [n for i, n in rtl_style.typedef_names(text) if not rtl_style._in_spans(i, spans)]
                self.assertEqual(sorted(live), sorted(names))

    def test_parameter_typedef_exceptions_pass_by_file_and_name(self):
        path, names = next(iter(sorted(rtl_style.PARAMETER_TYPEDEF_EXCEPTIONS.items())))
        self.assertEqual([], rules(f'module m; typedef logic [W-1:0] {names[0]}; endmodule', path))
        self.assertEqual(['module-typedef'], rules('module m; typedef logic [W-1:0] brand_new_t; endmodule', path))
        self.assertEqual(['module-typedef'], rules(f'module m; typedef logic [3:0] {names[0]}; endmodule'))

    def test_parameter_typedef_exceptions_are_live_and_parameter_dependent(self):
        # An exception is sanctioned only while its type still exists outside a
        # package in that file and its declaration names one of the module's
        # parameters or localparams (directly or through another listed type).
        self.assertFalse(set(rtl_style.PARAMETER_TYPEDEF_EXCEPTIONS) & set(rtl_style.TYPEDEF_INVENTORY))
        for path, names in rtl_style.PARAMETER_TYPEDEF_EXCEPTIONS.items():
            with self.subTest(path=path):
                self.assertEqual('product', rtl_style.classify(path))
                text = rtl_style.strip_comments_and_strings((ROOT / path).read_text())
                spans = rtl_style._package_spans(text)
                found = {n: i for i, n in rtl_style.typedef_names(text) if not rtl_style._in_spans(i, spans)}
                self.assertEqual(sorted(found), sorted(names))
                params = set(re.findall(r'\b(?:parameter|localparam)\b[^=;]*?\b(\w+)\s*=', text))
                self.assertTrue(params)
                for name, index in found.items():
                    depth, end = 0, index
                    while not (text[end] == ';' and depth == 0):
                        depth += {'{': 1, '}': -1}.get(text[end], 0)
                        end += 1
                    words = set(re.findall(r'\b\w+\b', text[index:end])) - {name}
                    self.assertTrue(words & (params | set(names)), f'{name} names no module parameter')
                # Not used on ports: no excepted type appears in the ANSI port list.
                header = re.search(r'\bmodule\s+\w+\s*(?:#\s*\((?:[^()]|\([^()]*\))*\)\s*)?\((.*?)\);', text, re.S)
                self.assertIsNotNone(header)
                port_words = set(re.findall(r'\b\w+\b', header.group(1)))
                self.assertFalse(port_words & set(names), 'an excepted type is used on a port')

    def test_resolved_bus_needs_inventory(self):
        text = 'module m (inout tri [15:0] dq); endmodule'
        self.assertIn('net-declaration', rules(text))
        rtl_style.RESOLVED_NET_INVENTORY[PRODUCT] = ('dq',)
        try:
            self.assertEqual([], rules(text))
        finally:
            del rtl_style.RESOLVED_NET_INVENTORY[PRODUCT]

    def test_g3_resolved_device_bus_is_exactly_scoped(self):
        for fixture in ('g3', 'board'):
            path = f'src/nand2linux/dv/memory/n2l_sdram_{fixture}_fixture.sv'
            text = 'module m; tri [15:0] dram_dq; endmodule'
            nets = ('dram_dq', 'probe_unused_dq') if fixture == 'g3' else ('dram_dq',)
            self.assertEqual(rtl_style.RESOLVED_NET_INVENTORY[path], nets)
            self.assertEqual([], rules(text, path, 'dv'))
            self.assertIn('net-declaration', rules(text.replace('dram_dq', 'other'), path, 'dv'))
            self.assertIn('net-declaration', rules(text, path.replace(f'_{fixture}_', '_other_'), 'dv'))
        path = 'src/nand2linux/dv/memory/n2l_boot_dma_soc_fixture.sv'
        text = 'module m; tri [15:0] dram_dq; endmodule'
        self.assertEqual(rtl_style.RESOLVED_NET_INVENTORY[path], ('dram_dq',))
        self.assertEqual([], rules(text, path, 'dv'))
        self.assertIn('net-declaration', rules(text.replace('dram_dq', 'other'), path, 'dv'))


class PragmaProseTests(unittest.TestCase):
    def test_prose_starting_with_pragma_keyword_is_flagged_in_every_class(self):
        for path, cls in ((PRODUCT, 'product'), (DV, 'dv'),
                          ('src/common/rtl/macros.vh', 'macro')):
            with self.subTest(cls=cls):
                text = ('module m;\n// synthesis rejects $low on a slice\n/* Synopsys tools also choke */\n'
                        '// Verilator cannot observe the X case.\nendmodule\n')
                self.assertEqual(['pragma-prose'] * 3,
                                 [f.rule for f in rtl_style.check_text(path, text, cls)])

    def test_intentional_directives_and_ordinary_prose_pass(self):
        text = ('module m;\n// synthesis translate_off\n// synthesis translate_on\n'
                '// synopsys full_case parallel_case\n// altera_attribute preserve\n'
                '// Quartus rejects $low on a slice; this synthesis note is fine\n'
                '/* verilator lint_off UNUSEDSIGNAL */\n/* verilator lint_on UNUSEDSIGNAL */\n'
                '// verilator public_flat_rw\n// Two-state simulation cannot observe X\n'
                '/* pragma keep */\nendmodule\n')
        self.assertEqual([], rules(text))


class ClassRuleTests(unittest.TestCase):
    def test_dv_allows_processes_but_not_legacy_or_nets(self):
        text = """
        module f; always_ff @(posedge clk) q <= d;
        `ifndef SYNTHESIS
        initial assert (1);
        `endif
        endmodule
        """
        self.assertEqual([], rules(text, DV, 'dv'))
        self.assertEqual(['legacy-name', 'net-declaration'],
                         rules(text + '`FROG_X wire w;', DV, 'dv'))

    def test_macro_file_bodies_are_exempt_but_top_level_is_not(self):
        text = "`define X(Q, D, CLK) \\\n  always_ff @(posedge (CLK)) begin \\\n    Q <= D; \\\n  end\n"
        self.assertEqual([], rules(text, 'src/common/rtl/macros.vh', 'macro'))
        self.assertEqual(['legacy-name'],
                         rules(text + '`ifndef FROG_DISABLE_ASSERTIONS\n`endif\n',
                               'src/common/rtl/assertion_macros.vh', 'macro'))


class RepositoryGateTests(unittest.TestCase):
    def test_owned_projects_are_clean(self):
        report = rtl_style.run(ROOT, ['common', 'nand2tetris', 'nand2mario'])
        self.assertGreater(report.files, 20)
        self.assertEqual([], [f.render() for f in report.findings])

    def test_cli_check_and_inventory(self):
        for argv, expect_zero in ((['check', '--project', 'common'], True),
                                  (['inventory'], True)):
            with self.subTest(argv=argv):
                result = subprocess.run([sys.executable, 'tools/style/rtl_style.py', *argv],
                                        cwd=ROOT, capture_output=True, text=True)
                self.assertEqual(0 if expect_zero else 1, result.returncode, result.stdout)
        result = subprocess.run([sys.executable, 'tools/style/rtl_style.py', 'check',
                                 '--path', 'src/common/dv/clock_reset/n2a_nba_fixture.sv'],
                                cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stdout)

    def test_adverse_fixture_fails_with_every_rule(self):
        fixture = 'tools/style/tests/fixtures/adverse_product.sv'
        result = subprocess.run([sys.executable, 'tools/style/rtl_style.py', 'check',
                                 '--path', fixture, '--as', 'product'],
                                cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(1, result.returncode, result.stdout)
        for rule in rtl_style.RULES:
            with self.subTest(rule=rule):
                self.assertIn(f': {rule}: ', result.stdout)
        self.assertIn('resolved-net inventory', result.stdout)
        self.assertIn('typedef inventory (migrate into packages)', result.stdout)

    def test_resolved_net_inventory_is_explicit(self):
        for path, nets in rtl_style.RESOLVED_NET_INVENTORY.items():
            with self.subTest(path=path):
                self.assertTrue(path.startswith('src/'))
                self.assertIn(rtl_style.classify(path), ('product', 'dv'))
                self.assertTrue(nets)
        text = 'module m (inout tri [15:0] DRAM_DQ); wire w; endmodule'
        path = 'src/nand2doom/rtl/other/n2d_de10_lite.sv'
        self.assertEqual(['net-declaration'], rules(text, path))
        self.assertEqual([], rules('module m (inout tri [15:0] DRAM_DQ); endmodule', path))

    def test_initialization_call_sites_are_clean(self):
        text = ('module m; logic [31:0] rom [0:15]; int knob; logic mode;\n'
                '`N2A_MEM_INIT_FILE(rom, "boot.hex")\n'
                '`N2A_MEM_INIT_PLUSARG(rom, "ROM=%s", 8*512, "missing")\n'
                '`N2A_PLUSARG_INT(knob, "KNOB=%d", 0)\n'
                '`N2A_PLUSARG_CHOICE2(mode, "MODE=%s", 1\'b0, "a", 1\'b0, "b", 1\'b1, "bad %s")\n'
                'endmodule')
        self.assertEqual([], rules(text))

if __name__ == '__main__':
    unittest.main()
