#!/usr/bin/env python3
"""Run the native nand2doom Doom performance harness and summarize it.

The harness (`n2d_perf_tb`) preloads the pinned Doom image into the product
system, starts the CPU over real UART packets and records per-frame cycles,
retirements, cache events, framebuffer CRCs and VGA rasters. This tool builds
or reuses the image, compiles the selected backend target with the build
tool, runs it, parses its report and checks optional expected CRCs.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT))
from src.nand2doom.tools.n2d_uart_debug_host import (  # noqa: E402
    CMD_RESET_PC, CMD_RESUME, request,
)

BACKENDS = {"fast": "n2d_perf_fast", "sdram": "n2d_perf_sdram"}
PACKET_GAP = 0x100  # list token: wait before the next packet
CLOCK_HZ = 25_000_000


def uart_tokens() -> list[int]:
    """Byte tokens for Reset-PC to zero then Resume, with response gaps."""
    tokens: list[int] = []
    for packet in (request(CMD_RESET_PC, 1, address=0), request(CMD_RESUME, 2)):
        tokens.extend(packet)
        tokens.append(PACKET_GAP)
    return tokens


def preload_lines(image_dir: Path, manifest: dict) -> list[str]:
    lines = []
    for segment in manifest["segments"]:
        path = (image_dir / segment["path"]).resolve()
        if path.stat().st_size != int(segment["byte_length"]):
            raise ValueError(f"segment size mismatch: {path}")
        lines.append(f"{int(segment['address']):07x} {path}")
    return lines


def _fields(line: str) -> tuple[str, dict[str, str]]:
    kind, _, rest = line.partition(" ")
    values = {}
    for item in rest.split():
        key, sep, value = item.partition("=")
        if sep:
            values[key] = value
    return kind, values


def parse_report(text: str) -> dict:
    """Parse the harness key=value report into a structured summary."""
    result: dict = {"markers": [], "frames": [], "vga": {}, "scene": None,
                    "done": None, "trap": None, "resumed": None, "stall": None}
    for line in text.splitlines():
        kind, values = _fields(line.strip())
        if kind == "marker":
            result["markers"].append({k: values[k] for k in ("cycle", "value", "retired")})
        elif kind == "frame":
            frame = {k: int(values[k], 0) for k in (
                "index", "start", "end", "retired_start", "retired_end",
                "ihit", "imiss", "dhit", "dmiss", "after_scene")}
            frame["crc"] = values["crc"]
            result["frames"].append(frame)
        elif kind == "scene":
            result["scene"] = {"cycle": int(values["cycle"]), "retired": int(values["retired"]),
                               "crc": values["crc"], "ihit": int(values["ihit"]),
                               "imiss": int(values["imiss"]), "dhit": int(values["dhit"]),
                               "dmiss": int(values["dmiss"])}
        elif kind == "vga":
            result["vga"][values["label"]] = values["crc"]
        elif kind == "stall":
            result["stall"] = {k: int(values[k], 0) for k in (
                "run_cycles", "retired", "pipeline", "memory", "divide", "halted",
                "ihit", "imiss", "dhit", "dmiss", "line_read", "line_write")}
        elif kind == "done":
            result["done"] = {"status": values["status"], "run_cycles": int(values["run_cycles"]),
                              "retired": int(values["retired"]), "ihit": int(values["ihit"]),
                              "imiss": int(values["imiss"]), "dhit": int(values["dhit"]),
                              "dmiss": int(values["dmiss"])}
        elif kind == "trap":
            result["trap"] = values
        elif kind == "resumed":
            result["resumed"] = int(values["cycle"])
    return result


def summarize(result: dict) -> dict:
    """Derive IPC, cycles per gameplay frame and hit ratios."""
    summary: dict = {}
    scene = result["scene"]
    if scene:
        summary["scene_cycles"] = scene["cycle"]
        summary["scene_ipc"] = round(scene["retired"] / scene["cycle"], 4) if scene["cycle"] else None
    gameplay = [f for f in result["frames"] if f["after_scene"]]
    # A gameplay frame interval is end-to-end between consecutive completed copies.
    ends = [f["end"] for f in result["frames"]]
    retires = [f["retired_end"] for f in result["frames"]]
    if len(gameplay) >= 1 and len(ends) >= 2:
        first = len(ends) - len(gameplay)
        intervals = [ends[i] - ends[i - 1] for i in range(max(first, 1), len(ends))]
        retired = [retires[i] - retires[i - 1] for i in range(max(first, 1), len(ends))]
        if intervals:
            mean = sum(intervals) / len(intervals)
            summary["gameplay_frames"] = len(intervals)
            summary["cycles_per_frame"] = round(mean)
            summary["fps_at_25mhz"] = round(CLOCK_HZ / mean, 3)
            summary["gameplay_ipc"] = round(sum(retired) / sum(intervals), 4)
    stall = result["stall"]
    if stall and stall["run_cycles"]:
        summary["cycles"] = stall["run_cycles"]
        summary["retired"] = stall["retired"]
        summary["ipc"] = round(stall["retired"] / stall["run_cycles"], 4)
        summary["stall_pipeline"] = stall["pipeline"]
        summary["stall_memory"] = stall["memory"]
        summary["stall_divide"] = stall["divide"]
        summary["stall_halted"] = stall["halted"]
        summary["line_read"] = stall["line_read"]
        summary["line_write"] = stall["line_write"]
    done = result["done"]
    if done:
        summary["icache_hit_ratio"] = (round(done["ihit"] / (done["ihit"] + done["imiss"]), 5)
                                       if done["ihit"] + done["imiss"] else None)
        summary["dcache_hit_ratio"] = (round(done["dhit"] / (done["dhit"] + done["dmiss"]), 5)
                                       if done["dhit"] + done["dmiss"] else None)
        summary["status"] = done["status"]
    return summary


def check(result: dict, expect_scene: str | None, expect_scene_vga: str | None) -> list[str]:
    errors = []
    if result["trap"]:
        errors.append(f"trap: {result['trap']}")
    status = result["done"]["status"] if result["done"] else None
    if status not in ("pass", "sample"):
        errors.append(f"run did not pass: {result['done']}")
    if status == "sample" and (expect_scene or expect_scene_vga):
        errors.append("sample run has no scene CRC to check")
    stall = result["stall"]
    if stall is not None:
        accounted = stall["pipeline"] + stall["memory"] + stall["divide"] + stall["halted"]
        if accounted != stall["run_cycles"]:
            errors.append(f"stall buckets {accounted} != run_cycles {stall['run_cycles']}")
    if expect_scene and (not result["scene"] or int(result["scene"]["crc"], 16) != int(expect_scene, 16)):
        errors.append(f"scene CRC {result['scene'] and result['scene']['crc']} != {expect_scene}")
    if expect_scene_vga and int(result["vga"].get("scene", "0x0"), 16) != int(expect_scene_vga, 16):
        errors.append(f"scene VGA CRC {result['vga'].get('scene')} != {expect_scene_vga}")
    return errors


def _png(ppm_dir: Path) -> None:
    try:
        from PIL import Image
    except ImportError:
        return
    for ppm in sorted(ppm_dir.glob("*.ppm")):
        Image.open(ppm).save(ppm.with_suffix(".png"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=sorted(BACKENDS), default="fast")
    parser.add_argument("--frames", type=int, default=2,
                        help="gameplay frames to record after the first completed scene")
    parser.add_argument("--sample", action="store_true",
                        help="stop after --max-cycles (default 1000000) post-resume "
                             "and treat that bound as success; prints IPC and stall buckets")
    parser.add_argument("--max-cycles", type=int, default=None,
                        help="cycle bound after Resume (default 400000000, or 1000000 with --sample)")
    parser.add_argument("--image-dir", default="workdir/software/n2d_doom")
    parser.add_argument("--reuse-image", action="store_true",
                        help="use an existing manifest instead of rebuilding the image")
    parser.add_argument("--output", default=None, help="run directory below workdir/")
    parser.add_argument("--trace-cycles", default=None,
                        help="START:END absolute cycles for the text event trace")
    parser.add_argument("--expect-scene-crc", default=None)
    parser.add_argument("--expect-scene-vga-crc", default=None)
    parser.add_argument("--timeout", type=int, default=6 * 3600)
    parser.add_argument("--dry-run", action="store_true", help="print the plan only")
    args = parser.parse_args(argv)
    if args.max_cycles is None:
        args.max_cycles = 1_000_000 if args.sample else 400_000_000

    target = BACKENDS[args.backend]
    image_dir = (REPO_ROOT / args.image_dir).resolve()
    output = (REPO_ROOT / (args.output or f"workdir/perf/{args.backend}")).resolve()
    workdir = (REPO_ROOT / "workdir").resolve()
    for path in (image_dir, output):
        if workdir not in path.parents and path != workdir:
            raise SystemExit(f"error: {path} must be below {workdir}")
    binary = REPO_ROOT / f"workdir/verilator/{target}/obj/{target}_sim"
    if args.dry_run:
        print(json.dumps({"target": target, "image_dir": str(image_dir), "output": str(output),
                          "binary": str(binary), "frames": args.frames,
                          "max_cycles": args.max_cycles, "sample": args.sample}, indent=2))
        return 0

    manifest_path = image_dir / "manifest.json"
    if not (args.reuse_image and manifest_path.is_file()):
        from src.nand2doom.tools.n2d_doom import build
        build(image_dir, REPO_ROOT, None)
    manifest = json.loads(manifest_path.read_text())
    subprocess.run([sys.executable, "tools/build/build.py", "compile", target],
                   cwd=REPO_ROOT, check=True)
    output.mkdir(parents=True, exist_ok=True)
    (output / "preload.txt").write_text("\n".join(preload_lines(image_dir, manifest)) + "\n")
    (output / "uart.txt").write_text("".join(f"{token:x}\n" for token in uart_tokens()))
    report = output / "report.txt"
    plusargs = [f"+preload={output / 'preload.txt'}", f"+uart={output / 'uart.txt'}",
                f"+report={report}", f"+frames={args.frames}", f"+max_cycles={args.max_cycles}",
                f"+ppm_dir={output}"]
    if args.sample:
        plusargs.append("+sample=1")
    if args.trace_cycles:
        start, _, end = args.trace_cycles.partition(":")
        plusargs += [f"+trace={output / 'trace.txt'}", f"+trace_start={int(start)}",
                     f"+trace_end={int(end)}"]
    started = time.monotonic()
    run = subprocess.run([str(binary), *plusargs], cwd=REPO_ROOT, timeout=args.timeout)
    wall = time.monotonic() - started
    result = parse_report(report.read_text())
    summary = summarize(result)
    summary["backend"] = args.backend
    summary["wall_seconds"] = round(wall, 1)
    if result["done"]:
        total = result["done"]["run_cycles"]
        summary["sim_cycles_per_second"] = round(total / wall) if wall else None
    summary["image_sha256"] = manifest["segments"][0]["sha256"]
    _png(output)
    errors = check(result, args.expect_scene_crc, args.expect_scene_vga_crc)
    if run.returncode != 0:
        errors.append(f"simulator exit status {run.returncode}")
    (output / "summary.json").write_text(json.dumps(
        {"summary": summary, "result": result, "errors": errors}, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    for error in errors:
        print(f"error: {error}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
