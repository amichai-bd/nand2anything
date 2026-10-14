"""Source-level checks of the common memory backend boundary.

These run without Verilator or Quartus. They pin the exact vendor parameters
and pin ties the Intel backends request, keep the portable and Intel files of
one contract mutually exclusive in every registry and Quartus configuration,
keep the third n2a_sync_ram ASIC file exclusive of those two and out of every
Quartus list, forbid `ifdef inside every backend file, keep the DV-only
altsyncram port stub out of every synthesis source list, and check that the
stub rejects the shapes each contract forbids. The IHP SRAM backends
(n2a_sync_ram_wt, n2a_sdp_ram) match their portable twins, tie the macros as
the HAS requires, and appear only in IHP ORFS design includes or in Verilator
targets that also list their DV macro model.
"""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[4]
STUB = "src/common/dv/memory/n2a_altsyncram_port_stub.sv"
HELD = "src/common/rtl/n2a_sync_ram_held.sv"
SYNC_ASIC = "src/common/rtl/n2a_sync_ram_asic.sv"
# Portable, Intel, and ASIC files of n2a_sync_ram. At most one may be listed.
SYNC_BACKENDS = (
    "src/common/rtl/n2a_sync_ram.sv",
    "src/common/rtl/n2a_sync_ram_intel.sv",
    SYNC_ASIC,
)
ROM_INTEL = "src/common/rtl/n2a_rom_intel.sv"
TDP_INTEL = "src/common/rtl/n2a_tdp_ram_intel.sv"
SYNC_WT = "src/common/rtl/n2a_sync_ram_wt.sv"
SYNC_WT_IHP = "src/common/rtl/n2a_sync_ram_wt_ihp.sv"
SDP_PORTABLE = "src/common/rtl/n2a_sdp_ram_portable.sv"
SDP_IHP = "src/common/rtl/n2a_sdp_ram_ihp.sv"
# IHP backend -> (portable twin, DV macro model it needs in Verilator, macro cell).
IHP_BACKENDS = {
    SYNC_WT_IHP: (SYNC_WT, "src/common/dv/memory/RM_IHPSG13_1P_4096x16_c3_bm_bist.sv",
                  "RM_IHPSG13_1P_4096x16_c3_bm_bist"),
    SDP_IHP: (SDP_PORTABLE, "src/common/dv/memory/RM_IHPSG13_2P_1024x16_c2_bm_bist.sv",
              "RM_IHPSG13_2P_1024x16_c2_bm_bist"),
}
# Every backend file of a contract; a source list holds at most one per group.
CONTRACT_BACKENDS = {
    "n2a_sync_ram": SYNC_BACKENDS,
    "n2a_sync_ram_wt": (SYNC_WT, SYNC_WT_IHP),
    "n2a_sdp_ram": (SDP_PORTABLE, "src/common/rtl/n2a_sdp_ram_intel.sv", SDP_IHP),
}
ORFS_DESIGN_INCLUDES = "src/*/asic/openroad/*.mk"
# The single Linux implementation's Quartus list is its checked-in QSF (QUARTUS_QSF_FILES).
QUARTUS_CONFIG_GLOBS = ("src/*/cfg/*quartus*.json",)

# (portable file, Intel file, public module name)
PAIRS = (
    ("src/common/rtl/n2a_sdp_ram_portable.sv", "src/common/rtl/n2a_sdp_ram_intel.sv", "n2a_sdp_ram"),
    ("src/common/rtl/n2a_sync_ram.sv", "src/common/rtl/n2a_sync_ram_intel.sv", "n2a_sync_ram"),
    ("src/common/rtl/n2a_sdp_ram_dc_portable.sv", "src/common/rtl/n2a_sdp_ram_dc_intel.sv", "n2a_sdp_ram_dc"),
    ("src/common/rtl/n2a_rom_portable.sv", ROM_INTEL, "n2a_rom"),
    ("src/common/rtl/n2a_tdp_ram_portable.sv", TDP_INTEL, "n2a_tdp_ram"),
)

COMMON_PARAMETERS = {
    "intended_device_family": "INTEL_DEVICE_FAMILY",
    "ram_block_type": "INTEL_RAM_BLOCK_TYPE",
    "lpm_type": '"altsyncram"',
    "width_a": "IMPLEMENTATION_DATA_WIDTH",
    "widthad_a": "REQUIRED_ADDR_WIDTH",
    "numwords_a": "DEPTH",
    "width_byteena_a": "1",
    "outdata_reg_a": '"UNREGISTERED"',
    "clock_enable_input_a": '"BYPASS"',
    "clock_enable_output_a": '"BYPASS"',
    "power_up_uninitialized": '"FALSE"',
}
PORT_B_PARAMETERS = {
    "width_b": "IMPLEMENTATION_DATA_WIDTH",
    "widthad_b": "REQUIRED_ADDR_WIDTH",
    "numwords_b": "DEPTH",
    "outdata_reg_b": '"UNREGISTERED"',
    "clock_enable_input_b": '"BYPASS"',
    "clock_enable_output_b": '"BYPASS"',
}
EXPECTED_PARAMETERS = {
    "src/common/rtl/n2a_sdp_ram_intel.sv": {
        **COMMON_PARAMETERS, **PORT_B_PARAMETERS,
        "operation_mode": '"DUAL_PORT"',
        "init_file": '"UNUSED"',
        "address_reg_b": '"CLOCK0"',
        "rdcontrol_reg_b": '"CLOCK0"',
        "read_during_write_mode_mixed_ports": '"OLD_DATA"',
    },
    "src/common/rtl/n2a_sync_ram_intel.sv": {
        **COMMON_PARAMETERS,
        "operation_mode": '"SINGLE_PORT"',
        "init_file": '"UNUSED"',
        "read_during_write_mode_port_a": '"OLD_DATA"',
    },
    "src/common/rtl/n2a_sdp_ram_dc_intel.sv": {
        **COMMON_PARAMETERS, **PORT_B_PARAMETERS,
        "operation_mode": '"DUAL_PORT"',
        "init_file": '"UNUSED"',
        "address_reg_b": '"CLOCK1"',
        "rdcontrol_reg_b": '"CLOCK1"',
        "read_during_write_mode_mixed_ports": '"DONT_CARE"',
    },
    ROM_INTEL: {
        **COMMON_PARAMETERS,
        "operation_mode": '"ROM"',
        "init_file": "INIT_FILE",
        "init_file_layout": '"PORT_A"',
    },
    # True dual port: both ports write, so both same-port relationships are
    # pinned read-first and every port-B register (address, write data, write
    # control, byte enable, read control) is on the single clock.
    TDP_INTEL: {
        **COMMON_PARAMETERS, **PORT_B_PARAMETERS,
        "operation_mode": '"BIDIR_DUAL_PORT"',
        "init_file": '"UNUSED"',
        "read_during_write_mode_port_a": '"OLD_DATA"',
        "width_byteena_b": "1",
        "address_reg_b": '"CLOCK0"',
        "indata_reg_b": '"CLOCK0"',
        "wrcontrol_wraddress_reg_b": '"CLOCK0"',
        "byteena_reg_b": '"CLOCK0"',
        "rdcontrol_reg_b": '"CLOCK0"',
        "read_during_write_mode_port_b": '"OLD_DATA"',
        "read_during_write_mode_mixed_ports": '"OLD_DATA"',
    },
}
# String literals that must not appear anywhere in each Intel file. The
# same-clock contracts keep forbidding the dual-clock and don't-care values;
# the dual-clock contract forbids the same-clock and read-first values; the
# ROM forbids every RAM-only value. Unsupported block types are forbidden
# everywhere.
BLOCK_TYPES = ("M10K", "M20K", "MLAB", "LOGIC")
FORBIDDEN_VENDOR_VALUES = {
    "src/common/rtl/n2a_sdp_ram_intel.sv": ("NEW_DATA", "DONT_CARE", "CLOCK1", "ROM", "PORT_A") + BLOCK_TYPES,
    "src/common/rtl/n2a_sync_ram_intel.sv": ("NEW_DATA", "DONT_CARE", "CLOCK1", "ROM", "PORT_A", "DUAL_PORT") + BLOCK_TYPES,
    "src/common/rtl/n2a_sdp_ram_dc_intel.sv": ("NEW_DATA", "OLD_DATA", "CLOCK0", "ROM", "PORT_A") + BLOCK_TYPES,
    ROM_INTEL: ("NEW_DATA", "OLD_DATA", "DONT_CARE", "CLOCK0", "CLOCK1", "UNUSED", "SINGLE_PORT", "DUAL_PORT") + BLOCK_TYPES,
    TDP_INTEL: ("NEW_DATA", "DONT_CARE", "CLOCK1", "ROM", "PORT_A", "SINGLE_PORT", "DUAL_PORT") + BLOCK_TYPES,
}
# Exact pin connections per Intel file: functional pins carry contract
# signals, control pins that exist in the mode carry their inactive levels,
# and pins the mode does not have stay unconnected.
TIED = {
    "wren_b": "1'b0", "rden_a": "1'b1", "rden_b": "1'b1",
    "clocken0": "1'b1", "clocken1": "1'b1", "clocken2": "1'b1", "clocken3": "1'b1",
    "aclr0": "1'b0", "aclr1": "1'b0", "byteena_a": "1'b1", "byteena_b": "1'b1",
    "addressstall_a": "1'b0", "addressstall_b": "1'b0",
}
EXPECTED_PINS = {
    "src/common/rtl/n2a_sdp_ram_intel.sv": {
        **TIED, "clock0": "clk_i", "clock1": "1'b1", "wren_a": "write_enable_i",
        "address_a": "write_address_i", "data_a": "write_data_i",
        "address_b": "read_address_i", "q_b": "read_data_o",
    },
    "src/common/rtl/n2a_sync_ram_intel.sv": {
        **TIED, "clock0": "clk_i", "clock1": "1'b1", "wren_a": "write_enable_i",
        "address_a": "address_i", "data_a": "write_data_i", "q_a": "read_data_o",
    },
    "src/common/rtl/n2a_sdp_ram_dc_intel.sv": {
        **TIED, "clock0": "write_clk_i", "clock1": "read_clk_i", "wren_a": "write_enable_i",
        "address_a": "write_address_i", "data_a": "write_data_i",
        "address_b": "read_address_i", "q_b": "read_data_o",
    },
    ROM_INTEL: {
        **TIED, "clock0": "clk_i", "clock1": "1'b1",
        "address_a": "address_i", "q_a": "read_data_o",
    },
    # BIDIR_DUAL_PORT: every functional pin of both ports is connected (wren_b
    # and data_b carry port B's write, not their inactive ties).
    TDP_INTEL: {
        **{k: v for k, v in TIED.items() if k != "wren_b"},
        "clock0": "clk_i", "clock1": "1'b1",
        "wren_a": "a_write_enable_i", "address_a": "a_address_i",
        "data_a": "a_write_data_i", "q_a": "a_read_data_o",
        "wren_b": "b_write_enable_i", "address_b": "b_address_i",
        "data_b": "b_write_data_i", "q_b": "b_read_data_o",
    },
}
ALL_VENDOR_PINS = set(TIED) | {"clock0", "clock1", "wren_a", "address_a", "data_a",
                               "address_b", "data_b", "q_a", "q_b", "eccstatus"}
# Diagnostics the stub must keep, so every contract's forbidden shape is
# rejected at elaboration rather than modelled.
STUB_MESSAGES = (
    "SINGLE_PORT or DUAL_PORT or ROM", "MAX 10", "M9K or AUTO",
    "outdata_reg_a UNREGISTERED", "port-A OLD_DATA",
    "mixed-port OLD_DATA in single-clock DUAL_PORT", "entirely on CLOCK0",
    "mixed-port DONT_CARE in dual-clock DUAL_PORT", "rdcontrol_reg_b CLOCK1",
    "outdata_reg_b UNREGISTERED", "forbids init_file outside ROM",
    "forbids init_file_layout outside ROM", "non-empty init_file in ROM",
    "init_file_layout PORT_A in ROM", "port-A clock enables BYPASS",
    "port-B clock enables BYPASS", "power_up_uninitialized FALSE",
    "full-word writes",
    "OLD_DATA on both ports in BIDIR_DUAL_PORT", "mixed-port OLD_DATA in BIDIR_DUAL_PORT",
    "every port-B register on CLOCK0 in BIDIR_DUAL_PORT", "full-word port-B writes",
)


# Registries outside the root composition that select memory backends. The Linux
# registry is src/nand2linux/cfg/targets.json, so every Linux target is reached
# through the root composition.
EXTRA_REGISTRIES = ()
# Hand-maintained Quartus settings files that are a synthesis source list.
QUARTUS_QSF_FILES = ("src/nand2linux/fpga/n2l_de2_115.qsf",)


def _registries():
    root = json.loads((ROOT / "cfg/targets.json").read_text())
    yield "cfg/targets.json", root["targets"]
    for include in list(root["project_registries"]) + list(EXTRA_REGISTRIES):
        yield include, json.loads((ROOT / include).read_text())["targets"]


def _qsf_sources(path: Path) -> list[str]:
    import shlex
    sources = []
    for line in path.read_text().splitlines():
        words = shlex.split(line, comments=True)
        if words[:3] == ["set_global_assignment", "-name", "SYSTEMVERILOG_FILE"]:
            sources.append((path.parent / words[3]).resolve().relative_to(ROOT).as_posix())
    return sources


def _quartus_configs():
    seen = set()
    for pattern in QUARTUS_CONFIG_GLOBS:
        for path in sorted(ROOT.glob(pattern)):
            if path in seen:
                continue
            seen.add(path)
            config = json.loads(path.read_text())
            if isinstance(config, dict) and "sources" in config:
                yield path.relative_to(ROOT).as_posix(), config["sources"]
    for qsf in QUARTUS_QSF_FILES:
        yield qsf, _qsf_sources(ROOT / qsf)


_TOKEN = re.compile(r'/\*.*?\*/|//[^\n]*|"(?:[^"\\\n]|\\.)*"', re.S)


def _code_text(text):
    """Source with block comments, line comments and string literals removed in
    one left-to-right token scan, so a `/*` or `//` inside a quoted string can
    never erase following real code and quoted text never counts as code."""
    return _TOKEN.sub(lambda m: '""' if m.group(0).startswith('"') else " ", text)


def _repo_source(source):
    """A repository-relative, normalized, non-escaping regular file with no
    symlink component (the same rule n2l_quartus applies to staged inputs)."""
    parts = Path(source).parts
    assert source and not Path(source).is_absolute() and ".." not in parts and "." not in parts \
        and Path(source).as_posix() == source, f"Quartus source is not a normalized repository-relative path: {source}"
    node = ROOT
    for part in parts:
        node = node / part
        assert not node.is_symlink(), f"Quartus source has a symlink component: {source}"
    assert node.is_file(), f"Quartus source is not a regular repository file: {source}"
    return node


def _consumers_present(sources, module, read=None):
    """True when a listed non-common source instantiates `module` in code.
    Every listed source must pass `_repo_source` (a missing, absolute,
    escaping or symlinked entry is an assertion failure, never a silent skip)."""
    read = read or (lambda source: (ROOT / source).read_text())
    pattern = re.compile(rf"^\s*{module}\s*(#\s*\(|\w+\s*\()", re.M)
    found = False
    for source in sources:
        _repo_source(source)
        if source.startswith("src/common/rtl/"):
            continue
        if pattern.search(_code_text(read(source))):
            found = True
    return found


def _sync_backends_listed(sources):
    """At most one n2a_sync_ram backend file (portable, Intel, or ASIC)."""
    listed = [path for path in SYNC_BACKENDS if path in set(sources)]
    assert len(listed) <= 1, f"more than one n2a_sync_ram backend: {listed}"
    return listed


def _check_quartus_selection(sources):
    """Quartus lists: no DV source or stub; for every backend pair whose module
    is instantiated by a listed consumer (or, for n2a_sync_ram, by the held
    composition) exactly the Intel file is listed; a backend nobody
    instantiates is not listed at all; never both files of a pair; never the
    ASIC n2a_sync_ram file."""
    listed = set(sources)
    assert STUB not in listed, "DV port stub in a Quartus list"
    assert SYNC_ASIC not in listed, "ASIC sync RAM backend in a Quartus list"
    assert not (set(IHP_BACKENDS) & listed), "IHP SRAM backend in a Quartus list"
    _sync_backends_listed(sources)
    assert not any("/dv/" in s for s in listed), "DV source in a Quartus list"
    for portable, intel, module in PAIRS:
        assert not ({portable, intel} <= listed), f"{module}: portable and Intel backends both listed"
        consumed = _consumers_present(sources, module) or (module == "n2a_sync_ram" and HELD in listed)
        if consumed:
            assert intel in listed, f"{module}: a consumer is listed but the Intel backend is not"
            assert portable not in listed, f"{module}: portable backend listed for a Quartus build"
        else:
            assert not ({portable, intel} & listed), f"{module}: backend listed without any consumer"


def _instance_parameters(text: str) -> dict[str, str]:
    block = re.search(r"altsyncram\s*#\((.*?)\)\s*u_ram\s*\(", text, re.S)
    assert block, "altsyncram parameter block not found"
    return dict(re.findall(r"\.(\w+)\(([^()]*(?:\([^()]*\))?[^()]*)\)", block[1]))


def _instance_pins(text: str) -> dict[str, str]:
    instance = text.split(") u_ram (", 1)[1].split(");", 1)[0]
    return dict(re.findall(r"\.(\w+)\(([^()]*)\)", instance))


def _module_ports(text: str) -> list[str]:
    return re.findall(r"^\s+(?:input|output)\s+logic\s+(?:\[[^\]]+\]\s+)?(\w+)", text, re.M)


def _fatal_literal_for_label(rtl_text: str, label: str) -> str | None:
    """The complete `$fatal` message of the generate block or N2A_ASSERT_PARAM
    named `label`, or None when the label is absent or has no single fatal.

    Supported source shapes are exactly those the common memory RTL and the
    DV stub use today: one raw double-quoted string literal as the message
    argument (no adjacent-literal concatenation, no escape decoding, no
    macro-expanded text). The literal is returned as spelled in the source,
    which is also how Verilator prints it. This is a focused source guard,
    not a SystemVerilog parser."""
    stripped = re.sub(r"//[^\n]*", "", rtl_text)
    literal = r'"((?:[^"\\]|\\.)*)"'
    # N2A_ASSERT_PARAM(label, condition, "message") - condition may span lines.
    param = re.search(rf"N2A_ASSERT_PARAM\(\s*{label}\s*,.*?,\s*{literal}\s*\)", stripped, re.S)
    if param:
        return param[1]
    # generate block `begin : label ... $fatal(1, "message"); ... end`
    block = re.search(rf"begin\s*:\s*{label}\b(.*?)\bend\b", stripped, re.S)
    if not block:
        return None
    fatals = re.findall(rf"\$fatal\(\s*\d+\s*,\s*{literal}\s*\)", block[1])
    if len(fatals) == 1:
        return fatals[0]
    # Macro-owned fatal inside the block (N2A_MEM_INIT_PLUSARG's MESSAGE argument).
    macro = re.findall(rf"N2A_MEM_INIT_PLUSARG\([^)]*?,\s*{literal}\s*\)", block[1], re.S)
    return macro[0] if len(macro) == 1 and not fatals else None


class BackendSourceTests(unittest.TestCase):
    def test_pairs_define_one_public_module_and_match_ports(self):
        for portable, intel, module in PAIRS:
            with self.subTest(module=module):
                texts = [(ROOT / name).read_text() for name in (portable, intel)]
                for name, text in zip((portable, intel), texts):
                    self.assertEqual(re.findall(r"^module\s+(\w+)", text, re.M), [module])
                    # Only a file whose name differs from its module needs the waiver.
                    needs_waiver = Path(name).stem != module
                    self.assertEqual(text.count("lint_off DECLFILENAME"), int(needs_waiver), name)
                    self.assertEqual(len(re.findall(r"lint_off (?!DECLFILENAME|PINMISSING)", text)), 0)
                    self.assertNotIn("`ifdef", text)
                    self.assertNotIn("`ifndef", text)
                # Same public port list, in order, ignoring the Intel-only parameters.
                self.assertEqual(_module_ports(texts[0]), _module_ports(texts[1]))
                self.assertNotIn("altsyncram", texts[0])
                self.assertIn("altsyncram", texts[1])
                # Same contract parameters, in order; the Intel file adds only its two vendor facts.
                params = [re.findall(r"^\s+parameter\s+(?:int unsigned\s+)?(\w+)", t, re.M) for t in texts]
                self.assertEqual(params[1], params[0] + ["INTEL_DEVICE_FAMILY", "INTEL_RAM_BLOCK_TYPE"])

    def test_asic_sync_backend_matches_portable_and_stays_exclusive(self):
        portable = (ROOT / "src/common/rtl/n2a_sync_ram.sv").read_text()
        asic = (ROOT / SYNC_ASIC).read_text()
        self.assertEqual(re.findall(r"^module\s+(\w+)", asic, re.M), ["n2a_sync_ram"])
        self.assertEqual(asic.count("lint_off DECLFILENAME"), 1)
        self.assertEqual(len(re.findall(r"lint_off (?!DECLFILENAME|PINMISSING)", asic)), 0)
        self.assertNotIn("`ifdef", asic)
        self.assertNotIn("`ifndef", asic)
        self.assertNotIn("altsyncram", asic)
        self.assertNotRegex(_code_text(asic), r"(?i)openram")
        self.assertEqual(_module_ports(portable), _module_ports(asic))
        params = [re.findall(r"^\s+parameter\s+(?:int unsigned\s+)?(\w+)", source, re.M)
                  for source in (portable, asic)]
        self.assertEqual(params[0], params[1])
        self.assertEqual(params[0], ["DATA_WIDTH", "DEPTH", "ADDR_WIDTH"])
        for label in ("g_invalid_data_width", "g_invalid_depth", "g_invalid_addr_width"):
            self.assertEqual(_fatal_literal_for_label(portable, label),
                             _fatal_literal_for_label(asic, label))
        self.assertIn("`N2A_MEM_READ(read_data_o, memory, clk_i, implementation_address)", asic)
        self.assertIn("`N2A_MEM_WRITE(memory, clk_i, write_enable_i, implementation_address,", asic)
        self.assertEqual(_sync_backends_listed([SYNC_ASIC]), [SYNC_ASIC])
        for extra in SYNC_BACKENDS[:2]:
            with self.subTest(extra=extra), self.assertRaises(AssertionError):
                _sync_backends_listed([SYNC_ASIC, extra])

    def test_rom_backends_share_image_selector_parameters(self):
        portable = (ROOT / "src/common/rtl/n2a_rom_portable.sv").read_text()
        intel = (ROOT / ROM_INTEL).read_text()
        for text in (portable, intel):
            self.assertIn("parameter INIT_FILE = ", text)
            self.assertIn('parameter INIT_PLUSARG_FORMAT = ""', text)
            self.assertIn('localparam bit PLUSARG_INIT = (INIT_PLUSARG_FORMAT != "")', text)
        # Portable: plusarg branch or fixed file, both through the canonical macros.
        self.assertIn("`N2A_MEM_INIT_PLUSARG(memory, INIT_PLUSARG_FORMAT", portable)
        self.assertIn("`N2A_MEM_INIT_FILE(memory, INIT_FILE)", portable)
        # Intel: the plusarg selector is rejected at elaboration, never read.
        self.assertIn("`N2A_ASSERT_PARAM(g_plusarg_on_vendor_rom, !PLUSARG_INIT", intel)
        self.assertNotIn("plusargs", intel.replace("Plusargs do not", ""))
        self.assertNotIn("$readmemh", intel)

    def test_held_composition_is_backend_neutral(self):
        text = (ROOT / HELD).read_text()
        self.assertEqual(re.findall(r"^module\s+(\w+)", text, re.M), ["n2a_sync_ram_held"])
        self.assertIn("n2a_sync_ram #(", text)
        self.assertNotIn("altsyncram", text)
        self.assertNotIn("lint_off", text)
        self.assertNotIn("N2A_MEM_", text)  # storage belongs to the inner contract
        self.assertIn("`N2A_DFF(read_enable_q, read_enable_i, clk_i)", text)
        self.assertIn("`N2A_DFF_EN(held_read_data, raw_read_data, clk_i, read_enable_q)", text)
        self.assertIn("assign read_data_o = read_enable_q ? raw_read_data : held_read_data;", text)

    def test_intel_backends_request_exact_vendor_parameters(self):
        for name, expected in EXPECTED_PARAMETERS.items():
            with self.subTest(file=name):
                text = (ROOT / name).read_text()
                self.assertEqual(_instance_parameters(text), expected)
                for value in FORBIDDEN_VENDOR_VALUES[name]:
                    self.assertNotIn(f'"{value}"', text, value)
                self.assertIn('parameter INTEL_DEVICE_FAMILY = "MAX 10"', text)
                self.assertIn('parameter INTEL_RAM_BLOCK_TYPE = "M9K"', text)

    def test_intel_backends_connect_exact_pins(self):
        for name, expected in EXPECTED_PINS.items():
            with self.subTest(file=name):
                pins = _instance_pins((ROOT / name).read_text())
                self.assertEqual(pins, expected)
                # Pins absent from the mode stay unconnected (Quartus reports a
                # tied-but-inapplicable input as 287013 "never used").
                self.assertFalse(set(pins) - ALL_VENDOR_PINS, sorted(set(pins) - ALL_VENDOR_PINS))
                self.assertNotIn("eccstatus", pins)
                if name == TDP_INTEL:
                    # Port B writes: its data pin is functional, so eccstatus
                    # is the only unconnected pin.
                    self.assertEqual(set(ALL_VENDOR_PINS) - set(pins), {"eccstatus"})
                else:
                    self.assertNotIn("data_b", pins)

    def test_mutations_of_a_backend_are_detected(self):
        """The exact-parameter and exact-pin checks above fail on wrong-clock,
        wrong-tie and mixed-RDW mutations of the current files."""
        cases = {
            "src/common/rtl/n2a_sdp_ram_dc_intel.sv": (
                (".clock1(read_clk_i)", ".clock1(write_clk_i)"),
                ('.read_during_write_mode_mixed_ports("DONT_CARE")', '.read_during_write_mode_mixed_ports("OLD_DATA")'),
                ('.address_reg_b("CLOCK1")', '.address_reg_b("CLOCK0")'),
                (".aclr1(1'b0)", ".aclr1(1'b1)"),
            ),
            "src/common/rtl/n2a_sdp_ram_intel.sv": (
                ('.read_during_write_mode_mixed_ports("OLD_DATA")', '.read_during_write_mode_mixed_ports("DONT_CARE")'),
                ('.rdcontrol_reg_b("CLOCK0")', '.rdcontrol_reg_b("CLOCK1")'),
                (".clocken0(1'b1)", ".clocken0(1'b0)"),
            ),
            "src/common/rtl/n2a_sync_ram_intel.sv": (
                ('.read_during_write_mode_port_a("OLD_DATA")', '.read_during_write_mode_port_a("NEW_DATA_NO_NBE_READ")'),
                (".addressstall_a(1'b0)", ".addressstall_a(1'b1)"),
                (".clock0(clk_i)", ".clock0(clock1)"),
            ),
            ROM_INTEL: (
                ('.init_file_layout("PORT_A")', '.init_file_layout("UNUSED")'),
                (".init_file(INIT_FILE)", '.init_file("UNUSED")'),
                (".rden_a(1'b1)", ".rden_a(1'b0)"),
            ),
            TDP_INTEL: (
                ('.read_during_write_mode_port_b("OLD_DATA")', '.read_during_write_mode_port_b("NEW_DATA_NO_NBE_READ")'),
                ('.read_during_write_mode_port_a("OLD_DATA")', '.read_during_write_mode_port_a("NEW_DATA_NO_NBE_READ")'),
                ('.indata_reg_b("CLOCK0")', '.indata_reg_b("CLOCK1")'),
                ('.wrcontrol_wraddress_reg_b("CLOCK0")', '.wrcontrol_wraddress_reg_b("CLOCK1")'),
                (".wren_b(b_write_enable_i)", ".wren_b(1'b0)"),
                (".data_b(b_write_data_i)", ".data_b(a_write_data_i)"),
            ),
        }
        for name, mutations in cases.items():
            original = (ROOT / name).read_text()
            for before, after in mutations:
                with self.subTest(file=name, mutation=after):
                    self.assertIn(before, original)
                    mutated = original.replace(before, after)
                    parameters_ok = _instance_parameters(mutated) == EXPECTED_PARAMETERS[name]
                    pins_ok = _instance_pins(mutated) == EXPECTED_PINS[name]
                    self.assertFalse(parameters_ok and pins_ok, "mutation not detected")

    def test_no_comment_parses_as_vendor_synthesis_directive(self):
        # Quartus treats a comment whose first word is synthesis/synopsys/altera/
        # pragma/translate_* as a directive (Warning 10335 for unknown attributes).
        directive = re.compile(r"//\s*(synthesis|synopsys|altera|pragma|translate_\w*)\b", re.I)
        for name in [f for pair in PAIRS for f in pair[:2]] + [STUB, HELD, SYNC_ASIC]:
            with self.subTest(file=name):
                for number, line in enumerate((ROOT / name).read_text().splitlines(), 1):
                    self.assertIsNone(directive.search(line), f"{name}:{number}: {line.strip()}")

    def test_stub_is_dv_only_and_rejects_other_shapes(self):
        text = (ROOT / STUB).read_text()
        self.assertEqual(re.findall(r"^module\s+(\w+)", text, re.M), ["altsyncram"])
        for message in STUB_MESSAGES:
            self.assertIn(message, text)
        # Every stub parameter that a backend sets is checked by some rule.
        stub_parameters = set(re.findall(r"^\s+parameter\s+\w+\s+(\w+)\s*=", text, re.M))
        checks = text[text.index("localparam bit SINGLE_PORT"):text.index("logic [width_a-1:0] memory")]
        for parameter in stub_parameters - {"lpm_type", "width_eccstatus"}:
            self.assertIn(parameter, checks, f"stub does not check {parameter}")

    def test_rom_fixture_images_are_tracked_and_exact(self):
        """The repository ignores *.hex globally; the two committed ROM images
        are force-added exceptions and must stay tracked, byte-exact and
        equal to the generator so the ROM targets have a reproducible input."""
        import subprocess
        import sys
        sys.path.insert(0, str(ROOT / "tools/build"))
        import rom_image
        images = {"rom_16x8.hex": (8, 16), "rom_4096x32.hex": (32, 4096)}
        negative_images = {"rom_invalid_depth_3x8.hex", "rom_invalid_data_width_16x1.hex"}
        tracked = subprocess.run(
            ["git", "ls-files", "--", "src/common/dv/memory/rom_images"],
            cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
        self.assertEqual(sorted(tracked), sorted(f"src/common/dv/memory/rom_images/{n}"
                                                 for n in set(images) | negative_images))
        for name, (width, depth) in images.items():
            with self.subTest(image=name):
                path = ROOT / "src/common/dv/memory/rom_images" / name
                text = rom_image.read_text_exact(path)
                self.assertEqual(text, rom_image.format_hex_text(rom_image.fixture_image(width, depth)))
                rom_image.parse_hex_text(text, width, depth)

    def test_rom_targets_declare_their_images_as_runtime_inputs(self):
        targets = json.loads((ROOT / "cfg/targets.json").read_text())["targets"]
        expected = {
            "common_rom_16x8": ["src/common/dv/memory/rom_images/rom_16x8.hex"],
            "common_rom_intel_stub": ["src/common/dv/memory/rom_images/rom_16x8.hex"],
            "common_rom_4096x32": ["src/common/dv/memory/rom_images/rom_4096x32.hex"],
        }
        for name, inputs in expected.items():
            self.assertEqual(targets[name].get("runtime_inputs"), inputs, name)
            fixture = [s for s in targets[name]["sources"] if s.endswith("_fixture.sv")][0]
            self.assertIn(f'.INIT_FILE("{Path(inputs[0]).name}")', (ROOT / fixture).read_text())
        others = {n for n, t in targets.items() if t.get("runtime_inputs")} - set(expected)
        self.assertEqual(others, set())


class NegativeFixtureTests(unittest.TestCase):
    """Every common memory native negative target has an exact diagnostic
    oracle, and its fixture is shaped so that only the intended parameter
    assertion can fire: no mangled declarations, an explicit DATA_WIDTH
    matching the connected data ports, and a ROM image of exactly the
    clamped implementation geometry. A nonzero exit from a syntax error or
    a lint/load diagnostic is never a negative pass."""

    ORACLES = json.loads((ROOT / "src/common/dv/memory/negative_oracles.json").read_text())

    def _negative_targets(self):
        targets = json.loads((ROOT / "cfg/targets.json").read_text())["targets"]
        return {name: target for name, target in targets.items()
                if target["kind"] == "native"
                and any(s.startswith("src/common/dv/memory/") for s in target["sources"])}

    def test_every_negative_target_has_an_exact_fatal_identity(self):
        negatives = self._negative_targets()
        oracles = {k: v for k, v in self.ORACLES.items() if not k.startswith("_")}
        self.assertEqual(set(oracles), set(negatives))
        for name, target in negatives.items():
            with self.subTest(target=name):
                texts = {s: (ROOT / s).read_text() for s in target["sources"]}
                fixture = [s for s in texts if s.endswith("_fixture.sv")]
                self.assertEqual(len(fixture), 1, target["sources"])
                by_base = {Path(s).name: t for s, t in texts.items()}
                oracle = oracles[name]
                self.assertEqual(set(oracle), {"any_of", "forbid"})
                self.assertGreaterEqual(len(oracle["any_of"]), 1)
                for identity in oracle["any_of"]:
                    self.assertEqual(set(identity), {"rtl", "scope", "message"})
                    # The fatal belongs to a listed RTL/stub source, never the fixture.
                    self.assertIn(identity["rtl"], by_base, f"{identity['rtl']} not a source of {name}")
                    self.assertNotEqual(identity["rtl"], Path(fixture[0]).name)
                    rtl_text = by_base[identity["rtl"]]
                    # Exact scope as Verilator 5 prints a native $fatal hierarchy:
                    # <fixture top>.dut[.<inner instance>].<generate label>, no TOP. prefix.
                    prefix = f"{target['top']}.dut."
                    self.assertFalse(identity["scope"].startswith("TOP."), identity["scope"])
                    self.assertTrue(identity["scope"].startswith(prefix), identity["scope"])
                    label = identity["scope"].rsplit(".", 1)[1]
                    # The message must be the complete decoded $fatal literal bound to
                    # exactly this label, never a substring or prefix of it (an oracle
                    # message that omits a suffix must fail).
                    self.assertEqual(identity["message"], _fatal_literal_for_label(rtl_text, label),
                                     f"message for {label} in {identity['rtl']} is not the exact literal")
                    # Inner instances are declared by the enclosing RTL (the held
                    # wrapper instantiates u_ram), so look across all RTL/stub sources.
                    inner = identity["scope"][len(prefix):].split(".")[:-1]
                    for instance in inner:
                        self.assertTrue(any(f") {instance} (" in t for s, t in texts.items() if s != fixture[0]),
                                        f"instance {instance} not declared in RTL sources of {name}")
                    self.assertNotIn(identity["message"], texts[fixture[0]])
                self.assertIn(oracle["forbid"], texts[fixture[0]])
                # Only one shape of a fixture may trip: the label set per identity is unique.
                self.assertEqual(len({i["scope"] for i in oracle["any_of"]}), len(oracle["any_of"]))

    def test_stub_rom_branch_drives_memory_in_both_image_arms(self):
        """The stub's ROM branch has an image arm (g_rom_image, $readmemh
        verbatim) and a rejected no-image arm (g_rom_no_image) that only keeps
        `memory` driven so --Wall UNDRIVEN cannot pre-empt the existing
        g_rom_without_image rejection. The rejection rule and its literal are
        fixed."""
        text = (ROOT / STUB).read_text()
        rom = re.search(r"if \(ROM\) begin : g_rom_contents(.*?)end else begin : g_ram_port_a", text, re.S)[1]
        image = re.search(r'if \(\(init_file != "UNUSED"\) && \(init_file != ""\)\) begin : g_rom_image(.*?)\n      end else begin : g_rom_no_image', rom, re.S)
        self.assertIsNotNone(image)
        self.assertIn("$readmemh(init_file, memory);", image[1])
        no_image = re.search(r"begin : g_rom_no_image(.*?)\n      end\n", rom, re.S)
        self.assertIsNotNone(no_image)
        self.assertRegex(no_image[1], r"memory\[n2a_i\]\s*=\s*'0;")
        self.assertNotIn("$readmemh", no_image[1])
        self.assertIn("not a ROM zero-fill policy", no_image[1])
        self.assertNotIn("lint_off UNDRIVEN", text)
        self.assertEqual(_fatal_literal_for_label(text, "g_rom_without_image"),
                         "altsyncram stub requires a non-empty init_file in ROM mode")

    def test_fatal_literal_guard_rejects_truncated_message_and_wrong_label(self):
        """Adverse: a truncated (prefix) message or a message bound to another
        label must not be accepted as an identity; a substring check would let a
        missing literal suffix through."""
        stub = (ROOT / STUB).read_text()
        full = _fatal_literal_for_label(stub, "g_dual_clock_rdw")
        self.assertEqual(full, "altsyncram stub requires mixed-port DONT_CARE in dual-clock DUAL_PORT mode (collision-undefined)")
        truncated = full.rsplit(" (", 1)[0]
        self.assertIn(truncated, stub)  # the old substring check would have passed this
        self.assertNotEqual(truncated, full)
        self.assertNotEqual(_fatal_literal_for_label(stub, "g_clock_enable_a"), full)
        self.assertIsNone(_fatal_literal_for_label(stub, "g_no_such_label"))
        rom = (ROOT / "src/common/rtl/n2a_rom_portable.sv").read_text()
        self.assertEqual(_fatal_literal_for_label(rom, "g_init_plusarg"),
                         "n2a_rom: the image plusarg named by INIT_PLUSARG_FORMAT is required")
        self.assertEqual(_fatal_literal_for_label(rom, "g_invalid_depth"),
                         "n2a_rom DEPTH must be a power of two and at least 2")
        held = (ROOT / HELD).read_text()
        self.assertEqual(_fatal_literal_for_label(held, "g_invalid_depth"),
                         "n2a_sync_ram_held DEPTH must be a power of two and at least 2")

    def test_negative_fixtures_are_well_formed(self):
        mangled = re.compile(r"\[\d+ \w|0\]:")
        for path in sorted((ROOT / "src/common/dv/memory").glob("*_fixture.sv")):
            text = path.read_text()
            with self.subTest(fixture=path.name):
                self.assertIsNone(mangled.search(text), "mangled declaration or message")
                instance = re.search(r"\n\s+(n2a_\w+|altsyncram)\s*#\((.*?)\)\s*(?:dut|u_\w+)\s*\(", text, re.S)
                self.assertIsNotNone(instance, "no parameterized instance")
                module, params = instance[1], instance[2]
                if module.startswith("n2a_"):
                    # Connected data ports must match an explicit DATA_WIDTH so
                    # lint cannot preempt the parameter assertion.
                    width = re.search(r"\.DATA_WIDTH\((\d+)\)", params)
                    self.assertIsNotNone(width, "DATA_WIDTH must be explicit")
                    declared = int(width[1]) or 1
                    # Internal nets of a negative fixture or module ports of a
                    # geometry fixture; scalar declarations are one bit wide.
                    # The true-dual-port ports carry an a_/b_ port prefix.
                    data_ports = re.findall(r"logic\s+\[(\d+):0\]\s+(?:[ab]_)?(?:write_data|read_data)(?:_i|_o)?\b", text)
                    data_ports += ["0"] * len(re.findall(r"logic\s+(?:[ab]_)?(?:write_data|read_data)(?:_i|_o)?\s*[;,]", text))
                    self.assertTrue(data_ports, "no data port declaration found")
                    for msb in data_ports:
                        self.assertEqual(int(msb) + 1, declared, f"data port width vs DATA_WIDTH({declared})")

    STUB_OUTPUTS = ("q_a", "q_b", "eccstatus")

    @staticmethod
    def _fallback_display_arguments(text: str) -> list[str]:
        """Argument expressions of the fixture's fallback `$display`, parsed
        after removing comments and string literals so a name inside the
        format string or a comment can never count as a read."""
        stripped = re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S)
        stripped = re.sub(r'"(?:[^"\\]|\\.)*"', '""', stripped)
        calls = re.findall(r"\$display\s*\((.*?)\)\s*;", stripped, re.S)
        assert len(calls) == 1, f"expected one fallback $display, found {len(calls)}"
        return [arg.strip() for arg in calls[0].split(",")[1:]]

    def test_stub_probe_fixtures_consume_every_stub_output(self):
        """Focused structural guard for the seven altsyncram stub-shape probes
        (not general SystemVerilog liveness): each connects all three stub
        outputs q_a, q_b and eccstatus, and each must pass exactly those
        three as arguments of its fallback `$display`, so --Wall's fatal
        UNUSEDSIGNAL cannot pre-empt the stub rule under test (an unread
        eccstatus would abort the run)."""
        fixtures = sorted((ROOT / "src/common/dv/memory").glob("n2a_altsyncram_stub_reject_*_fixture.sv"))
        self.assertEqual(len(fixtures), 7)
        for path in fixtures:
            with self.subTest(fixture=path.name):
                text = path.read_text()
                for output in self.STUB_OUTPUTS:
                    self.assertIn(f".{output}({output})", text, f"{output} not connected")
                self.assertEqual(self._fallback_display_arguments(text), list(self.STUB_OUTPUTS))

    def test_stub_probe_guard_rejects_missing_display_argument(self):
        """Adverse: removing only the eccstatus argument while keeping it in the
        format string (the exact shape of the NC defect) must fail the guard."""
        text = (ROOT / "src/common/dv/memory/n2a_altsyncram_stub_reject_power_up_fixture.sv").read_text()
        self.assertEqual(self._fallback_display_arguments(text), list(self.STUB_OUTPUTS))
        mutated = text.replace(", q_a, q_b, eccstatus);", ", q_a, q_b);")
        self.assertNotEqual(mutated, text)
        self.assertIn("eccstatus=%0h", mutated)  # still named in the format string
        self.assertNotEqual(self._fallback_display_arguments(mutated), list(self.STUB_OUTPUTS))
        commented = text.replace(", q_a, q_b, eccstatus);", ", q_a, q_b); // eccstatus")
        self.assertNotEqual(self._fallback_display_arguments(commented), list(self.STUB_OUTPUTS))

    def test_rom_negative_images_match_clamped_geometry(self):
        sys_path = str(ROOT / "tools/build")
        import sys
        sys.path.insert(0, sys_path)
        import rom_image
        cases = {
            "n2a_rom_invalid_depth_fixture.sv": ("rom_invalid_depth_3x8.hex", 8, 3),
            "n2a_rom_invalid_data_width_fixture.sv": ("rom_invalid_data_width_16x1.hex", 1, 16),
        }
        for fixture, (image, width, depth) in cases.items():
            with self.subTest(fixture=fixture):
                text = (ROOT / "src/common/dv/memory" / fixture).read_text()
                self.assertIn(f'.INIT_FILE("src/common/dv/memory/rom_images/{image}")', text)
                lines = rom_image.read_text_exact(ROOT / "src/common/dv/memory/rom_images" / image).splitlines()
                self.assertEqual(len(lines), depth)
                digits = (width + 3) // 4
                self.assertTrue(all(len(l) == digits and int(l, 16) < (1 << width) for l in lines), lines)


def _orfs_design_sources():
    """(include, platforms of its configs, listed repository sources) for every
    ORFS shared design include; sources are the $(N2A_ROOT)/... entries."""
    for include in sorted(ROOT.glob(ORFS_DESIGN_INCLUDES)):
        design = include.stem
        platforms = sorted(p.parent.parent.name for p in include.parent.glob(f"*/{design}/config.mk"))
        sources = re.findall(r"\$\(N2A_ROOT\)/(\S+\.s?v)", include.read_text())
        yield include.relative_to(ROOT).as_posix(), platforms, sources


def _check_ihp_selection(sources, *, ihp_design=False, verilator=False):
    """At most one backend per contract; an IHP backend only in an IHP-only
    design include or beside its DV macro model in Verilator; DV models never
    in an ORFS list."""
    listed = set(sources)
    for module, files in CONTRACT_BACKENDS.items():
        chosen = [f for f in files if f in listed]
        assert len(chosen) <= 1, f"{module}: more than one backend listed: {chosen}"
    for backend, (_, model, _) in IHP_BACKENDS.items():
        if backend not in listed:
            continue
        if verilator:
            assert model in listed, f"{backend} without its DV macro model {model}"
        else:
            assert ihp_design, f"{backend} listed by a non-IHP design include"
    if not verilator:
        assert not any("/dv/" in s for s in listed), "DV source in an ORFS design include"


class IhpBackendTests(unittest.TestCase):
    def test_ihp_backends_match_portable_twins(self):
        for backend, (portable, _, cell) in IHP_BACKENDS.items():
            with self.subTest(backend=backend):
                text = (ROOT / backend).read_text()
                twin = (ROOT / portable).read_text()
                self.assertEqual(re.findall(r"^module\s+(\w+)", text, re.M),
                                 re.findall(r"^module\s+(\w+)", twin, re.M))
                for module in re.findall(r"^module\s+(\w+)", twin, re.M):
                    body = lambda t: t.split(f"module {module} ", 1)[1].split(");", 1)[0]
                    self.assertEqual(_module_ports(body(twin)), _module_ports(body(text)), module)
                self.assertEqual(text.count("lint_off DECLFILENAME"), 1)
                self.assertEqual(len(re.findall(r"lint_off (?!DECLFILENAME)", text)), 0)
                self.assertNotIn("`ifdef", text)
                self.assertNotIn("`ifndef", text)
                self.assertNotIn("altsyncram", text)
                code = _code_text(text)
                self.assertIn(f"{cell} u_sram (", code)
                # Datasheet ties: DLY high, BIST off; full-word masks, except
                # the write-through backend's byte geometry, whose mask
                # selects the addressed byte lane of a full-word row.
                for pin, value in (("A_DLY", "1'b1"), ("A_BIST_EN", "1'b0")):
                    self.assertRegex(code, rf"\.{pin}\s*\({re.escape(value)}\)")
                if backend == SYNC_WT_IHP:
                    self.assertRegex(code, r"\.A_BM\s*\(macro_mask\)")
                    self.assertIn("assign macro_mask = {MACRO_DATA_WIDTH{1'b1}};", code)
                    self.assertIn("assign macro_mask = lane ? {{WORD_WIDTH{1'b1}}, {WORD_WIDTH{1'b0}}}", code)
                else:
                    self.assertRegex(code, r"\.A_BM\s*\(\{MACRO_DATA_WIDTH\{1'b1\}\}\)")

    def test_sdp_ihp_separates_ports_by_clock_edge(self):
        code = _code_text((ROOT / SDP_IHP).read_text())
        self.assertIn("assign read_clock = !clk_i;", code)
        for pin, value in (("A_CLK", "clk_i"), ("A_REN", "1'b0"), ("B_CLK", "read_clock"),
                           ("B_WEN", "1'b0"), ("B_REN", "1'b1"), ("B_DLY", "1'b1"),
                           ("B_BIST_EN", "1'b0")):
            self.assertRegex(code, rf"\.{pin}\s*\({re.escape(value)}\)")
        self.assertIn("`N2A_DFF_EN(read_data_o, DATA_WIDTH'(selected_read_data), clk_i, read_enable_i)", code)

    def test_sync_wt_ihp_uses_native_write_through(self):
        code = _code_text((ROOT / SYNC_WT_IHP).read_text())
        for pin, value in (("A_CLK", "clk_i"), ("A_REN", "1'b1"), ("A_WEN", "write_enable_i")):
            self.assertRegex(code, rf"\.{pin}\s*\({re.escape(value)}\)")

    def test_orfs_design_includes_select_backends_by_platform(self):
        designs = list(_orfs_design_sources())
        self.assertTrue(any(name.endswith("/hack_chip.mk") for name, _, _ in designs))
        for name, platforms, sources in designs:
            with self.subTest(include=name):
                self.assertTrue(platforms, f"{name} has no platform config")
                for source in sources:
                    _repo_source(source)
                _check_ihp_selection(sources, ihp_design=platforms == ["ihp-sg13g2"])

    def test_verilator_targets_list_ihp_backends_with_their_models(self):
        seen = 0
        for registry, targets in _registries():
            for name, target in targets.items():
                with self.subTest(registry=registry, target=name):
                    _check_ihp_selection(target["sources"], verilator=True)
                    seen += bool(set(IHP_BACKENDS) & set(target["sources"]))
        self.assertGreaterEqual(seen, 3)

    def test_ihp_selection_guard_rejects_bad_lists(self):
        model = IHP_BACKENDS[SDP_IHP][1]
        _check_ihp_selection([SDP_IHP, model], verilator=True)
        _check_ihp_selection([SDP_IHP, SYNC_WT_IHP], ihp_design=True)
        for sources, options in (
                ([SDP_IHP], {"verilator": True}),
                ([SDP_IHP], {"ihp_design": False}),
                ([SDP_IHP, SDP_PORTABLE], {"ihp_design": True}),
                ([SYNC_WT, SYNC_WT_IHP], {"ihp_design": True}),
                ([SDP_IHP, model], {"ihp_design": True})):
            with self.subTest(sources=sources, options=options), self.assertRaises(AssertionError):
                _check_ihp_selection(sources, **options)
        with self.assertRaises(AssertionError):
            _check_quartus_selection([SDP_IHP])


class BackendSelectionTests(unittest.TestCase):
    def test_verilator_targets_select_one_backend_and_stub_only_with_intel(self):
        intel_files = {intel for _, intel, _ in PAIRS}
        seen_intel_targets = 0
        seen_stub_negatives = 0
        for registry, targets in _registries():
            for name, target in targets.items():
                sources = set(target["sources"])
                with self.subTest(registry=registry, target=name):
                    for portable, intel, _ in PAIRS:
                        self.assertFalse({portable, intel} <= sources, "both backends listed")
                    _sync_backends_listed(sources)
                    if sources & intel_files:
                        seen_intel_targets += 1
                        self.assertIn(STUB, sources, "Intel backend needs the DV port stub")
                        self.assertTrue(name.endswith("_intel_stub"), name)
                    elif name.startswith("common_altsyncram_stub_reject_"):
                        # Adverse stub probes: the stub and one fixture, no product RTL.
                        seen_stub_negatives += 1
                        self.assertEqual(target["kind"], "native")
                        self.assertIn(STUB, sources)
                        self.assertFalse(any(s.startswith("src/common/rtl/") for s in sources))
                    else:
                        self.assertNotIn(STUB, sources)
        self.assertGreaterEqual(seen_intel_targets, 5)
        self.assertGreaterEqual(seen_stub_negatives, 7)

    def test_quartus_source_lists_never_carry_dv_stub_or_both_backends(self):
        configs = list(_quartus_configs())
        self.assertGreaterEqual(len(configs), 2)
        names = [name for name, _ in configs]
        self.assertFalse(any("/dv/" in p for _, sources in configs for p in sources))
        self.assertIn("src/nand2linux/fpga/n2l_de2_115.qsf", names)
        registries = dict(_registries())
        self.assertIn("n2l_loader_smoke", registries["src/nand2linux/cfg/targets.json"])
        for name, sources in configs:
            with self.subTest(config=name):
                _check_quartus_selection(sources)

    def test_quartus_selection_guard_rejects_portable_both_and_neither(self):
        """The single Linux implementation's checked-in QSF list is the guard's positive
        case; each pair with a consumer present must fail when its selection is
        portable, both, or absent, and a list may not carry a backend nobody
        instantiates."""
        board = _qsf_sources(ROOT / "src/nand2linux/fpga/n2l_de2_115.qsf")
        _check_quartus_selection(board)
        cases = {}
        for portable, intel, module in PAIRS:
            if intel not in board:
                continue
            cases[f"{module}: portable instead of Intel"] = [portable if s == intel else s for s in board]
            cases[f"{module}: both backends"] = board + [portable]
            cases[f"{module}: neither backend"] = [s for s in board if s != intel]
        self.assertGreaterEqual(len(cases), 9, "the board list must consume at least three backend pairs")
        # The board consumes all five pairs, so "listed without a consumer" is produced by
        # dropping the ROM consumer while its Intel backend stays listed.
        self.assertIn("src/nand2linux/rtl/other/n2l_boot_rom.sv", board)
        cases["unconsumed Intel backend listed"] = [s for s in board if not s.endswith("/n2l_boot_rom.sv")]
        cases["DV stub listed"] = board + [STUB]
        cases["DV-tree product file listed"] = board + ["src/nand2linux/dv/memory/n2l_sdram_model.sv"]
        cases["missing source listed"] = board + ["src/nand2linux/rtl/other/does_not_exist.sv"]
        cases["absolute path listed"] = board + [str(ROOT / "src/nand2linux/rtl/ls/n2l_cache_array.sv")]
        cases["parent-escape path listed"] = board + ["src/nand2linux/rtl/ls/../ls/n2l_cache_array.sv"]
        cases["unnormalized ./ path listed"] = board + ["./src/nand2linux/rtl/ls/n2l_cache_array.sv"]
        for case, sources in cases.items():
            with self.subTest(case=case), self.assertRaises(AssertionError):
                _check_quartus_selection(sources)

    def test_consumer_detection_ignores_comments_and_strings(self):
        """Only code counts as an instantiation: block-commented, line-commented
        and quoted fake instances are not consumers; a real one is."""
        real = "module m;\n  n2a_sdp_ram #(.DATA_WIDTH(8), .DEPTH(16)) u_ram (.clk_i(clk));\nendmodule\n"
        fakes = {
            "block comment": "module m;\n/* n2a_sdp_ram #(.DATA_WIDTH(8)) u_ram (); */\nendmodule\n",
            "line comment": "module m;\n// n2a_sdp_ram u_ram ();\nendmodule\n",
            "string literal": 'module m;\n  initial $display("n2a_sdp_ram u_ram (");\nendmodule\n',
            "multi-line block comment": "module m;\n/*\n  n2a_sdp_ram #(\n    .DATA_WIDTH(8)) u_ram (\n*/\nendmodule\n",
            "name prefix only": "module m;\n  n2a_sdp_ram_dc #(.DATA_WIDTH(8)) u_ram ();\nendmodule\n",
        }
        # A `/*` or `//` inside a string must not swallow the real instance after it.
        real_after_string = 'module m;\n  initial $display("/* not a comment");\n  n2a_sdp_ram #(.DATA_WIDTH(8)) u_ram (.clk_i(clk));\nendmodule\n'
        real_after_slashes = 'module m;\n  initial $display("// not a comment");\n  n2a_sdp_ram #(.DATA_WIDTH(8)) u_ram (.clk_i(clk));\nendmodule\n'
        # The listed path must exist (guard), so name a real product file and
        # substitute its text through the reader hook.
        listed = ["src/nand2linux/rtl/ls/n2l_cache_array.sv"]
        self.assertTrue(_consumers_present(listed, "n2a_sdp_ram", read=lambda s: real))
        for case, text in fakes.items():
            with self.subTest(case=case):
                self.assertFalse(_consumers_present(listed, "n2a_sdp_ram", read=lambda s, t=text: t))
        for text in (real_after_string, real_after_slashes):
            self.assertTrue(_consumers_present(listed, "n2a_sdp_ram", read=lambda s, t=text: t))
        for bad in ("src/nand2linux/rtl/ls/missing.sv", str(ROOT / listed[0]), "src/nand2linux/rtl/ls/../ls/n2l_cache_array.sv"):
            with self.subTest(path=bad), self.assertRaises(AssertionError):
                _consumers_present([bad], "n2a_sdp_ram", read=lambda s: real)

    def test_rom_intel_selection_requires_staged_mif(self):
        """A Quartus configuration that lists the Intel ROM must name a staged
        .mif for every ROM image, never a .hex (the staging tool owns the
        conversion and its equivalence record)."""
        # A hand-maintained QSF cannot carry the staging record itself; its ROM
        # selection is owned by an explicit JSON staging owner that names it.
        QSF_OWNERS = {"src/nand2linux/fpga/n2l_de2_115.qsf": "src/nand2linux/cfg/de2_115.json"}
        for name, sources in _quartus_configs():
            if ROM_INTEL in set(sources):
                owner_name = QSF_OWNERS.get(name, name) if name.endswith(".qsf") else name
                self.assertTrue(owner_name.endswith(".json"),
                                f"{name}: Intel ROM listed by a QSF without a JSON staging owner")
                config = json.loads((ROOT / owner_name).read_text())
                if name.endswith(".qsf"):
                    self.assertEqual(config.get("qsf"), name, f"{owner_name} does not bind {name}")
                images = config.get("rom_images", {})
                self.assertTrue(images, f"{name}: Intel ROM listed without rom_images staging entries")
                for instance, image in images.items():
                    self.assertTrue(str(image.get("mif", "")).endswith(".mif"), instance)
                    self.assertTrue(str(image.get("hex", "")).endswith(".hex"), instance)

    def test_common_registry_exposes_contract_targets(self):
        targets = json.loads((ROOT / "cfg/targets.json").read_text())["targets"]
        for name in ("common_sdp_ram", "common_sdp_ram_16384x8", "common_sdp_ram_512x141",
                     "common_sdp_ram_intel_stub", "common_sync_ram_intel_stub",
                     "common_sync_ram_asic",
                     "common_sync_ram_512x141", "common_sync_ram_16384x8",
                     "common_sdp_ram_invalid_depth", "common_sdp_ram_invalid_data_width",
                     "common_sdp_ram_invalid_addr_width",
                     "common_sdp_ram_dc_aligned", "common_sdp_ram_dc_half", "common_sdp_ram_dc_fast",
                     "common_sdp_ram_dc_offset", "common_sdp_ram_dc_1024x8", "common_sdp_ram_dc_intel_stub",
                     "common_sdp_ram_dc_invalid_depth", "common_sdp_ram_dc_invalid_data_width",
                     "common_sdp_ram_dc_invalid_addr_width",
                     "common_sync_ram_held", "common_sync_ram_held_1024x8", "common_sync_ram_held_intel_stub",
                     "common_sync_ram_held_invalid_depth",
                     "common_rom_16x8", "common_rom_4096x32", "common_rom_intel_stub",
                     "common_rom_invalid_depth", "common_rom_invalid_data_width", "common_rom_missing_plusarg",
                     "common_tdp_ram", "common_tdp_ram_16384x8", "common_tdp_ram_intel_stub",
                     "common_tdp_ram_invalid_depth", "common_tdp_ram_invalid_data_width",
                     "common_tdp_ram_invalid_addr_width",
                     "common_sync_ram_wt", "common_sync_ram_wt_8192x16", "common_sync_ram_wt_ihp",
                     "common_sdp_ram_ihp", "common_sdp_ram_enabled_ihp"):
            self.assertIn(name, targets)
        for name in ("common_sync_ram_wt", "common_sync_ram_wt_8192x16", "common_sync_ram_wt_ihp"):
            self.assertEqual(targets[name]["test_module"], "src.common.dv.memory.test_sync_ram_wt")
            self.assertEqual(targets[name]["testcase"], "sync_ram_wt_contract")
        self.assertEqual(targets["common_sdp_ram_ihp"]["testcase"], "sdp_ram_contract")
        for name in ("common_sdp_ram_enabled", "common_sdp_ram_enabled_intel_stub",
                     "common_sdp_ram_enabled_ihp"):
            self.assertEqual(targets[name]["test_module"], "src.common.dv.memory.test_sdp_ram_enabled")
            self.assertEqual(targets[name]["testcase"], "enabled_sdp_contract")
        for name in ("common_sdp_ram", "common_sdp_ram_16384x8", "common_sdp_ram_512x141",
                     "common_sdp_ram_intel_stub"):
            self.assertEqual(targets[name]["test_module"], "src.common.dv.memory.test_sdp_ram")
            self.assertEqual(targets[name]["testcase"], "sdp_ram_contract")
        self.assertEqual(targets["common_sync_ram_intel_stub"]["test_module"],
                         "src.common.dv.memory.test_sync_ram")
        self.assertEqual(targets["common_sync_ram_asic"]["sources"], [SYNC_ASIC])
        self.assertEqual(targets["common_sync_ram_asic"]["test_module"],
                         "src.common.dv.memory.test_sync_ram")
        self.assertEqual(targets["common_sync_ram_asic"]["testcase"], "sync_ram_contract")
        self.assertNotIn(STUB, targets["common_sync_ram_asic"]["sources"])
        for relationship in ("aligned", "half", "fast", "offset"):
            target = targets[f"common_sdp_ram_dc_{relationship}"]
            self.assertEqual(target["test_module"], "src.common.dv.memory.test_sdp_ram_dc")
            self.assertEqual(target["testcase"], f"sdp_ram_dc_{relationship}")
            self.assertEqual(target["sources"], ["src/common/rtl/n2a_sdp_ram_dc_portable.sv"])
        self.assertEqual(targets["common_sdp_ram_dc_intel_stub"]["testcase"], "sdp_ram_dc_aligned")
        for name in ("common_sync_ram_held", "common_sync_ram_held_1024x8", "common_sync_ram_held_intel_stub"):
            self.assertEqual(targets[name]["testcase"], "sync_ram_held_contract")
            self.assertIn(HELD, targets[name]["sources"])
        for name in ("common_rom_16x8", "common_rom_4096x32", "common_rom_intel_stub"):
            self.assertEqual(targets[name]["testcase"], "rom_contract")
        # The stub ROM target is fed the same hex fixture as the portable one.
        self.assertEqual(targets["common_rom_intel_stub"]["top"], targets["common_rom_16x8"]["top"])
        for name in ("common_tdp_ram", "common_tdp_ram_16384x8", "common_tdp_ram_intel_stub"):
            self.assertEqual(targets[name]["test_module"], "src.common.dv.memory.test_tdp_ram")
            self.assertEqual(targets[name]["testcase"], "tdp_ram_contract")
        self.assertEqual(targets["common_tdp_ram_intel_stub"]["sources"], [STUB, TDP_INTEL])
        for name in ("common_tdp_ram_invalid_depth", "common_tdp_ram_invalid_data_width",
                     "common_tdp_ram_invalid_addr_width"):
            self.assertEqual(targets[name]["kind"], "native")
            self.assertIn("src/common/rtl/n2a_tdp_ram_portable.sv", targets[name]["sources"])


if __name__ == "__main__":
    unittest.main()
