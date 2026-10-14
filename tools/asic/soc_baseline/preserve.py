"""Emit a fail-closed ORFS canonicalization hook preserving semantic wire names."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

try:
    from .bindings import BindingError, require, sha256, tcl_word
except ImportError:
    from bindings import BindingError, require, sha256, tcl_word


def wire_requirements(contract):
    require(contract.get('schema') == 'n2a-soc-timing-binding/1', 'Unsupported contract')
    result = {}
    signals = [signal for group in contract['bindings'] for signal in group['signals']]
    signals += [chain['synchronous_reset']['signal'] for chain in contract.get('chains', []) if 'synchronous_reset' in chain]
    for signal in signals:
        name, width = signal['net'], signal['width']
        # Yosys selection expressions use glob syntax: permit only literal
        # identifier/flattening punctuation here, never a wildcard selector.
        require(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.]*', name), f'Unsafe/nonliteral Yosys wire selector {name!r}')
        require(isinstance(width, int) and width > 0, f'Invalid width for {name}')
        require(name not in result or result[name] == width, f'Conflicting declared widths for {name}')
        result[name] = width
    return result


def verify_dump(text, contract):
    actual = {}
    for line in text.splitlines():
        match = re.fullmatch(r'\s*wire\s+(.*?)\\([^\s]+)\s*', line)
        if not match:
            continue
        options, name = match.groups()
        widths = re.findall(r'\bwidth\s+(\d+)', options)
        require(len(widths) <= 1 and name not in actual, f'Duplicate/invalid dumped wire {name}')
        actual[name] = int(widths[0]) if widths else 1
    expected = wire_requirements(contract)
    require(actual == expected, f'Semantic wire inventory/width drift: missing={sorted(expected.keys()-actual.keys())}, extra={sorted(actual.keys()-expected.keys())}, wrong_widths={[(name, actual[name], width) for name,width in expected.items() if name in actual and actual[name] != width]}')
    return expected


def hook(contract_path, contract, program):
    top = contract['top']
    require(re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', top), 'Invalid literal top name')
    requirements = wire_requirements(contract)
    lines = [
        '# Generated neutral #593 SYNTH_CANONICALIZE_TCL component.',
        '# Run after any ROM initialization hook, before ORFS opt_clean -purge.',
        '# Only flattening and keep=1 on exact semantic wires; no timing cuts.',
        'if {![info exists ::env(RESULTS_DIR)]} {error "RESULTS_DIR is required"}',
        f'if {{$::env(DESIGN_NAME) ne {tcl_word(top)}}} {{error "Wrong semantic-alias top"}}',
        'yosys flatten',
        'set n2a_semantic_wires [list ' + ' '.join(tcl_word(f'{top}/w:{name}') for name in sorted(requirements)) + ']',
        'foreach selection $n2a_semantic_wires {yosys select -assert-count 1 $selection}',
        'set n2a_semantic_dump [file join $::env(RESULTS_DIR) n2a_semantic_wires.rtlil]',
        'yosys tee -q -o $n2a_semantic_dump dump {*}$n2a_semantic_wires',
        'exec python3 -B ' + tcl_word(str(program.resolve())) + ' verify --contract ' + tcl_word(str(contract_path.resolve()))
        + ' --contract-sha256 ' + tcl_word(sha256(contract_path)) + ' --dump $n2a_semantic_dump',
        'yosys setattr -set keep 1 {*}$n2a_semantic_wires',
        'yosys select -clear',
        f'puts "N2A_SEMANTIC_ALIASES_PRESERVED {len(requirements)}"',
    ]
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    emit = sub.add_parser('emit')
    emit.add_argument('--contract', type=Path, required=True)
    emit.add_argument('--output', type=Path, required=True)
    verify = sub.add_parser('verify')
    verify.add_argument('--contract', type=Path, required=True)
    verify.add_argument('--contract-sha256', required=True)
    verify.add_argument('--dump', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        contract = json.loads(args.contract.read_text())
        for source in contract.get('sources', []):
            require(sha256(source['path']) == source['sha256'], f'Changed contract source {source["path"]}')
        if args.command == 'emit':
            require('workdir' in args.output.resolve().parts, 'Generated hook must be below workdir/')
            require(not args.output.exists(), 'Output hook already exists; use a fresh tag')
            contents = hook(args.contract, contract, Path(__file__))
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(contents)
            print(f'WROTE {args.output}')
        else:
            require(sha256(args.contract) == args.contract_sha256, 'Contract changed after hook generation')
            requirements = verify_dump(args.dump.read_text(), contract)
            print(f'VERIFIED {len(requirements)} exact semantic wires')
        return 0
    except (BindingError, OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        print(f'BLOCKED: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
