#!/usr/bin/env python3
"""Thin cocotb 2.1 runner adapter invoked by the repository builder."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import cocotb
import cocotb_tools.runner
from cocotb_tools.runner import get_runner

from build import BuildError, parse_timescale, repository_root, validate_generated_path
import run_history as history


REQUIRED_COCOTB_VERSION = "2.1.0"


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--action", choices=("compile", "test"), required=True)
    parser.add_argument("--top", required=True)
    parser.add_argument("--source", action="append", required=True)
    parser.add_argument("--test-module", required=True)
    parser.add_argument("--testcase", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--clock-hz", type=int, required=True)
    parser.add_argument("--max-cycles", type=int, required=True)
    parser.add_argument("--verilator", required=True)
    parser.add_argument("--build-dir", required=True)
    parser.add_argument("--test-dir", required=True)
    parser.add_argument("--results", required=True)
    parser.add_argument("--build-log", required=True)
    parser.add_argument("--test-log", required=True)
    parser.add_argument("--waves", action="store_true")
    parser.add_argument("--public-depth", type=int)
    parser.add_argument("--timescale", help="default HDL unit/precision, e.g. 1ns/1ps")
    parser.add_argument("--parameter", action="append", default=[],
                        help="top-level HDL parameter override NAME=INTEGER (Verilator -G)")
    return parser


def _repo_path(value: str, root: Path) -> Path:
    path = Path(value)
    return (path if path.is_absolute() else root / path).resolve()


def main() -> int:
    args = create_parser().parse_args()
    root = repository_root()
    if cocotb.__version__ != REQUIRED_COCOTB_VERSION:
        print(
            f"error: cocotb {REQUIRED_COCOTB_VERSION} is required, "
            f"but {cocotb.__version__} is running",
            file=sys.stderr,
        )
        return 2

    selected_verilator = Path(args.verilator).resolve()
    discovered_verilator = shutil.which("verilator")
    if (
        discovered_verilator is None
        or Path(discovered_verilator).resolve() != selected_verilator
    ):
        print(
            "error: cocotb could not select the requested Verilator; pass an "
            "executable named 'verilator' or correct PATH",
            file=sys.stderr,
        )
        return 2

    try:
        timescale_options = ({"timescale": parse_timescale(args.timescale)}
                             if args.timescale is not None else {})
        parameters = {}
        for item in args.parameter:
            name, separator, value = item.partition("=")
            if not separator or not name.isidentifier() or name in parameters:
                raise BuildError(f"invalid or duplicate parameter override: {item}")
            parameters[name] = int(value)
        build_dir = validate_generated_path(
            _repo_path(args.build_dir, root), root, "cocotb build directory"
        )
        test_dir = validate_generated_path(
            _repo_path(args.test_dir, root), root, "cocotb test directory"
        )
        results = validate_generated_path(
            _repo_path(args.results, root), root, "cocotb results file"
        )
        build_log = validate_generated_path(
            _repo_path(args.build_log, root), root, "cocotb build log"
        )
        test_log = validate_generated_path(
            _repo_path(args.test_log, root), root, "cocotb test log"
        )
    except BuildError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    sources = [_repo_path(source, root) for source in args.source]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    # cocotb 2.1.0 defaults to four jobs and exposes this concurrency limit.
    # Bound shared-host compilation without changing simulator behavior.
    cocotb_tools.runner.MAX_PARALLEL_BUILD_JOBS = 2
    runner = get_runner("verilator")
    build_args = ["--timing", "--assert", "--Wall"]
    if args.public_depth is not None:
        if args.public_depth <= 0:
            raise ValueError("public depth must be positive")
        build_args += ["--no-public-flat-rw", "--public-depth", str(args.public_depth)]
    try:
        def compile_stage():
            runner.build(
                sources=sources,
                hdl_toplevel=args.top,
                build_args=build_args,
                parameters=parameters,
                build_dir=build_dir,
                cwd=root,
                always=args.waves,
                waves=args.waves,
                log_file=build_log,
                **timescale_options,
            )
            return 0
        history.call_step("compile", compile_stage)
        if args.action == "test":
            def test_stage():
                runner.test(
                    test_module=args.test_module,
                    hdl_toplevel=args.top,
                    testcase=args.testcase,
                    seed=args.seed,
                    extra_env={
                        "DV_CLOCK_HZ": str(args.clock_hz),
                        "DV_MAX_CYCLES": str(args.max_cycles),
                        "DV_SEED": str(args.seed),
                        "COCOTB_RESULTS_RELATIVE_TO": str(test_dir),
                    },
                    waves=args.waves,
                    build_dir=build_dir,
                    test_dir=test_dir,
                    results_xml=str(results),
                    log_file=test_log,
                )
                return check_results(results)
            status = history.call_step("test", test_stage)
            if status:
                return status
    except history.RecordingError as error:
        print(f"error: {error}", file=sys.stderr)
        return 75
    except subprocess.CalledProcessError as error:
        return error.returncode or 1
    except SystemExit as error:
        return error.code if isinstance(error.code, int) and error.code else 1
    except Exception as error:
        print(f"error: cocotb runner failed: {error}", file=sys.stderr)
        return 1
    return 0


def check_results(results: Path) -> int:
    try:
        root = ET.parse(results).getroot()
        suites = list(root.iter("testsuite"))
        cases = list(root.iter("testcase"))
        bad_case = any(case.find(tag) is not None for case in cases
                       for tag in ("failure", "error", "skipped"))
        bad_suite = any(int(suite.get(tag, "0")) != 0 for suite in suites
                        for tag in ("failures", "errors", "skipped"))
        if not suites or not cases or bad_case or bad_suite:
            raise ValueError("missing tests or failure/error/skip in results")
        if any(int(suite.get("tests", "0")) < 1 for suite in suites):
            raise ValueError("empty suite")
        for suite in suites:
            # Cocotb emits flat suites. Support nested suite containers only
            # when their declared total equals all descendant cases.
            if int(suite.get("tests", "0")) != len(list(suite.iter("testcase"))):
                raise ValueError("suite testcase count does not match declared tests")
    except (ET.ParseError, OSError, ValueError) as error:
        print(f"error: cannot accept cocotb results {results}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
