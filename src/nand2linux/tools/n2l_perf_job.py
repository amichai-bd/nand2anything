#!/usr/bin/env python3
"""Run one n2l_perf_linux window on an already compiled simulator.

n2l_perf.py compiles the target once through tools/build/build.py, then starts
one of these per window: it only executes the compiled simulator through the
cocotb runner (no Verilator or C++ compile), so parallel windows never overlap
a compile and each window costs one simulator process.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[3]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--build-dir', required=True)
    parser.add_argument('--test-dir', required=True)
    parser.add_argument('--top', required=True)
    parser.add_argument('--test-module', required=True)
    parser.add_argument('--testcase', required=True)
    parser.add_argument('--seed', type=int, required=True)
    parser.add_argument('--max-cycles', type=int, required=True)
    parser.add_argument('--spec', required=True)
    args = parser.parse_args(argv)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from cocotb_tools.runner import get_runner
    build = Path(args.build_dir).resolve()
    if not (build / args.top).is_file():
        print(f'error: no compiled simulator {build / args.top}', file=sys.stderr)
        return 2
    test_dir = Path(args.test_dir).resolve()
    results = test_dir / 'results.xml'
    runner = get_runner('verilator')
    runner.test(test_module=args.test_module, hdl_toplevel=args.top, hdl_toplevel_lang='verilog',
                testcase=args.testcase, seed=args.seed,
                extra_env={'DV_CLOCK_HZ': '25000000', 'DV_MAX_CYCLES': str(args.max_cycles),
                           'DV_SEED': str(args.seed), 'N2L_PERF_SPEC': str(Path(args.spec).resolve()),
                           'COCOTB_RESULTS_RELATIVE_TO': str(test_dir)},
                build_dir=build, test_dir=test_dir, results_xml=str(results),
                log_file=test_dir.parent / 'test.log')
    root = ET.parse(results).getroot()
    cases = root.findall('.//testcase')
    failed = [c for c in cases if c.find('failure') is not None or c.find('error') is not None]
    return 0 if cases and not failed else 1


if __name__ == '__main__':
    raise SystemExit(main())
