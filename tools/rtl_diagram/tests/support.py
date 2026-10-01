"""Shared helpers for the RTL diagram unit tests."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile

TOOL_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = TOOL_DIR.parents[1]
FIXTURE_DIR = TOOL_DIR / "fixtures" / "hier"
sys.path.insert(0, str(TOOL_DIR))

import diagram_config  # noqa: E402

TEMP_PARENT = REPO_ROOT / "workdir" / "unit-tests" / "rtl_diagram"


class TempRepo:
    """A throwaway repository layout under workdir/ with the fixture design.

    Layout: ``rtl/hier.sv`` (project RTL root and the only source),
    ``rtl/unreached_only.sv`` (declared but never instantiated),
    ``cfg/targets.json`` (registry the profile points at) and
    ``cfg/rtl_diagram.json`` (one project ``demo`` with one profile ``top``).
    """

    def __init__(self) -> None:
        TEMP_PARENT.mkdir(parents=True, exist_ok=True)
        self._dir = tempfile.TemporaryDirectory(dir=TEMP_PARENT)
        self.root = Path(self._dir.name)
        (self.root / "rtl").mkdir()
        (self.root / "cfg").mkdir()
        shutil.copyfile(FIXTURE_DIR / "hier.sv", self.root / "rtl" / "hier.sv")
        shutil.copytree(TOOL_DIR / "stubs", self.root / "tools" / "rtl_diagram" / "stubs")
        (self.root / "rtl" / "macros.vh").write_text("`define DEMO_MACRO 1\n", encoding="utf-8")
        (self.root / "rtl" / "extra_unreached.sv").write_text(
            "// Never instantiated anywhere.\nmodule extra_unreached (input logic a);\nendmodule\n",
            encoding="utf-8",
        )
        self.registry = {
            "schema_version": 2,
            "targets": {
                "demo_top": {
                    "kind": "native",
                    "description": "fixture",
                    "top": "top",
                    "sources": ["rtl/hier.sv"],
                    "clock_hz": 25000000,
                    "timeout_seconds": 30,
                }
            },
        }
        self.write_json("cfg/targets.json", self.registry)
        self.config = {
            "schema_version": 1,
            "loc_metric": "definition-span",
            "area_scaling": {"min_area_px2": 2400, "max_area_px2": 33600, "loc_scale": 600, "aspect_ratio": 2.0},
            "sibling_link_max_fanout": 4,
            "projects": {
                "demo": {
                    "rtl_roots": ["rtl"],
                    "wiki_dir": "wiki/src/demo/rtl-diagram",
                    "profiles": {
                        "top": {
                            "kind": "simulation",
                            "summary": "Fixture hierarchy.",
                            "sources": {"registry": "cfg/targets.json", "target": "demo_top"},
                            "top": "top",
                        }
                    },
                }
            },
        }
        self.write_json("cfg/rtl_diagram.json", self.config)
        self.fake_verilator = self.root / "fake_verilator"
        self.fake_verilator.write_text(
            f"#!/bin/sh\nexec {sys.executable} {TOOL_DIR / 'tests' / 'fake_verilator.py'} \"$@\"\n",
            encoding="utf-8",
        )
        self.fake_verilator.chmod(self.fake_verilator.stat().st_mode | stat.S_IXUSR)

    def write_json(self, relative: str, data: object) -> None:
        (self.root / relative).write_text(json.dumps(data, indent=1), encoding="utf-8")

    def load_config(self) -> diagram_config.DiagramConfig:
        return diagram_config.load_config(self.root / "cfg" / "rtl_diagram.json", self.root)

    def cleanup(self) -> None:
        self._dir.cleanup()


def env_without_fake_flags() -> dict[str, str]:
    env = dict(os.environ)
    for key in ("FAKE_VERILATOR_FAIL", "FAKE_VERILATOR_FAIL_TOP", "FAKE_VERILATOR_HANG", "FAKE_VERILATOR_WARN", "FAKE_VERILATOR_HEADER_NAME"):
        env.pop(key, None)
    return env
