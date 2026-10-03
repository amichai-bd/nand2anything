#!/usr/bin/env python3
"""Capture short sampled Tetris stills and a GIF from the Hack emulator.

Reuses `hack_emu.screen_png` / the 1-bit screen words already used by the
emulator and RTL tests. Output is **simulation** media: Hack screen memory
rendered by the software emulator, not a physical VGA photograph or board
readback. The webcam photograph is out of scope (firstmate).

Writes under a fresh directory below `workdir/` by default; promote only the
reviewed PNG/GIF/provenance files named by wiki/bkm/bkm_devops.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.nand2tetris.tools.hack_emu import (  # noqa: E402
    FRAME_INSTRUCTIONS,
    KEY_LEFT,
    HackEmulator,
    SCREEN_HEIGHT,
    SCREEN_WIDTH,
)
from src.nand2tetris.tools import n2t_build  # noqa: E402

SEED_WORD, GRAVITY_WORD = 0x3FF0, 0x3FF1
DEFAULT_SEED = 15  # first piece: horizontal I at columns 3..6
SOURCES = (ROOT / "src/nand2tetris/sw/tetris", ROOT / "src/nand2tetris/sw/os")
DURATION_MS = 1000
FRAME_NAMES = ("frame-001.png", "frame-002.png", "frame-003.png")
MAX_TOTAL_BYTES = 256 * 1024


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_head() -> str:
    return subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True
    ).strip()


def fresh_output(value: Path) -> Path:
    path = value if value.is_absolute() else (ROOT / value)
    path = path.resolve()
    workdir = (ROOT / "workdir").resolve()
    if path.exists() or not path.is_relative_to(workdir) or path == workdir:
        raise ValueError(f"{value}: output must be a fresh path strictly below workdir/")
    if any(p.is_symlink() for p in (path, *path.parents) if p != path.anchor):
        raise ValueError(f"{value}: output path must not involve symlinks")
    return path


def boot(emu: HackEmulator) -> None:
    """Run until the title is sent and the first piece is on screen at a frame boundary."""
    while b"TETRIS\n" not in emu.uart:
        if emu.run(256) == 0 or emu.instructions > 20 * FRAME_INSTRUCTIONS:
            raise RuntimeError(
                f"Tetris did not boot after {emu.instructions} instructions"
            )
    emu.run_until_frame(emu.frame + 1, FRAME_INSTRUCTIONS + 1)


def capture_frames(emu: HackEmulator, out: Path) -> list[dict]:
    """Drive a short deterministic sequence and write three stills."""
    frames: list[dict] = []

    def snap(name: str, label: str) -> None:
        path = out / name
        emu.screen_png(path)
        frames.append(
            {
                "png": name,
                "label": label,
                "emulator_frame": emu.frame,
                "instructions": emu.instructions,
                "png_sha256": sha256(path),
                "duration_ms": DURATION_MS,
            }
        )

    snap(FRAME_NAMES[0], "spawn: horizontal I at columns 3..6 (simulation)")
    emu.ram[GRAVITY_WORD] = 2
    emu.run_until_frame(emu.frame + 6, 6 * FRAME_INSTRUCTIONS + 1)
    emu.ram[GRAVITY_WORD] = 100
    snap(FRAME_NAMES[1], "after gravity: piece dropped three rows (simulation)")
    emu.set_key(KEY_LEFT)
    emu.run_until_frame(emu.frame + 1, FRAME_INSTRUCTIONS + 1)
    emu.set_key(0)
    emu.run_until_frame(emu.frame + 1, FRAME_INSTRUCTIONS + 1)
    snap(FRAME_NAMES[2], "after left: I at columns 2..5 (simulation)")
    return frames


def write_gif(png_paths: list[Path], gif_path: Path) -> None:
    """Sampled GIF at 1000 ms/frame; not measured real-time FPS."""
    try:
        from PIL import Image
    except ImportError as error:
        raise RuntimeError(
            "GIF encoding requires Pillow; no dependency is installed automatically"
        ) from error

    images = []
    for path in png_paths:
        with Image.open(path) as image:
            # 1-bit screen -> L -> palette so GIF keeps exact black/white pixels.
            frame = image.convert("L").convert("P", palette=Image.ADAPTIVE, colors=2)
            images.append(frame.copy())
    if len(images) < 2:
        raise RuntimeError("need at least two distinct frames for a sampled GIF")
    images[0].save(
        gif_path,
        format="GIF",
        save_all=True,
        append_images=images[1:],
        duration=DURATION_MS,
        loop=0,
        optimize=False,
    )
    # Round-trip: every decoded frame must match the source PNG pixels.
    with Image.open(gif_path) as movie:
        if movie.n_frames != len(png_paths) or movie.info.get("loop") != 0:
            raise RuntimeError("GIF did not preserve frame count/loop")
        for index, path in enumerate(png_paths):
            movie.seek(index)
            expected = Image.open(path).convert("RGB").tobytes()
            if movie.convert("RGB").tobytes() != expected:
                raise RuntimeError(f"GIF frame {index} pixels differ from {path.name}")
            if movie.info.get("duration") not in (DURATION_MS, None):
                # Some Pillow builds omit duration on later frames; require first.
                if index == 0:
                    raise RuntimeError("GIF duration mismatch")


def run(output: Path, seed: int) -> dict:
    output.mkdir(parents=True)
    build_dir = output / "build"
    summary = n2t_build.build(list(SOURCES), build_dir)
    rom = [int(line, 16) for line in summary["rom"].read_text().splitlines()]
    emu = HackEmulator(rom)
    emu.ram[SEED_WORD] = seed
    emu.ram[GRAVITY_WORD] = 100
    boot(emu)
    frames = capture_frames(emu, output)
    png_paths = [output / frame["png"] for frame in frames]
    gif_path = output / "sampled.gif"
    write_gif(png_paths, gif_path)

    total = sum(p.stat().st_size for p in png_paths) + gif_path.stat().st_size
    if total > MAX_TOTAL_BYTES:
        raise RuntimeError(f"curated media total {total} exceeds {MAX_TOTAL_BYTES} bytes")

    command = (
        f"python3 -B src/nand2tetris/tools/tetris_showcase_capture.py "
        f"--output {output.relative_to(ROOT).as_posix()} --seed {seed}"
    )
    provenance = {
        "schema_version": 1,
        "label": "Hack emulator simulation; not a physical board capture or webcam photograph",
        "acquisition": "software Hack emulator screen-memory PNG (1 bpp, 512x256)",
        "source_commit": git_head(),
        "seed": seed,
        "gravity_parked": 100,
        "width": SCREEN_WIDTH,
        "height": SCREEN_HEIGHT,
        "playback": (
            f"{len(frames)} samples, {DURATION_MS}ms each, loop=0; "
            "sampled animation, not measured FPS or physical VGA sync"
        ),
        "command": command,
        "rom_words": summary["words"],
        "rom_sha256": sha256(summary["rom"]),
        "tool": "src/nand2tetris/tools/tetris_showcase_capture.py",
        "tool_sha256": sha256(Path(__file__).resolve()),
        "emulator": "src/nand2tetris/tools/hack_emu.py",
        "pillow_note": "GIF pixels verified against source PNGs; encoded bytes depend on Pillow",
        "frames": frames,
        "gif": "sampled.gif",
        "gif_sha256": sha256(gif_path),
        "total_media_bytes": total,
    }
    prov_path = output / "provenance.json"
    prov_path.write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    return provenance


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="fresh directory strictly below workdir/ for stills, GIF and provenance",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=DEFAULT_SEED,
        help=f"game seed word (default {DEFAULT_SEED}: first piece is the I)",
    )
    args = parser.parse_args(argv)
    try:
        output = fresh_output(args.output)
        if not 0 <= args.seed <= 0xFFFF:
            raise ValueError(f"seed {args.seed} out of 16-bit range")
        provenance = run(output, args.seed)
    except (OSError, ValueError, RuntimeError, n2t_build.BuildError) as error:
        print(f"tetris_showcase_capture: {error}", file=sys.stderr)
        return 1
    print(
        f"wrote {len(provenance['frames'])} stills and sampled.gif under {args.output} "
        f"(seed={provenance['seed']}, commit={provenance['source_commit'][:12]}, "
        f"total={provenance['total_media_bytes']} bytes)"
    )
    print(f"gif_sha256={provenance['gif_sha256']}")
    for frame in provenance["frames"]:
        print(f"{frame['png']} sha256={frame['png_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
