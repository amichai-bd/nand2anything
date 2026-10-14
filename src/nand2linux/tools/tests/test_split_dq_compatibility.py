"""Exact split-DQ adaptation guards; host checks are not HDL equivalence proof.

Issue #593's contract is wiki/src/nand2linux/platform/ASIC.md#adaptation.
Relative to 020e1b33a223c192c87a1cbb680f087134af7250, only these changes
are admitted: default-zero legacy/split selectors and DQ ports, moving the
SoC's resolved bus to its boundary, selecting split mode on its child, and
sinking unused outputs in legacy fixtures. The controller input mux remains
before the existing fast capture register; data/OE retain the old drivers.

Reverse only complete, counted adaptation fragments, then compare the old
whole-file digest. Unlike repinning current bodies, this rejects every other
state-machine, clock, reset, capture, model or fixture change. The preserved
hashes are historical source guards, not a substitute for public-pin DV:
n2l_sdram_board_capture/n2l_sdram_fast_io and n2l_sdram_split_legacy/n2l_sdram_split_fast
are owned by wiki/src/nand2linux/platform/ASIC.md#closure-and-verification.
"""
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[4]
SPLIT_CONTROL = 'src/nand2linux/dv/platform/n2l_split_dq_lint.v'
SOC = 'src/nand2linux/rtl/other/n2l_soc.sv'
JTAG_CONTROL = 'src/nand2linux/dv/input/n2l_jtag_soc_lint.v'
JTAG_ENDPOINT = 'src/common/rtl/n2a_jtag_keyboard.sv'

# (Historical full-file SHA-256, exact (current fragment, historical fragment) pairs.)
LEGACY = {
    'src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv': (
        'd7006eb1890875bb0ac95e9298b7b9274a0ad4bb85bdc105590ee913a306cde9', (
        ("""\
    // Padless consumers select separate DQ input/output/enable; legacy pins remain default.
    parameter bit DQ_SPLIT = 1'b0,
""", ''),
        ("""\
    input  logic [31:0]                               DRAM_DQ_i,
    output logic [31:0]                               DRAM_DQ_o,
    output logic                                      DRAM_DQ_oe,
""", ''),
        ("""\
    logic [31:0]    dq_read;
""", ''),
        ("""\
        `N2A_DFF(dq_input_q, dq_read, clk)
""", """\
        `N2A_DFF(dq_input_q, DRAM_DQ, clk)
"""),
        ("""\
        assign read_beat = dq_read;
""", """\
        assign read_beat = DRAM_DQ;
"""),
        ("""\
    assign DRAM_DQ_o = write_beat;
    assign DRAM_DQ_oe = drive_data;
    generate
    if (DQ_SPLIT) begin : g_split_dq
        // No tristate driver exists in this elaborated digital-core branch.
        assign dq_read = DRAM_DQ_i;
    end else begin : g_resolved_dq
        assign dq_read = DRAM_DQ;
        assign DRAM_DQ = drive_data ? write_beat : 32'bz;
        `N2A_UNUSED_BITS(unused_split_input, DRAM_DQ_i)
    end
    endgenerate
""", """\
    assign DRAM_DQ = drive_data ? write_beat : 32'bz;
"""),
    )),
    'src/nand2linux/rtl/other/n2l_soc.sv': (
        '1df39ad969ad6f75abcfb9a1e15db2078bc2c8cfecf949847a0da7fd3778600e', (
        ("""\
    // Backward-compatible padless SDRAM data boundary.
    parameter bit SDRAM_DQ_SPLIT = 1'b0,
""", ''),
        ("""\
    input  logic [31:0]              DRAM_DQ_i,
    output logic [31:0]              DRAM_DQ_o,
    output logic                     DRAM_DQ_oe,
""", ''),
        ("""\
    // Resolve FPGA pins at this boundary. The child always sees the same
    // sampled input and output/OE, without an internal bidirectional net.
    logic [31:0] sdram_dq_input;
    generate
        if (SDRAM_DQ_SPLIT) begin : g_split_dq
            assign sdram_dq_input = DRAM_DQ_i;
        end else begin : g_resolved_dq
            assign sdram_dq_input = DRAM_DQ;
            assign DRAM_DQ = DRAM_DQ_oe ? DRAM_DQ_o : 32'bz;
            `N2A_UNUSED_BITS(unused_split_input, DRAM_DQ_i)
        end
    endgenerate

""", ''),
        ("""\
        .DQ_SPLIT              (1'b1),
""", ''),
        ("""\
        .DRAM_DQ               (),
        .DRAM_DQ_i             (sdram_dq_input),
        .DRAM_DQ_o             (DRAM_DQ_o),
        .DRAM_DQ_oe            (DRAM_DQ_oe),
""", """\
        .DRAM_DQ               (DRAM_DQ),
"""),
    )),
    'src/nand2linux/dv/platform/n2l_halt_fixture.sv': (
        'c4f5d2e72b68e47734008abf1e075b31424476266fdea7a4b0d93515b3d4c059', (
        ("""\
    logic [31:0] unused_split_dq_output;
    logic unused_split_dq_enable;

""", ''),
        ("""\
        .DRAM_DQ            (dram_dq), .DRAM_DQ_i('0), .DRAM_DQ_o(unused_split_dq_output), .DRAM_DQ_oe(unused_split_dq_enable),
""", """\
        .DRAM_DQ            (dram_dq),
"""),
    )),
    'src/nand2linux/dv/memory/n2l_sdram_g3_fixture.sv': (
        '36a293a64b6e7a96dec2ff77bfe742bfbb493d55a2db51ce6d37ad1ee5b5fe77', (
        ("""\
    logic [31:0] unused_split_dq_output;
    logic unused_split_dq_enable;

""", ''),
        ("""\
        .DRAM_DQM(dram_dqm), .DRAM_DQ(dram_dq), .DRAM_DQ_i('0), .DRAM_DQ_o(unused_split_dq_output), .DRAM_DQ_oe(unused_split_dq_enable)
""", """\
        .DRAM_DQM(dram_dqm), .DRAM_DQ(dram_dq)
"""),
    )),
}


def check_legacy_body(path, data):
    """Require the complete approved delta and retain the historical body pin."""
    digest, changes = LEGACY[path]
    text = data.decode()
    for current, historical in changes:
        assert text.count(current) == 1, (path, current)
        text = text.replace(current, historical, 1)
    assert hashlib.sha256(text.encode()).hexdigest() == digest, path


def check_soc_controls(sources, own):
    """Only the target control and two exact shared controls, in owned order."""
    assert [p for p in sources if p.endswith('_lint.v')] == [own, SPLIT_CONTROL, JTAG_CONTROL]
    assert sources[0] == own
    index = sources.index(SPLIT_CONTROL)
    assert sources[index + 1:index + 2] == [SOC]
    assert sources[sources.index(JTAG_CONTROL) - 1] == JTAG_ENDPOINT


def check_split_control(data):
    # This is the one added subject inventoried at Verilator 5.052. Preserve
    # both path forms and the complete diagnostic matcher, never all pins/files.
    expected = [
        '`verilator_config',
        *[f'lint_off -rule PINCONNECTEMPTY -file "{prefix}{SOC}" '
          '-match "*Instance pin connected by name with empty reference: \'DRAM_DQ\'*"'
          for prefix in ('', '*/')],
    ]
    assert [line for line in data.decode().splitlines() if not line.startswith('//')] == expected


class SplitDqCompatibility(unittest.TestCase):
    def test_only_documented_boundary_changes_from_020e1b3(self):
        for path in LEGACY:
            with self.subTest(path=path):
                check_legacy_body(path, (ROOT/path).read_bytes())

    def test_every_adaptation_fragment_missing_duplicate_or_changed_fails(self):
        for path, (_, changes) in LEGACY.items():
            text = (ROOT/path).read_text()
            for current, _ in changes:
                for replacement in ('', current + current, current.replace('DQ', 'DX')):
                    # Declarations use lowercase dq names.
                    if replacement == current:
                        replacement = current.replace('dq', 'dx')
                    self.assertNotEqual(replacement, current)
                    with self.subTest(path=path, fragment=current, replacement=replacement), \
                         self.assertRaises(AssertionError):
                        check_legacy_body(path, text.replace(current, replacement, 1).encode())
            # The unchanged historical bytes remain guarded too.
            with self.subTest(path=path, mutation='unchanged body'), self.assertRaises(AssertionError):
                check_legacy_body(path, text.replace('endmodule', 'endmodule // drift', 1).encode())

    def test_default_mode_capture_and_fixture_semantics_cannot_drift(self):
        mutations = {
            'src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv': (
                ("DQ_SPLIT = 1'b0", "DQ_SPLIT = 1'b1"),
                ('dq_input_q, dq_read, clk', 'dq_input_q, DRAM_DQ_i, clk'),
                ('DRAM_DQ_oe = drive_data', "DRAM_DQ_oe = 1'b1"),
                ('dq_read = DRAM_DQ_i', 'dq_read = DRAM_DQ_o'),
                ('dq_read = DRAM_DQ;', 'dq_read = DRAM_DQ_i;'),
            ),
            SOC: (
                ("SDRAM_DQ_SPLIT = 1'b0", "SDRAM_DQ_SPLIT = 1'b1"),
                (".DQ_SPLIT              (1'b1)", ".DQ_SPLIT              (1'b0)"),
                ('sdram_dq_input = DRAM_DQ;', 'sdram_dq_input = DRAM_DQ_i;'),
                ('DRAM_DQ_oe ? DRAM_DQ_o', '!DRAM_DQ_oe ? DRAM_DQ_o'),
            ),
            'src/nand2linux/dv/platform/n2l_halt_fixture.sv': (
                (".DRAM_DQ_i('0)", ".DRAM_DQ_i('1)"),
                ('.DRAM_DQ            (dram_dq)', '.DRAM_DQ            ()'),
                ('logic [31:0] unused_split_dq_output', 'logic [15:0] unused_split_dq_output'),
            ),
            'src/nand2linux/dv/memory/n2l_sdram_g3_fixture.sv': (
                (".DRAM_DQ_i('0)", ".DRAM_DQ_i('1)"),
                (".mem_quiesce(1'b0)", ".mem_quiesce(1'b1)"),
                ('.DRAM_DQ(dram_dq)', '.DRAM_DQ(probe_unused_dq)'),
            ),
        }
        for path, replacements in mutations.items():
            text = (ROOT/path).read_text()
            for old, new in replacements:
                self.assertEqual(text.count(old), 1)
                with self.subTest(path=path, mutation=new), self.assertRaises(AssertionError):
                    check_legacy_body(path, text.replace(old, new).encode())

    def test_each_soc_consumer_requires_complete_ordered_controls(self):
        targets = json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        for target in ('n2l_halt_regression', 'n2l_canonical_baremetal',
                       'n2l_g2_cache_events', 'n2l_g2_composed',
                       'n2l_host_write_rejection', 'n2l_reset_reservation',
                       'n2l_warm_consumers_response', 'n2l_warm_consumers_refresh'):
            sources = targets[target]['sources']
            own = sources[0]
            check_soc_controls(sources, own)
            for control in (own, SPLIT_CONTROL, JTAG_CONTROL):
                moved = sources.copy()
                moved.remove(control)
                moved.insert(1, control)
                for bad in ([p for p in sources if p != control], sources + [control], moved,
                            sources + ['foreign_lint.v']):
                    with self.subTest(target=target, control=control, sources=bad), \
                         self.assertRaises(AssertionError):
                        check_soc_controls(bad, own)
            # Keep the control order but detach either shared rule from its subject.
            for subject in (SOC, JTAG_ENDPOINT):
                bad = sources.copy()
                bad.remove(subject)
                bad.insert(1, subject)
                with self.subTest(target=target, moved_subject=subject), self.assertRaises(AssertionError):
                    check_soc_controls(bad, own)

    def test_exact_split_control_and_negative_subjects(self):
        data = (ROOT/SPLIT_CONTROL).read_bytes()
        check_split_control(data)
        for bad in (data.replace(b"'DRAM_DQ'", b"'*'"),
                    data.replace(SOC.encode(), b'*'),
                    data.replace(b'PINCONNECTEMPTY', b'WIDTH'),
                    data + data.splitlines(keepends=True)[-1],
                    b'\n'.join(data.splitlines()[:-1]) + b'\n',
                    data.replace(b'*/src/', b'*src/')):
            with self.subTest(mutation=bad), self.assertRaises(AssertionError):
                check_split_control(bad)


if __name__ == '__main__':
    unittest.main()
