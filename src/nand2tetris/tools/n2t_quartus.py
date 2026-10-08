#!/usr/bin/env python3
"""Quartus flow for the nand2tetris DE2-115 board (wiki/src/nand2tetris/fpga/DE2-115.md).

`stage` copies the checked-in project and its source closure to a fresh
directory below `workdir/`, keeping repository-relative paths so the QSF is
used unchanged, and writes the program ROM as `hack_rom.mif` (the board
top's `ROM_INIT_FILE`) from a `rom.hex` built by `n2t_build.py`, word for
word through the shared `rom_image.py`. `compile` runs the full Quartus
flow and reviews fit, timing, warnings and the per-instance
`INTEL_DEVICE_FAMILY` override. `update_mif` re-targets the compiled design
to a new program with `quartus_cdb --update_mif` and `quartus_asm`, no
re-fit. `program` configures the board over the USB-Blaster with
`quartus_pgm`. Each action holds its locks (the same files as the shell
`flock` convention) for its whole transaction: project inputs, the vendor
tools in an owned process group that a timeout kills completely, and the
artifact hashes and records. Lock waits never count against a tool's timeout
or measured time. The Quartus lock is held on every host; the heavy lock only
for synthesis and the MIF update on the board host, because the WSL build
host has no heavy lock (see `lock_paths`). Programming holds only the Quartus
lock (firstmate decision, see `program`).
The CLI exposes the same three actions; `--dry-run` prints the commands.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
try:
    import fcntl
except ImportError:  # Native Windows uses the explicitly selected trial worker.
    fcntl = None
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools/build"))
sys.path.insert(0, str(ROOT / "tools/host"))
import host_check  # noqa: E402
import rom_image  # noqa: E402
from src.nand2tetris.tools import n2t_build  # noqa: E402

PROJECT = "hack_de2_115"
FPGA = "src/nand2tetris/fpga"                       # the QSF directory, repository-relative
ROM_MIF = "hack_rom.mif"                            # hack_de2_115's ROM_INIT_FILE default
ROM_WIDTH, ROM_DEPTH = 16, 32768
DEFAULT_SOURCES = (ROOT / "src/nand2tetris/sw/tetris", ROOT / "src/nand2tetris/sw/os")
QUARTUS_BIN = Path(os.environ.get("QUARTUS_BIN", str(Path.home() / "intelFPGA_lite/25.1/quartus/bin")))
# The Quartus lock keeps this tool's synthesis/MIF-update/programming transactions
# on one staged project from interleaving (correctness, every host). The heavy lock
# is the board host's compute-pressure queue; the WSL build host has none.
HEAVY_LOCK, QUARTUS_LOCK = "/tmp/n2l-heavy.lock", "/tmp/n2l-quartus.lock"
COMPILE_TIMEOUT, UPDATE_TIMEOUT, PROGRAM_TIMEOUT = 3600, 900, 120
PROGRAM_OK = ("Configuration succeeded", "Successfully performed operation(s)")
FAMILY_INSTANCES = ("n2a_rom:u_rom", "n2a_sync_ram:u_ram", "n2a_tdp_ram:u_screen")


class QuartusError(RuntimeError):
    """A step failed; the message names the step and its log."""


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ----------------------------------------------------------------- staging

def project_files() -> list[str]:
    """Repository-relative files the QSF needs: the project files, every
    SYSTEMVERILOG_FILE/SDC_FILE and the `include closure (root-relative)."""
    qsf = ROOT / FPGA / f"{PROJECT}.qsf"
    files = [f"{FPGA}/{PROJECT}.qsf", f"{FPGA}/{PROJECT}.qpf"]
    for match in re.finditer(r"^set_global_assignment -name (?:SYSTEMVERILOG_FILE|SDC_FILE) (\S+)$",
                             qsf.read_text(), re.M):
        files.append(Path(os.path.normpath(f"{FPGA}/{match[1]}")).as_posix())
    pending = list(files)
    while pending:
        text = (ROOT / pending.pop()).read_text()
        for include in re.findall(r'`include\s+"([^"]+)"', re.sub(r"//[^\n]*", "", text)):
            if include not in files:
                files.append(include)
                pending.append(include)
    return files


def fresh_output(path: Path | str) -> Path:
    out = n2t_build.output_dir(path)
    if out.exists():
        raise QuartusError(f"{out} exists; choose a fresh output directory")
    return out


def build_rom(sources: list[Path], output: Path) -> Path:
    """The program's `rom.hex`: a single `.hex` source is used as is, anything
    else is built by n2t_build into output/program/."""
    if len(sources) == 1 and sources[0].suffix == ".hex":
        return sources[0]
    try:
        return n2t_build.build(sources, output / "program")["rom"]
    except n2t_build.BuildError as error:
        raise QuartusError(f"program build: {error}") from None


def write_mif(project_dir: Path, rom_hex: Path) -> dict:
    """Convert rom.hex to the staged hack_rom.mif (exact, round-trip checked)."""
    try:
        text, record = rom_image.convert_hex_to_mif(rom_image.read_text_exact(rom_hex), ROM_WIDTH, ROM_DEPTH)
    except rom_image.RomImageError as error:
        raise QuartusError(f"{rom_hex}: {error}") from None
    mif = project_dir / ROM_MIF
    mif.write_bytes(text.encode("ascii"))  # Canonical generated bytes on both hosts.
    return dict(record, rom_hex=str(rom_hex), mif=str(mif))


def stage(output: Path | str, rom_hex: Path) -> dict:
    """Copy the project closure below `output` (which must not hold a staged
    project yet) and write the ROM MIF. Returns the staging record (also
    written to output/stage.json)."""
    out = n2t_build.output_dir(output)
    if (out / FPGA).exists():
        raise QuartusError(f"{out / FPGA} exists; choose a fresh output directory")
    files = {}
    for name in project_files():
        target = out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
        files[name] = sha256(target)
    project_dir = out / FPGA
    record = {"project": PROJECT, "project_dir": str(project_dir), "files": files,
              "rom": write_mif(project_dir, rom_hex)}
    (out / "stage.json").write_text(json.dumps(record, indent=1) + "\n")
    return record


# ------------------------------------------------------------- vendor runs

def quartus_argv(tool: str, *args: str) -> list[str]:
    return [str(QUARTUS_BIN / tool), *args]


def build_host() -> bool:
    """True on the WSL build host (wiki/bkm/bkm_host.md), which has no heavy lock."""
    return host_check.is_wsl(host_check.Host())


def lock_paths(heavy: bool, wsl: bool | None = None) -> list[str]:
    """The locks an action holds: Quartus always; heavy for synthesis and the
    MIF update, on the board host only. `wsl` defaults to `build_host()`."""
    wsl = build_host() if wsl is None else wsl
    return [HEAVY_LOCK, QUARTUS_LOCK] if heavy and not wsl else [QUARTUS_LOCK]


@contextmanager
def locked(heavy: bool = True, wsl: bool | None = None):
    """Hold the locks (same files as the shell `flock` convention) for the
    vendor runs inside, so a wait for another job never counts against a
    tool's timeout or measured time."""
    handles = [open(path, "a") for path in lock_paths(heavy, wsl)]  # noqa: SIM115
    try:
        for handle in handles:
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        for handle in reversed(handles):
            handle.close()  # closing releases the flock


def commands(action: str, wsl: bool | None = None) -> list[list[str]]:
    """The vendor commands an action runs, in order, with their locks as the
    equivalent shell `flock` prefix (the dry-run plan)."""
    heavy = action != "program"
    prefix = [word for path in lock_paths(heavy, wsl) for word in ("flock", path)]
    return [prefix + argv for argv in {
        "build": [quartus_argv("quartus_sh", "--flow", "compile", PROJECT)],
        "update": [quartus_argv("quartus_cdb", PROJECT, "--update_mif"), quartus_argv("quartus_asm", PROJECT)],
        "program": [quartus_argv("jtagconfig"),
                    quartus_argv("quartus_pgm", "-c", "<cable>", "-m", "jtag", "-o", "p;<sof>@1")],
    }[action]]


def run(argv: list[str], cwd: Path, log: Path, timeout: float) -> tuple[int, float, str]:
    """Run one command in its own process group with the output appended to
    `log`; (rc, seconds, output). On timeout the whole group (quartus_sh's
    map/fit/asm/sta children included) is killed and waited out before this
    returns, so nothing of the tool survives the caller's lock release;
    rc 124 marks the timeout."""
    started = time.monotonic()
    proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True)
    try:
        text, _ = proc.communicate(timeout=timeout)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        kill_group(proc)
        text, _ = proc.communicate()
        rc, text = 124, text + f"\n[timeout after {timeout} s]\n"
    with log.open("a") as stream:
        stream.write(f"$ {' '.join(argv)}\n{text}")
    return rc, time.monotonic() - started, text


def kill_group(proc: subprocess.Popen, grace: float = 10) -> None:
    """SIGKILL the tool's process group (its pid, it leads a new session), reap
    the tool, then wait until no process of the group is left."""
    deadline = time.monotonic() + grace
    os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()   # the leader is reaped here; orphaned descendants are reaped by init
    while True:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            return   # the group is empty: every descendant is gone
        if time.monotonic() > deadline:
            raise QuartusError(f"process group {proc.pid} still has members after SIGKILL")
        time.sleep(0.05)


def check(step: str, rc: int, log: Path) -> None:
    if rc != 0:
        raise QuartusError(f"{step} exited {rc}; see {log}")


# ------------------------------------------------------------------ review

def tables(text: str) -> list[tuple[str, list[list[str]]]]:
    """Quartus report tables as (title, rows): every `;` row below the title
    in order, cells stripped; a table's header row, when it has one, is rows[0]."""
    out = []
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("; ") and line.count(";") == 2 and index + 1 < len(lines) and lines[index + 1].startswith("+-"):
            rows = []
            for row in lines[index + 2:]:
                if row.startswith(";"):
                    rows.append([cell.strip() for cell in row.strip(";").split(";")])
                elif not row.startswith("+"):
                    break
            out.append((line.strip("; ").strip(), rows))
    return out


def review(project_dir: Path, log_text: str) -> dict:
    """Fit resources, worst slack per timing check, Fmax, the INTEL_DEVICE_FAMILY
    each common memory instance received, and the distinct warnings."""
    reports = project_dir / "output_files"
    fit = (reports / f"{PROJECT}.fit.rpt").read_text(errors="replace")
    sta = (reports / f"{PROJECT}.sta.rpt").read_text(errors="replace")
    mapped = (reports / f"{PROJECT}.map.rpt").read_text(errors="replace")
    resources = {}
    for title, rows in tables(fit):
        if title in ("Fitter Summary", "Fitter Resource Usage Summary"):
            for row in rows:
                if len(row) >= 2 and row[0] in ("Total logic elements", "Total registers", "Total memory bits",
                                                "M9Ks", "Total PLLs", "Total pins"):
                    resources.setdefault(row[0], row[1])
    slack, fmax = {}, {}
    for title, rows in tables(sta):
        match = re.fullmatch(r"(Slow|Fast) .* Model (Setup|Hold|Recovery|Removal|Minimum Pulse Width) Summary", title)
        if match and rows and rows[0][:2] == ["Clock", "Slack"]:
            for row in rows[1:]:
                key = match[2]
                slack[key] = min(slack.get(key, float("inf")), float(row[1]))
        if title.endswith("Model Fmax Summary") and rows and rows[0][:3] == ["Fmax", "Restricted Fmax", "Clock Name"]:
            for row in rows[1:]:
                fmax[row[2]] = min(fmax.get(row[2], row[0]), row[0], key=lambda s: float(s.split()[0]))
    family = {}
    for title, rows in tables(mapped):
        match = re.fullmatch(r"Parameter Settings for (?:User|Inferred) Entity Instance: (.+)", title)
        if match and rows and rows[0][:2] == ["Parameter Name", "Value"]:
            for row in rows[1:]:
                if row[0] == "INTEL_DEVICE_FAMILY":
                    family[match[1].split("|")[-1]] = row[1]
    # Quartus indents nested diagnostics (`    Warning (13410): ...` under 13024).
    diagnostics = [line.strip() for line in log_text.splitlines()]
    warnings = sorted({line.split(":")[0] for line in diagnostics
                       if line.startswith(("Warning (", "Critical Warning ("))})
    return {"resources": resources, "worst_slack_ns": slack, "fmax": fmax, "intel_device_family": family,
            "family_override_applied": all(family.get(name) == "Cyclone IV E" for name in FAMILY_INSTANCES),
            "timing_met": bool(slack) and min(slack.values()) >= 0,
            "warnings": warnings,
            "critical_warnings": sum(line.startswith("Critical Warning (") for line in diagnostics)}


# ----------------------------------------------------------------- actions

def compile(project_dir: Path | str, timeout: float = COMPILE_TIMEOUT) -> dict:  # noqa: A001
    """Full flow in the staged project; returns the review (also compile.json)."""
    project_dir = Path(project_dir)
    log = project_dir / "compile.log"
    with locked():   # the whole transaction: tool, then the artifacts it produced
        rc, seconds, text = run(quartus_argv("quartus_sh", "--flow", "compile", PROJECT), project_dir, log, timeout)
        check("quartus_sh --flow compile", rc, log)
        sof = project_dir / "output_files" / f"{PROJECT}.sof"
        result = {"seconds": round(seconds, 1), "sof": str(sof), "sof_sha256": sha256(sof), "log": str(log),
                  **review(project_dir, text)}
        (project_dir / "compile.json").write_text(json.dumps(result, indent=1) + "\n")
    return result


def update_mif(project_dir: Path | str, rom_hex: Path, timeout: float = UPDATE_TIMEOUT) -> dict:
    """New program into the compiled design: rewrite the MIF, update the
    database, re-assemble. Returns the record (also update.json)."""
    project_dir = Path(project_dir)
    if not (project_dir / "output_files" / f"{PROJECT}.sof").is_file():
        raise QuartusError(f"{project_dir}: compile first")
    log = project_dir / "update.log"
    with locked():   # the whole transaction: MIF and log, tools, then the SOF and record
        rom = write_mif(project_dir, rom_hex)
        log.write_text("")
        rc, cdb_seconds, _ = run(quartus_argv("quartus_cdb", PROJECT, "--update_mif"), project_dir, log, timeout)
        check("quartus_cdb --update_mif", rc, log)
        rc, asm_seconds, _ = run(quartus_argv("quartus_asm", PROJECT), project_dir, log, timeout)
        check("quartus_asm", rc, log)
        sof = project_dir / "output_files" / f"{PROJECT}.sof"
        result = {"seconds": round(cdb_seconds + asm_seconds, 1), "sof": str(sof), "sof_sha256": sha256(sof),
                  "rom": rom, "log": str(log)}
        (project_dir / "update.json").write_text(json.dumps(result, indent=1) + "\n")
    return result


def detect_cable(log: Path, timeout: float = 30) -> str:
    """The first USB-Blaster cable jtagconfig lists (caller holds the lock)."""
    rc, _, text = run(quartus_argv("jtagconfig"), log.parent, log, timeout)
    check("jtagconfig", rc, log)
    match = re.search(r"^1\) (.+)$", text, re.M)
    if not match:
        raise QuartusError(f"jtagconfig lists no cable; see {log}")
    return match[1].strip()


def program(sof: Path | str, cable: str | None = None, timeout: float = PROGRAM_TIMEOUT) -> dict:
    """Configure device 1 on the chain with the SOF (SRAM, not persistent).
    Returns the record (also program.json beside the SOF's project)."""
    sof = Path(sof).resolve()
    if not sof.is_file():
        raise QuartusError(f"{sof}: no such SOF")
    out = sof.parent.parent   # output_files/ sits in the project directory
    log = out / "program.log"
    # Firstmate decision: programming holds only the Quartus lock. It is a
    # seconds-long JTAG action with no build memory, and the heavy queue can
    # exceed half an hour (wiki/src/nand2tetris/fpga/DE2-115.md, Build flow).
    with locked(heavy=False):   # the whole transaction: log, cable, tool, then the record
        log.write_text("")
        cable = cable or detect_cable(log)
        argv = quartus_argv("quartus_pgm", "-c", cable, "-m", "jtag", "-o", f"p;{sof}@1")
        rc, seconds, text = run(argv, out, log, timeout)
        if rc != 0 or not any(marker in text for marker in PROGRAM_OK):
            raise QuartusError(f"quartus_pgm exited {rc} without a success line; see {log}")
        result = {"seconds": round(seconds, 1), "sof": str(sof), "sof_sha256": sha256(sof), "cable": cable, "log": str(log)}
        (out / "program.json").write_text(json.dumps(result, indent=1) + "\n")
    return result


# --------------------------------------------------------------------- CLI

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=("build", "update", "program"),
                        help="build: stage + full compile; update: new program MIF into the compiled design; "
                             "program: configure the board with the SOF")
    parser.add_argument("sources", type=Path, nargs="*",
                        help="program sources for n2t_build.py, or one rom.hex (default: Tetris + OS)")
    parser.add_argument("-o", "--output", type=Path, required=True,
                        help="run directory below workdir/ (fresh for build, the build's for update/program)")
    parser.add_argument("--cable", help="program: the jtagconfig cable name (default: the first listed)")
    parser.add_argument("--dry-run", action="store_true", help="print the vendor commands and exit")
    parser.add_argument("--native-windows", action="store_true",
                        help="opt-in compute-only Windows build trial; never programming")
    parser.add_argument("--quartus-bin", type=Path,
                        help="native trial: explicit pinned Quartus bin64 directory")
    parser.add_argument("--timeout-seconds", type=float, default=COMPILE_TIMEOUT,
                        help="native trial: one finite bound per vendor invocation; no retry")
    parser.add_argument("--check-tools", action="store_true",
                        help="native trial: bounded version/device inventory only")
    parser.add_argument("--source-checkpoint", help="native build: explicit agreed product commit (40 hex digits)")
    args = parser.parse_args(argv)
    if args.native_windows:
        from src.nand2tetris.tools import n2t_quartus_windows as native
        try:
            return native.main(args, sys.modules[__name__])
        except (OSError, ValueError, QuartusError) as error:
            print(f"n2t_quartus: {error}", file=sys.stderr)
            for note in getattr(error, "__notes__", ()):
                print(f"n2t_quartus: {note}", file=sys.stderr)
            return 2
    if os.name == "nt":
        parser.error("Windows requires --native-windows (compute-only trial)")
    if args.check_tools or args.quartus_bin or args.source_checkpoint:
        parser.error("--check-tools/--quartus-bin/--source-checkpoint require --native-windows")
    if args.dry_run:
        for command in commands(args.action):
            print(" ".join(command))
        return 0
    sources = args.sources or list(DEFAULT_SOURCES)
    project_dir = args.output / FPGA
    try:
        if args.action == "build":
            out = fresh_output(args.output)
            rom = build_rom(sources, out)
            stage(out, rom)
            result = compile(project_dir)
        elif args.action == "update":
            result = update_mif(project_dir, build_rom(sources, args.output / f"update-{int(time.time())}"))
        else:
            result = program(project_dir / "output_files" / f"{PROJECT}.sof", args.cable)
    except (OSError, QuartusError) as error:
        print(f"n2t_quartus: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
