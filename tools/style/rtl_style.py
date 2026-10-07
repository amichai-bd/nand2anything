#!/usr/bin/env python3
"""Lexical SystemVerilog style checker for the nand2anything register-macro style.

The checker is a fast source gate, not a simulator: it classifies every tracked
SystemVerilog file, strips comments and strings, and reports constructs that
the RTL BKM reserves for the canonical macro headers. It never rewrites files
and never waives a product violation silently: every exception is an explicit
inventory entry that the report prints.

File classes:
  macro    canonical macro definitions (src/common/rtl/*.vh): all constructs allowed
  product  synthesizable RTL (src/common/rtl/*.sv, src/<project>/rtl/**)
  dv       verification fixtures and simulation-only tops (src/**/dv/**):
           clocked processes, nonblocking assignments, SYNTHESIS guards and
           raw asserts are allowed; legacy names and net keywords are not
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
SV_SUFFIXES = ('.sv', '.svh', '.vh', '.v')
MACRO_FILES = ('src/common/rtl/macros.vh', 'src/common/rtl/assertion_macros.vh')

# Resolved bidirectional nets are the only legal non-`logic` nets. Each entry is
# a (path, net name) pair owned by the project that documents it. Ordinary
# `wire` is never permitted; only the listed tri/inout nets pass.
RESOLVED_NET_INVENTORY: dict[str, tuple[str, ...]] = {
    # nand2linux: the DE2-115 SDRAM data bus is the only resolved
    # bidirectional net; it is driven by the board pad logic and the SDRAM
    # device (or its pin-level DV model) and must stay a tri net.
    'src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv': ('DRAM_DQ',),
    'src/nand2linux/rtl/other/n2l_soc.sv': ('DRAM_DQ',),
    # The DE2-115 board top (low chip of the board's bus).
    'src/nand2linux/rtl/other/n2l_de2_115.sv': ('DRAM_DQ',),
    'src/nand2linux/dv/memory/n2l_sdram_model.sv': ('dq',),
    # Controller/model compositions: the same real resolved DQ bus.
    # The G3 fixture also holds the probe model instance's own DQ bus.
    'src/nand2linux/dv/memory/n2l_sdram_g3_fixture.sv': ('dram_dq', 'probe_unused_dq'),
    'src/nand2linux/dv/memory/n2l_sdram_board_fixture.sv': ('dram_dq',),
    'src/nand2linux/dv/memory/n2l_boot_dma_soc_fixture.sv': ('dram_dq',),
    'src/nand2linux/dv/memory/n2l_boot_dma_rom_uart_fixture.sv': ('dram_dq',),
    'src/nand2linux/dv/fpga/n2l_loader_fixture.sv': ('dram_dq',),
    'src/nand2playground/dv/dma/n2p_dma_fixture.sv': ('dram_dq',),
    'src/nand2playground/dv/dma/n2p_sdram_board_fixture.sv': ('dram_dq',),
    'src/nand2playground/dv/dma/n2p_sdram_model.sv': ('dq',),
    'src/nand2playground/rtl/sdram/n2p_sdram_ctrl.sv': ('DRAM_DQ',),
    'src/nand2linux/dv/platform/n2l_halt_fixture.sv': ('dram_dq',),
    # The SDRAM command-engine warm-reset fixture leaves the data bus
    # undriven (no burst is issued); the pin keeps its resolved type.
    'src/nand2linux/dv/reset/n2l_sdram_warm_fixture.sv': ('dram_dq',),
    # nand2doom: the same SDRAM data pins on the Doom board tops (DE10-Lite
    # and the DE2-115 low chip) and their pin-level board fixtures.
    'src/nand2doom/rtl/other/n2d_de10_lite.sv': ('DRAM_DQ',),
    'src/nand2doom/dv/fpga/n2d_de10_lite_fixture.sv': ('DRAM_DQ',),
    'src/nand2doom/rtl/other/n2d_de2_115.sv': ('DRAM_DQ',),
    'src/nand2doom/dv/fpga/n2d_de2_115_fixture.sv': ('DRAM_DQ',),
    'src/nand2doom/dv/fpga/n2d_sdram_board_timing.sv': ('dq',),
}

# Every typedef in product RTL belongs in a package (RTL BKM "Types and shared
# constants live in packages"). These module-local typedefs predate the rule;
# the migration issues (#273 nand2linux, #274 the other projects) move them into the project or subsystem
# package and removes the entry. The inventory only shrinks: a typedef that is
# not listed here by file and name fails, and its total is pinned by a test.
TYPEDEF_INVENTORY: dict[str, tuple[str, ...]] = {
    # common
    'src/common/rtl/n2a_jtag_keyboard.sv': ('scan_t', 'phase_t', 'system_t'),
    'src/common/rtl/n2a_ps2_rx.sv': ('state_t',),
    'src/common/rtl/n2a_rv32_regfile.sv': ('register_word_t',),
    'src/common/rtl/n2a_uart_rx.sv': ('state_t', 'protocol_t'),
    'src/common/rtl/n2a_uart_tx.sv': ('state_t', 'protocol_t'),
    # nand2doom
    'src/nand2doom/rtl/core/n2d_csr.sv': ('t_csr_regs',),
    'src/nand2doom/rtl/core/n2d_ctrl.sv': ('t_ctrl_regs',),
    'src/nand2doom/rtl/core/n2d_if.sv': ('t_if_regs', 't_ras_regs', 't_btb_entry'),
    'src/nand2doom/rtl/core/n2d_muldiv.sv': ('t_mul_issue', 't_mul_product', 't_div_state', 't_div_regs'),
    'src/nand2doom/rtl/core/n2d_pmon.sv': ('pmon_regs_t',),
    'src/nand2doom/rtl/core/n2d_rv32i_core_step.sv': ('state_t', 'regs_t'),
    'src/nand2doom/rtl/core/n2d_rv32im_core.sv': ('t_pipe_regs',),
    'src/nand2doom/rtl/ls/n2d_dcache.sv': ('state_t', 'regs_t'),
    'src/nand2doom/rtl/ls/n2d_debug_memory_adapter.sv': ('state_t', 'regs_t'),
    'src/nand2doom/rtl/ls/n2d_icache.sv': ('state_t', 'regs_t'),
    'src/nand2doom/rtl/ls/n2d_sdram_controller.sv': ('state_t', 'regs_t'),
    'src/nand2doom/rtl/other/n2d_debug_device_line_bridge.sv': ('state_t', 'regs_t'),
    'src/nand2doom/rtl/other/n2d_framebuffer_vga.sv': ('cpu_t', 'pipe_t', 'pal_t'),
    'src/nand2doom/rtl/other/n2d_pmon_platform_events.sv': ('track_t',),
    'src/nand2doom/rtl/other/n2d_ps2_keyboard.sv': ('rx_t', 'fifo_t', 'scan_inject_t'),
    'src/nand2doom/rtl/other/n2d_system.sv': ('data_owner_t', 'maint_t', 'debug_owner_t', 'sys_t'),
    'src/nand2doom/rtl/other/n2d_uart_bulk.sv': ('state_t', 'regs_t'),
    'src/nand2doom/rtl/other/n2d_uart_debug_engine.sv': (
        'rx_state_t', 'exec_state_t', 'rx_t', 'busy_t', 'exec_t',
    ),
    'src/nand2doom/rtl/other/n2d_uart_stream.sv': ('rx_state_t', 'x_state_t', 'entry_t', 'regs_t'),
    # nand2linux
    'src/nand2linux/rtl/ls/n2l_boot_dma_dispatch.sv': ('t_route',),
    'src/nand2linux/rtl/ls/n2l_boot_dma_epoch.sv': ('t_state',),
    'src/nand2linux/rtl/ls/n2l_boot_dma_manifest_rx.sv': ('t_state',),
    'src/nand2linux/rtl/ls/n2l_boot_dma_readback.sv': ('t_phase', 't_state'),
    'src/nand2linux/rtl/ls/n2l_boot_dma_release.sv': ('t_phase', 't_state'),
    'src/nand2linux/rtl/ls/n2l_boot_dma_replies.sv': ('t_tx_phase', 't_entry', 't_state'),
    'src/nand2linux/rtl/ls/n2l_boot_dma_rx.sv': ('t_phase', 't_state'),
    'src/nand2linux/rtl/ls/n2l_boot_dma_scan.sv': ('t_phase', 't_state'),
    'src/nand2linux/rtl/ls/n2l_boot_dma_status.sv': ('t_phase', 't_state'),
    'src/nand2linux/rtl/ls/n2l_boot_dma_verify.sv': ('t_phase', 't_state'),
    'src/nand2linux/rtl/ls/n2l_boot_dma_writer.sv': ('t_phase', 't_state'),
    'src/nand2linux/rtl/ls/n2l_boot_sdram_mux.sv': ('t_boot_owner',),
    'src/nand2linux/rtl/ls/n2l_cache_pipe.sv': (
        't_tag', 't_set_address', 't_ways', 't_way_tags', 't_set_rd_rsp', 't_set_wr_req', 't_cl_wr_req',
        't_pipe_bus',
    ),
    'src/nand2linux/rtl/ls/n2l_icache.sv': ('t_fetch_owner_state', 't_fetch_owner', 't_inv_state'),
    'src/nand2linux/rtl/ls/n2l_mc_read_queue.sv': ('t_entry',),
    'src/nand2linux/rtl/other/n2l_boot_uart_handoff.sv': ('t_state',),
    'src/nand2linux/rtl/other/n2l_hostbridge.sv': ('t_ex_state',),
    'src/nand2linux/rtl/other/n2l_ps2.sv': ('state_t',),
    'src/nand2linux/rtl/other/n2l_uart_mux.sv': ('t_rx_state',),
    'src/nand2linux/rtl/other/n2l_warm_reset.sv': ('t_phase',),
    # nand2mario
    'src/nand2mario/rtl/timer/n2m_timer.sv': ('reload_t',),
    'src/nand2mario/rtl/video/n2m_frame_bridge.sv': ('state_t',),
    'src/nand2mario/rtl/video/n2m_ppu_background.sv': ('fetch_state_t',),
    'src/nand2mario/rtl/video/n2m_ppu_objects.sv': ('scan_state_t',),
    'src/nand2mario/rtl/video/n2m_vga_scanout.sv': ('address_t', 'pipe_t'),
    # nand2playground
    'src/nand2playground/rtl/c2c/n2p_c2c_link.sv': ('tx_state_t',),
    'src/nand2playground/rtl/c2c/n2p_c2c_node.sv': ('state_t',),
    'src/nand2playground/rtl/dma/n2p_dma.sv': ('t_rx_phase', 't_eng_phase', 't_tx_phase', 't_state'),
    # nand2tetris
    'src/nand2tetris/rtl/system/hack_computer.sv': ('read_source_t',),
    'src/nand2tetris/rtl/system/hack_ps2_keys.sv': ('decoder_t',),
    'src/nand2tetris/rtl/system/hack_uart_bridge.sv': ('state_t', 'bridge_t'),
}

# Rules, in report order. Each maps to one owner-visible sentence.
RULES = {
    'legacy-name': 'legacy FROG_ identifier',
    'clocked-process': 'clocked or generic always process outside a canonical macro',
    'nonblocking-assignment': 'raw nonblocking assignment outside a canonical macro',
    'net-declaration': 'wire/reg/tri/inout declaration instead of logic or an inventoried resolved bus',
    'synthesis-guard': '`ifdef/`ifndef SYNTHESIS outside a canonical macro or DV file',
    'module-function': 'module-local function or task definition (belongs in a package)',
    'module-typedef': 'typedef outside a package and not in the typedef inventory (belongs in a package)',
    'raw-initial': 'raw initial block (use N2A_ASSERT_PARAM or N2A_ASSERT_INITIAL)',
    'raw-assert': 'raw assert outside a canonical macro (use an N2A_ASSERT form)',
    'transition-macro': 'transition-only macro call site (N2A_NBA or N2A_COMPAT_*)',
    'pragma-prose': 'comment whose first word is a synthesis-pragma keyword but is ordinary prose',
}
# Comments whose first word is one of these are read as tool directives by
# Quartus or Verilator (BADVLTPRAGMA); ordinary prose starting with the same
# word becomes a malformed pragma. Directive comments stay legal when their second word is a
# known directive.
PRAGMA_KEYWORDS = ('synthesis', 'synopsys', 'pragma', 'altera', 'verilator')
PRAGMA_DIRECTIVES = frozenset({
    'translate_off', 'translate_on', 'keep', 'preserve', 'noprune', 'ramstyle',
    'romstyle', 'full_case', 'parallel_case', 'read_comments_as_hdl', 'attribute',
    'multstyle', 'maxfan', 'dont_merge', 'dont_replicate', 'dont_retime',
    'direct_enable', 'useioff', 'altera_attribute', 'message_off', 'message_on',
    'syn_keep', 'syn_preserve', 'syn_ramstyle', 'syn_romstyle', 'syn_encoding',
    # Verilator metacomments (a leading 'verilator' word is otherwise BADVLTPRAGMA)
    'lint_off', 'lint_on', 'lint_save', 'lint_restore', 'public', 'public_flat',
    'public_flat_rd', 'public_flat_rw', 'public_module', 'tracing_on', 'tracing_off',
    'coverage_on', 'coverage_off', 'coverage_block_off', 'split_var', 'isolate_assignments',
    'no_inline_module', 'no_inline_task', 'inline_module', 'sc_bv', 'sformat', 'tag',
    'timing_on', 'timing_off', 'unroll_disable', 'unroll_full', 'clocker', 'no_clocker',
    'clock_enable', 'forceable', 'hier_block', 'inline', 'unused',
})
_COMMENT_RE = re.compile(r'//(?P<line>[^\n]*)|/\*(?P<block>.*?)\*/', re.DOTALL)
PRODUCT_ONLY_RULES = frozenset({
    'clocked-process', 'nonblocking-assignment', 'synthesis-guard',
    'module-function', 'module-typedef', 'raw-initial', 'raw-assert', 'transition-macro',
})

_STATEMENT_BOUNDARY = re.compile(r'(?:;|\bbegin\b|\bend\b|\belse\b|\)|\{|\}|,|:)')
_CONCAT_LVALUE = re.compile(r'^\{[^{}]*\}$')
_LVALUE = re.compile(r'^[A-Za-z_][\w$]*(?:\s*(?:\.[A-Za-z_][\w$]*|\[[^\[\]]*(?:\[[^\[\]]*\][^\[\]]*)*\]))*$')


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    rule: str
    text: str

    def render(self) -> str:
        return f'{self.path}:{self.line}: {self.rule}: {self.text}'


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    counts: dict[str, dict[str, int]] = field(default_factory=dict)
    files: int = 0


def classify(relative: str) -> str | None:
    """Return the file class or None when the path is not checked RTL."""
    if not relative.endswith(SV_SUFFIXES) or not relative.startswith('src/'):
        return None
    if relative in MACRO_FILES:
        return 'macro'
    parts = relative.split('/')
    if 'dv' in parts[2:3] or '/dv/' in relative:
        return 'dv'
    if parts[2:3] == ['rtl']:
        return 'product'
    return None


def project_of(relative: str) -> str:
    return relative.split('/')[1]


def strip_comments_and_strings(text: str) -> str:
    """Blank comments and string literals, preserving line structure and length."""
    out = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if text.startswith('//', i):
            j = text.find('\n', i)
            j = n if j < 0 else j
            out.append(' ' * (j - i))
            i = j
        elif text.startswith('/*', i):
            j = text.find('*/', i + 2)
            j = n if j < 0 else j + 2
            out.append(''.join('\n' if ch == '\n' else ' ' for ch in text[i:j]))
            i = j
        elif c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == '\\' else 1
            j = min(j + 1, n)
            out.append('"' + ' ' * max(j - i - 2, 0) + ('"' if j - i >= 2 else ''))
            i = j
        else:
            out.append(c)
            i += 1
    return ''.join(out)


def _line_of(text: str, index: int) -> int:
    return text.count('\n', 0, index) + 1


def _macro_body_spans(text: str) -> list[tuple[int, int]]:
    """Spans of `define bodies (including continuation lines)."""
    spans = []
    for match in re.finditer(r'^[ \t]*`define\b.*(?:\\\n.*)*', text, re.MULTILINE):
        spans.append(match.span())
    return spans


def _in_spans(index: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= index < end for start, end in spans)


def _package_spans(text: str) -> list[tuple[int, int]]:
    spans = []
    for match in re.finditer(r'\bpackage\b', text):
        end = text.find('endpackage', match.end())
        spans.append((match.start(), len(text) if end < 0 else end))
    return spans


def typedef_names(text: str) -> list[tuple[int, str]]:
    """(index, declared name) of every typedef in comment/string-stripped text.

    The declarator is the text up to the typedef's `;` at bracket depth zero.
    Its name is the last identifier at depth zero across `[]`, `()` and `{}`:
    struct/enum bodies, packed and unpacked dimensions, and anything nested in
    them (`$bits(...)`, `LUT[...]`, `$clog2(...)`) are skipped whole.
    """
    found = []
    for match in re.finditer(r'\btypedef\b', text):
        depth, i, name = 0, match.end(), ''
        while i < len(text):
            c = text[i]
            if c in '[({':
                depth += 1
            elif c in '])}':
                depth = max(depth - 1, 0)
            elif c == ';' and depth == 0:
                break
            elif c.isalpha() or c == '_':
                j = i
                while j < len(text) and (text[j].isalnum() or text[j] in '_$'):
                    j += 1
                if depth == 0 and text[i - 1] != '$':
                    name = text[i:j]
                i = j
                continue
            i += 1
        found.append((match.start(), name))
    return found


def find_nonblocking(text: str) -> list[int]:
    """Indices of `<=` that are nonblocking assignments, not comparisons.

    A nonblocking assignment is `<=` at parenthesis/brace depth zero whose text
    back to the previous statement boundary is a pure lvalue: an identifier
    with optional member selects and index/part selects, or a concatenation of
    them. A comparison inside an `if (...)`, `for (...)`, `assert (...)`,
    property, ternary, or right-hand side has either a nonzero depth or a
    non-lvalue prefix.
    """
    hits = []
    depth = 0
    brackets = 0
    boundary = 0
    concat_starts: list[int] = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == '(':
            depth += 1
            boundary = i + 1
        elif c == ')':
            depth = max(depth - 1, 0)
            boundary = i + 1
        elif c == '{':
            if depth == 0:
                concat_starts.append(i)
            depth += 1
        elif c == '}':
            depth = max(depth - 1, 0)
            if depth == 0 and concat_starts:
                boundary = concat_starts.pop()
            elif depth == 0:
                boundary = i + 1
        elif c == '[':
            brackets += 1
        elif c == ']':
            brackets = max(brackets - 1, 0)
        elif c in ';,' or (c == ':' and brackets == 0 and depth == 0):
            boundary = i + 1
        elif text.startswith('<=', i):
            if depth == 0 and (i + 2 >= n or text[i + 2] != '='):
                prefix = text[boundary:i].strip()
                prefix = re.sub(r'^(?:begin|end|else)\b', '', prefix).strip()
                if prefix and (_LVALUE.match(prefix) or _CONCAT_LVALUE.match(prefix)):
                    hits.append(i)
            i += 2
            continue
        elif c.isalpha() or c == '_':
            j = i
            while j < n and (text[j].isalnum() or text[j] in '_$'):
                j += 1
            if text[i:j] in ('begin', 'end', 'else'):
                boundary = j
            i = j
            continue
        i += 1
    return hits


def check_text(relative: str, raw: str, file_class: str) -> list[Finding]:
    """Apply every rule to one file's text and return its findings."""
    text = strip_comments_and_strings(raw)
    findings: list[Finding] = []
    for match in _COMMENT_RE.finditer(raw):
        body = (match.group('line') if match.group('line') is not None else match.group('block')).strip()
        words = body.split()
        if len(words) >= 1 and words[0].lower() in PRAGMA_KEYWORDS and (
                len(words) < 2 or words[1].lower() not in PRAGMA_DIRECTIVES):
            findings.append(Finding(relative, raw.count('\n', 0, match.start()) + 1,
                                    'pragma-prose', body[:80]))
    macro_spans = _macro_body_spans(text) if file_class == 'macro' else []
    package_spans = _package_spans(text)

    def add(rule: str, index: int, snippet: str) -> None:
        if _in_spans(index, macro_spans):
            return
        findings.append(Finding(relative, _line_of(text, index), rule, snippet.strip()))

    def line_text(index: int) -> str:
        start = text.rfind('\n', 0, index) + 1
        end = text.find('\n', index)
        return raw.splitlines()[_line_of(text, index) - 1] if end >= 0 else text[start:]

    for match in re.finditer(r'\bFROG_\w*', text):
        add('legacy-name', match.start(), match.group())

    inventory = RESOLVED_NET_INVENTORY.get(relative, ())
    for match in re.finditer(r'(?<![\w$.])(?:(?:input|output|inout)\s+)?(wire|reg|tri0|tri1|tri|inout)\b[^;,)]*', text):
        names = set(re.findall(r'[A-Za-z_][\w$]*', match.group()))
        if match.group(1) in ('tri', 'tri0', 'tri1', 'inout') and names & set(inventory):
            continue
        add('net-declaration', match.start(1), line_text(match.start(1)))

    if file_class == 'macro':
        return findings

    if file_class == 'product':
        for match in re.finditer(r'\balways(?:_ff|_latch)?\b(?!_comb)', text):
            add('clocked-process', match.start(), line_text(match.start()))
        for index in find_nonblocking(text):
            add('nonblocking-assignment', index, line_text(index))
        for match in re.finditer(r'`(?:ifdef|ifndef|elsif)\s+SYNTHESIS\b', text):
            add('synthesis-guard', match.start(), match.group())
        for match in re.finditer(r'\b(?:function|task)\b(?!\s*automatic\s*$)', text):
            if not _in_spans(match.start(), package_spans):
                add('module-function', match.start(), line_text(match.start()))
        allowed = TYPEDEF_INVENTORY.get(relative, ())
        for index, name in typedef_names(text):
            if not _in_spans(index, package_spans) and name not in allowed:
                add('module-typedef', index, line_text(index))
        for match in re.finditer(r'\binitial\b', text):
            add('raw-initial', match.start(), line_text(match.start()))
        for match in re.finditer(r'\bassert\b', text):
            add('raw-assert', match.start(), line_text(match.start()))
        for match in re.finditer(r'`(?:N2A_NBA|N2A_COMPAT_\w+)\b', text):
            add('transition-macro', match.start(), match.group())
    return findings


def tracked_files(root: Path) -> list[str]:
    result = subprocess.run(['git', 'ls-files', 'src'], cwd=root, check=True,
                            capture_output=True, text=True)
    return [line for line in result.stdout.splitlines() if line.endswith(SV_SUFFIXES)]


def run(root: Path, projects: list[str] | None, paths: list[str] | None = None,
        force_class: str | None = None) -> Report:
    report = Report()
    files = paths if paths is not None else tracked_files(root)
    for relative in sorted(files):
        file_class = force_class or classify(relative)
        if file_class is None:
            continue
        project = project_of(relative) if relative.startswith('src/') else 'external'
        if projects is not None and project not in projects:
            continue
        report.files += 1
        raw = (root / relative).read_text(encoding='utf-8', errors='replace')
        for finding in check_text(relative, raw, file_class):
            report.findings.append(finding)
            bucket = report.counts.setdefault(f'{project}/{file_class}', {})
            bucket[finding.rule] = bucket.get(finding.rule, 0) + 1
    return report


def typedef_inventory_counts() -> dict[str, dict[str, int]]:
    """Per-project count of inventoried module-local typedefs and their files."""
    counts: dict[str, dict[str, int]] = {}
    for relative, names in TYPEDEF_INVENTORY.items():
        bucket = counts.setdefault(project_of(relative), {'files': 0, 'typedefs': 0})
        bucket['files'] += 1
        bucket['typedefs'] += len(names)
    return counts


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='command', required=True)
    check = sub.add_parser('check', help='fail on any violation in the selected projects')
    check.add_argument('--project', nargs='+', metavar='NAME',
                       help='restrict to these src/<project> trees (default: all)')
    check.add_argument('--path', nargs='+', metavar='FILE', help='check only these files')
    check.add_argument('--as', dest='force_class', choices=('product', 'dv', 'macro'),
                       help='treat --path files as this class (adverse fixtures outside src/)')
    inventory = sub.add_parser('inventory', help='print per-project rule counts, never fail')
    inventory.add_argument('--json', action='store_true', help='emit JSON counts')
    args = parser.parse_args(argv)

    if args.command == 'inventory':
        report = run(root, None)
        if args.json:
            print(json.dumps(report.counts, indent=2, sort_keys=True))
        else:
            for scope in sorted(report.counts):
                rules = ', '.join(f'{rule}={count}' for rule, count in sorted(report.counts[scope].items()))
                print(f'{scope}: {rules}')
            print(f'files={report.files} findings={len(report.findings)}')
            for project, bucket in sorted(typedef_inventory_counts().items()):
                print(f'typedef inventory {project}: typedefs={bucket["typedefs"]} files={bucket["files"]}')
        return 0

    report = run(root, args.project, args.path, args.force_class)
    for finding in report.findings:
        print(finding.render())
    print(f'rtl_style: files={report.files} violations={len(report.findings)}')
    print('resolved-net inventory: ' + json.dumps(RESOLVED_NET_INVENTORY, sort_keys=True))
    print('typedef inventory (migrate into packages): ' + json.dumps(typedef_inventory_counts(), sort_keys=True))
    return 1 if report.findings else 0


if __name__ == '__main__':
    sys.exit(main())
