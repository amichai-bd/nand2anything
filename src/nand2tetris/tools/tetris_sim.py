#!/usr/bin/env python3
"""Build the Tetris ROM from its Jack sources and simulate it on the Hack
computer: the adapter for the `hack_tetris` cocotb target.

`--output` receives the build (`rom/` from n2t_build.py, the image copied to
`hack_tetris_rom.hex`, the one-target `registry.json`); `--workdir` is the
builder's output directory for the simulation. Both must be fresh paths
below the repository `workdir/`. The generated registry is the project's
`hack_tetris` target plus the freshly built image as its only runtime input,
so the simulation stages exactly the ROM built from the current sources and
no generated image is tracked. See wiki/tools/n2t-sw/SPEC.md and the system
DV plan.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.nand2tetris.tools import n2t_build  # noqa: E402
from tools.build import run_history  # noqa: E402

TARGETS = ("hack_tetris",)
ROM_IMAGE_NAME = "hack_tetris_rom.hex"   # the basename hack_tetris_fixture names as ROM_INIT_FILE
SOURCES = (ROOT / "src/nand2tetris/sw/tetris", ROOT / "src/nand2tetris/sw/os")
REGISTRY = ROOT / "src/nand2tetris/cfg/targets.json"


def fresh_path(value) -> Path:
    """A not yet existing, link-free path strictly below the repository workdir."""
    path = Path(value).absolute()
    if (".." in path.parts or path == ROOT / "workdir" or not path.is_relative_to(ROOT / "workdir")
            or path.exists() or any(p.is_symlink() for p in (path, *path.parents))):
        raise ValueError(f"{value}: output must be fresh, unlinked and below workdir/")
    return path


def prepare(target: str, output: Path) -> Path:
    """Build the ROM into output/ and write the generated registry; returns its path."""
    original = json.loads(REGISTRY.read_text(encoding="utf-8"))["targets"][target]
    if original.get("runtime_inputs"):
        raise ValueError(f"{target} already declares runtime inputs; review composition")
    summary = n2t_build.build(list(SOURCES), output / "rom")
    image = output / ROM_IMAGE_NAME
    shutil.copyfile(summary["rom"], image)
    prepared = dict(original, runtime_inputs=[image.relative_to(ROOT).as_posix()])
    registry = output / "registry.json"
    registry.write_text(json.dumps({"schema_version": 2, "targets": {target: prepared}}, indent=2) + "\n",
                        encoding="utf-8")
    print(f"{image}: {summary['words']} ROM words")
    return registry


def execute(target: str, output, workdir, run=subprocess.run) -> int:
    if target not in TARGETS:
        raise ValueError(f"unsupported target {target}")
    output, workdir = fresh_path(output), fresh_path(workdir)
    if output.is_relative_to(workdir) or workdir.is_relative_to(output):
        raise ValueError("preparation and simulator directories must be separate")
    output.mkdir(parents=True)
    registry = prepare(target, output)
    timeout = json.loads(REGISTRY.read_text(encoding="utf-8"))["targets"][target]["timeout_seconds"]
    # The builder owns the action deadline and its termination cleanup; the
    # parent only allows startup, recording and cleanup to finish.
    return run([sys.executable, "-B", "tools/build/build.py", "--registry", str(registry),
                "--workdir", str(workdir), "test", target],
               cwd=ROOT, timeout=timeout + 5).returncode


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", choices=TARGETS, required=True)
    parser.add_argument("--output", type=Path, required=True, help="fresh build directory below workdir/")
    parser.add_argument("--workdir", type=Path, required=True, help="fresh simulator directory below workdir/")
    args = parser.parse_args(argv)
    try:
        return run_history.record_action(
            ROOT, "n2t-tetris-preparation",
            dict(target=args.target, output=str(args.output), workdir=str(args.workdir)),
            lambda: execute(args.target, args.output, args.workdir))
    except run_history.RecordingError as error:
        print(error, file=sys.stderr)
        return 75
    except (OSError, ValueError, KeyError, n2t_build.BuildError, subprocess.SubprocessError) as error:
        print(f"tetris_sim: {error}", file=sys.stderr)
        return 124 if isinstance(error, subprocess.TimeoutExpired) else 1


if __name__ == "__main__":
    raise SystemExit(main())
