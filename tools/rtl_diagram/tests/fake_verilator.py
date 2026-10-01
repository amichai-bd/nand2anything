#!/usr/bin/env python3
"""Stand-in Verilator for fast tests.

Copies the recorded ``fixtures/hier`` JSON tree and metadata to the output
paths requested on the command line, rewriting the recorded source filename
to the HDL file named on the command line. Set ``FAKE_VERILATOR_FAIL=1`` to
emulate a front-end error (``FAKE_VERILATOR_FAIL_TOP=<top>`` fails only that
top), or ``FAKE_VERILATOR_HANG=1`` to exceed a timeout.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "hier"


def main(argv: list[str]) -> int:
    if argv == ["--version"]:
        print("Verilator 5.052 2026-09-05 rev fake")
        return 0
    if os.environ.get("FAKE_VERILATOR_HANG"):
        time.sleep(5)
    top = argv[argv.index("--top-module") + 1] if "--top-module" in argv else ""
    if os.environ.get("FAKE_VERILATOR_FAIL") or (os.environ.get("FAKE_VERILATOR_FAIL_TOP") and os.environ.get("FAKE_VERILATOR_FAIL_TOP") == top):
        print("%Warning-TIMESCALEMOD: fixture.sv:2:1: Timescale missing (fake)", file=sys.stderr)
        print("                      : ... note: continuation line", file=sys.stderr)
        print("%Error: fixture.sv:1:1: Deliberate fake front-end failure", file=sys.stderr)
        print("%Error: Exiting due to 1 error(s)", file=sys.stderr)
        return 1
    tree_out = argv[argv.index("--json-only-output") + 1]
    meta_out = argv[argv.index("--json-only-meta-output") + 1]
    sources = [arg for arg in argv if arg.endswith((".sv", ".v")) and not arg.startswith("-")]
    meta = json.loads((FIXTURE / "top.meta.json").read_text(encoding="utf-8"))
    for entry in meta["files"].values():
        if entry["filename"] == "hier.sv":
            entry["filename"] = sources[0]
            entry["realpath"] = sources[0]
    # Emulate an `include: Verilator lists every header it read in the file map.
    header = Path("rtl") / "macros.vh"
    if header.is_file():
        name = os.environ.get("FAKE_VERILATOR_HEADER_NAME", "./" + header.as_posix())
        meta["files"]["z"] = {"filename": name, "realpath": name, "language": "1800-2023"}
    Path(tree_out).parent.mkdir(parents=True, exist_ok=True)
    Path(tree_out).write_text((FIXTURE / "top.tree.json").read_text(encoding="utf-8"), encoding="utf-8")
    Path(meta_out).write_text(json.dumps(meta), encoding="utf-8")
    if os.environ.get("FAKE_VERILATOR_WARN"):
        print("%Warning-FAKE: fixture.sv:1:1: a fake warning", file=sys.stderr)
    print("- V e r i l a t i o n   R e p o r t: fake")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
