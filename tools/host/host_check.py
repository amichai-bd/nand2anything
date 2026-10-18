#!/usr/bin/env python3
"""Report whether this host can run the repository's Verilator simulation and
Quartus synthesis flows, on native Linux or WSL2, and print the exact fix for
each gap. `check` never mutates the host; `quartus-shims` only writes
forwarders for a Windows Quartus install into an explicit directory.

Contract: wiki/tools/host/SPEC.md. Pinned facts: cfg/host.json.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
import glob as globmod
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import sysconfig

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "cfg/host.json"
SHIM_MARKER = "# n2a quartus-wsl shim"
PROBE_TIMEOUT = 120


@dataclass
class Item:
    name: str
    status: str  # PASS, FAIL or WARN; only FAIL makes `check` exit nonzero
    detail: str
    fix: list[str] = field(default_factory=list)


class Host:
    """The real host; tests substitute a fake with the same methods."""

    def __init__(self, env=None):
        self.env = dict(os.environ if env is None else env)

    def which(self, name: str) -> str | None:
        return shutil.which(name, path=self.env.get("PATH"))

    def run(self, argv: list[str]) -> tuple[int, str]:
        try:
            done = subprocess.run(argv, capture_output=True, text=True, timeout=PROBE_TIMEOUT,
                                  env=self.env, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as error:
            return 127, f"{type(error).__name__}: {error}"
        return done.returncode, done.stdout + done.stderr

    def glob(self, pattern: str) -> list[str]:
        return sorted(globmod.glob(os.path.expanduser(pattern)))

    def is_file(self, path: str) -> bool:
        return os.path.isfile(os.path.expanduser(path))

    def osrelease(self) -> str:
        try:
            return Path("/proc/sys/kernel/osrelease").read_text(encoding="ascii").strip()
        except OSError:
            return ""

    def os_ids(self) -> set[str]:
        """ID and ID_LIKE of /etc/os-release, e.g. {'ubuntu', 'debian'} or {'arch'}."""
        try:
            text = Path("/etc/os-release").read_text(encoding="utf-8")
        except OSError:
            return set()
        ids = set()
        for line in text.splitlines():
            key, _, value = line.partition("=")
            if key in ("ID", "ID_LIKE"):
                ids.update(value.strip().strip('"').split())
        return ids

    def module_available(self, name: str) -> bool:
        return importlib.util.find_spec(name) is not None

    def python_version(self) -> tuple[int, int]:
        return sys.version_info[:2]

    def dist_version(self, name: str) -> str | None:
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            return None

    def externally_managed(self) -> bool:
        return Path(sysconfig.get_path("stdlib"), "EXTERNALLY-MANAGED").is_file()


def load_config(path: Path = CONFIG) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def is_wsl(host) -> bool:
    return "microsoft" in host.osrelease().lower() or "WSL_DISTRO_NAME" in host.env


def pins(requirements: Path) -> dict[str, str]:
    """`name==version` lines of a requirements file."""
    found = {}
    for line in requirements.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"\s*([A-Za-z0-9_.-]+)==([^\s#]+)\s*(#.*)?", line)
        if match:
            found[match.group(1).lower()] = match.group(2)
    return found


def is_arch(host) -> bool:
    return "arch" in host.os_ids()


def system_install(host, apt: str, pacman: str) -> str:
    """The distribution package command: pacman on Arch (Omarchy), apt elsewhere (Ubuntu/WSL2)."""
    return f"sudo pacman -S --needed {pacman}" if is_arch(host) else f"sudo apt install {apt}"


def check_host_kind(host) -> Item:
    kind = "WSL2" if is_wsl(host) else "native Linux"
    return Item("host", "PASS", f"{kind} ({host.osrelease() or 'unknown kernel'})")


def check_python(host, cfg) -> Item:
    want = tuple(int(part) for part in cfg["python_minimum"].split("."))
    have = host.python_version()
    text = ".".join(map(str, have))
    if have >= want:
        return Item("python", "PASS", f"Python {text}")
    return Item("python", "FAIL", f"Python {text} is older than {cfg['python_minimum']}",
                [f"install Python {cfg['python_minimum']} or newer as python3"])


def check_pillow(host, cfg) -> Item:
    # Image encoding in the nand2doom frame decoder and nand2linux capture tools.
    have = host.dist_version("pillow")
    if have:
        return Item("pillow", "PASS", f"Pillow {have}")
    flag = " --break-system-packages" if host.externally_managed() else ""
    return Item("pillow", "WARN", "Pillow not installed; frame decode and capture image encoding fail",
                [f"python3 -m pip install --user{flag} pillow=={cfg['pillow_baseline']}   "
                 f"# or: {system_install(host, 'python3-pil', 'python-pillow')}"])


def check_zstd(host, cfg) -> Item:
    # nand2doom .deb extraction of data.tar.zst imports the Python 3.14 standard-library compression.zstd.
    want = tuple(int(part) for part in cfg["python_zstd"].split("."))
    have = host.python_version()
    if have >= want:
        return Item("python-zstd", "PASS", f"Python {'.'.join(map(str, have))} provides compression.zstd")
    return Item("python-zstd", "WARN",
                f"Python {'.'.join(map(str, have))} lacks compression.zstd (needs {cfg['python_zstd']}); "
                "nand2doom .deb data.tar.zst extraction fails",
                [f"install Python {cfg['python_zstd']} and run those tools with it"])


def check_git_lfs(host) -> Item:
    resolved = host.which("git-lfs")
    if resolved is None:
        return Item("git-lfs", "FAIL", "git-lfs not found; worktree checkout fails on LFS-filtered paths",
                    [f"{system_install(host, 'git-lfs', 'git-lfs')} && git lfs install   "
                     "# or a verified release binary in ~/.local/bin"])
    rc, text = host.run([resolved, "version"])
    if rc != 0:
        return Item("git-lfs", "FAIL", f"git-lfs version failed: {text.strip()[:200]}",
                    ["reinstall git-lfs"])
    return Item("git-lfs", "PASS", text.strip().splitlines()[0])


def check_cocotb(host, cfg, root: Path = ROOT) -> Item:
    requirements = cfg["dv_requirements"]
    want = pins(root / requirements).get("cocotb")
    have = host.dist_version("cocotb")
    if want and have == want:
        return Item("cocotb", "PASS", f"cocotb {have} (pinned in {requirements})")
    flag = " --break-system-packages" if host.externally_managed() else ""
    fix = [f"python3 -m pip install --user{flag} -r {requirements}"]
    if have is None:
        return Item("cocotb", "FAIL", f"cocotb not installed; {requirements} pins {want}", fix)
    return Item("cocotb", "FAIL", f"cocotb {have} installed; {requirements} pins {want}", fix)


def shell_path(path: str) -> str:
    """A configured `~/...` path spelled so it expands inside printed commands."""
    return "$HOME" + path[1:] if path.startswith("~/") else path


def verilator_build_fix(cfg) -> list[str]:
    version = cfg["verilator"]["version"]
    prefix = shell_path(cfg["verilator"]["prefix"])
    return [
        f"git clone --depth 1 --branch v{version} {cfg['verilator']['repository']} verilator-src",
        f"cd verilator-src && autoconf && ./configure --prefix={prefix} && make -j$(nproc) && make install",
        f"export VERILATOR={prefix}/bin/verilator   # add to ~/.bashrc",
    ]


def check_verilator(host, cfg) -> Item:
    # Same resolution order as tools/build/build.py find_verilator().
    candidate = host.env.get("VERILATOR") or "verilator"
    resolved = host.which(os.path.expanduser(candidate))
    want = cfg["verilator"]["version"]
    if resolved is None:
        return Item("verilator", "FAIL", f"'{candidate}' not found (VERILATOR, then PATH)",
                    verilator_build_fix(cfg))
    rc, text = host.run([resolved, "--version"])
    match = re.search(r"Verilator (\d+\.\d+)", text)
    if rc != 0 or match is None:
        return Item("verilator", "FAIL", f"{resolved} --version failed: {text.strip()[:200]}",
                    verilator_build_fix(cfg))
    if match.group(1) != want:
        return Item("verilator", "FAIL",
                    f"Verilator {match.group(1)} at {resolved}; the repository pins {want} "
                    "(older releases cannot build the pinned cocotb runner)",
                    verilator_build_fix(cfg))
    return Item("verilator", "PASS", f"Verilator {want} at {resolved}")


def windows_quartus_bins(host, cfg) -> list[str]:
    found = []
    for pattern in cfg["quartus"]["windows_bin_globs"]:
        found += [path for path in host.glob(pattern) if host.is_file(f"{path}/quartus_sh.exe")]
    return found


def quartus_fix(host, cfg) -> list[str]:
    """The canonical native install first; Windows shims only as the WSL2 fallback."""
    root = cfg["quartus"]["native_root"]
    native = shell_path(root)
    export = (f'export PATH="{native}/bin:$PATH" QUARTUS_BIN={native}/bin '
              f'QUARTUS_ROOTDIR={native}   # add to ~/.bashrc')
    if host.is_file(f"{root}/bin/quartus_sh"):
        return [export]
    fix = [f"install Quartus Prime Lite {cfg['quartus']['release']} for Linux into "
           f"{shell_path(str(Path(root).parent))} (host setup BKM: wiki/bkm/bkm_host.md), then:", export]
    windows = windows_quartus_bins(host, cfg) if is_wsl(host) else []
    if windows:
        shim_dir = shell_path(cfg["quartus"]["shim_dir"])
        fix.append(f"fallback only: python3 tools/host/host_check.py quartus-shims --source {windows[0]} "
                   f'--dir {shim_dir} && export PATH="{shim_dir}:$PATH" QUARTUS_BIN={shim_dir}')
    return fix


def quartus_version(host, executable: str) -> str | None:
    rc, text = host.run([executable, "--version"])
    match = re.search(r"Version (\S+)", text)
    return match.group(1) if rc == 0 and match else None


def check_quartus_executable(host, cfg, name: str, candidate: str, source: str, fix: list[str]) -> Item:
    resolved = host.which(os.path.expanduser(candidate))
    release = cfg["quartus"]["release"]
    if resolved is None:
        native = cfg["quartus"]["native_root"]
        if host.is_file(f"{native}/bin/quartus_sh"):
            where = f"the native install at {native} is not on PATH"
        elif windows_quartus_bins(host, cfg) and is_wsl(host):
            where = "only a Windows install was found; install Quartus natively (shims are the fallback)"
        else:
            where = "no install found"
        return Item(name, "FAIL", f"'{candidate}' not found ({source}); {where}", fix)
    version = quartus_version(host, resolved)
    if version is None:
        return Item(name, "FAIL", f"{resolved} --version failed", fix)
    if not version.startswith(release):
        return Item(name, "FAIL", f"Quartus {version} at {resolved}; the repository uses {release}", fix)
    return Item(name, "PASS", f"Quartus {version} at {resolved}")


def check_quartus(host, cfg) -> list[Item]:
    # nand2linux runs bare quartus_* names from PATH, so PATH is required even
    # when nand2doom's QUARTUS_SH override is set; that override is checked on its own.
    items = [check_quartus_executable(host, cfg, "quartus", "quartus_sh", "PATH", quartus_fix(host, cfg))]
    override = host.env.get("QUARTUS_SH")
    if override:
        items.append(check_quartus_executable(host, cfg, "quartus-sh", override, "QUARTUS_SH",
                                              ["unset QUARTUS_SH, or point it at a working quartus_sh"]))
    return items


def check_quartus_bin(host, cfg) -> Item:
    # nand2tetris resolves tools as QUARTUS_BIN/<tool>, defaulting to a native install.
    default = f"{cfg['quartus']['native_root']}/bin"
    directory = host.env.get("QUARTUS_BIN") or default
    if host.is_file(f"{directory}/quartus_sh"):
        return Item("quartus-bin", "PASS", f"QUARTUS_BIN tools at {directory}")
    return Item("quartus-bin", "WARN", f"no quartus_sh in QUARTUS_BIN ({directory}); the nand2tetris flow will fail",
                [f"export QUARTUS_BIN=<directory holding quartus_sh>   # e.g. {shell_path(cfg['quartus']['shim_dir'])}"])


def check_quartus_rootdir(host, cfg) -> Item:
    # nand2linux JTAG staging copies libraries/megafunctions/sld_hub.vhd from here.
    root = host.env.get("QUARTUS_ROOTDIR")
    if root and host.is_file(f"{root}/libraries/megafunctions/sld_hub.vhd"):
        return Item("quartus-rootdir", "PASS", f"QUARTUS_ROOTDIR={root}")
    suggestion = shell_path(cfg["quartus"]["native_root"])
    windows = windows_quartus_bins(host, cfg) if is_wsl(host) else []
    if windows and not host.is_file(f"{cfg['quartus']['native_root']}/bin/quartus_sh"):
        suggestion = f"{suggestion}   # Windows-only fallback: {Path(windows[0]).parent}"
    return Item("quartus-rootdir", "WARN",
                "QUARTUS_ROOTDIR unset or lacks libraries/megafunctions/sld_hub.vhd; JTAG designs cannot stage it",
                [f"export QUARTUS_ROOTDIR={suggestion}   # add to ~/.bashrc"])


def release(text: str | None) -> tuple[int, ...]:
    """The leading numeric release of a version string ('3.14.5' -> (3, 14, 5)); () when unknown."""
    match = re.match(r"\d+(?:\.\d+)*", text or "")
    return tuple(int(part) for part in match.group(0).split(".")) if match else ()


def pinned(entry: dict) -> str:
    """The pip requirement for a module with a minimum: at least that release, below the next major."""
    major = release(entry["minimum"])[0]
    return f"'{entry['pip']}>={entry['minimum']},<{major + 1}'"


def check_level0_modules(host, cfg) -> Item:
    # Imported unconditionally by level0 regression tests (the merge gate).
    modules = cfg["level0_python_modules"]
    missing = [name for name in modules if not host.module_available(name)]
    # A module with a declared minimum must report a release at least that high (unknown is too old).
    old = {name: host.dist_version(modules[name]["pip"]) for name in modules
           if name not in missing and "minimum" in modules[name]
           and release(host.dist_version(modules[name]["pip"])) < release(modules[name]["minimum"])}
    if not missing and not old:
        return Item("level0-python", "PASS", f"modules present: {', '.join(modules)}")
    problems = []
    fixes = []
    # Distribution packages serve unversioned modules; one with a minimum is pinned through pip,
    # because the distributions can lag it (Ubuntu 24.04 and Arch ship older aiohttp).
    packaged = [name for name in missing if "minimum" not in modules[name]]
    if missing:
        problems.append(f"missing Python modules {', '.join(missing)}")
    if packaged:
        apt = " ".join(modules[name]["apt"] for name in packaged)
        pacman = " ".join(modules[name]["pacman"] for name in packaged)
        pip = " ".join(modules[name]["pip"] for name in packaged)
        fixes += [system_install(host, apt, pacman), f"# or: python3 -m pip install --user {pip}"]
    if old:
        problems.append("too old: " + ", ".join(
            f"{name} {version or 'unknown version'} < {modules[name]['minimum']}" for name, version in old.items()))
    pins = [pinned(modules[name]) for name in modules if name in old or name in missing and name not in packaged]
    if pins:
        flag = " --break-system-packages" if host.externally_managed() else ""
        fixes.append(f"python3 -m pip install --user{flag} {' '.join(pins)}")
    return Item("level0-python", "FAIL", "; ".join(problems) + " (imported by level0 tests)", fixes)


def tool_version_line(host, executable: str) -> tuple[str | None, str]:
    resolved = host.which(os.path.expanduser(executable))
    if resolved is None:
        return None, ""
    rc, text = host.run([resolved, "--version"])
    lines = text.strip().splitlines()
    return resolved, (lines[0] if rc == 0 and lines else "")


def check_build_tools(host) -> Item:
    # Verilator models and host-side tests compile with the system make and C/C++ compilers.
    missing = [name for name in ("make", "cc", "c++") if host.which(name) is None]
    if not missing:
        return Item("build-tools", "PASS", "make, cc, c++ present")
    return Item("build-tools", "FAIL", f"missing {', '.join(missing)}; Verilator and host-side tests cannot build",
                [system_install(host, "build-essential", "base-devel")])


def check_software_tools(host) -> Item:
    # The nand2linux Buildroot image (linux_software.py) runs cpio and patch.
    missing = [name for name in ("cpio", "patch") if host.which(name) is None]
    if not missing:
        return Item("software-tools", "PASS", "cpio, patch present")
    return Item("software-tools", "WARN", f"missing {', '.join(missing)}; the nand2linux Buildroot image cannot build",
                [system_install(host, " ".join(missing), " ".join(missing))])


def check_riscv(host, cfg, root: Path = ROOT) -> Item:
    # Several consumers run the riscv64-unknown-elf-* names directly (no override), so the
    # prefixed names must be on PATH; each first --version line must name the platform.json pin.
    riscv = cfg["riscv"]
    pins = json.loads((root / riscv["pinned_from"]).read_text(encoding="utf-8"))["tools"]
    problems = []
    for tool, pin_key in riscv["tools"].items():
        executable = riscv["prefix"] + tool
        resolved, line = tool_version_line(host, executable)
        if resolved is None:
            problems.append(f"{executable} not found")
        elif pins[pin_key] not in line:
            problems.append(f"{executable} reports {line!r}, needs {pins[pin_key]}")
    if not problems:
        return Item("riscv-gcc", "PASS", f"{riscv['prefix']}{{{','.join(riscv['tools'])}}} GCC {pins['gcc']}, "
                    f"binutils {pins['binutils']}")
    fix = ([f"sudo apt install gcc-riscv64-unknown-elf binutils-riscv64-unknown-elf   # Ubuntu 24.04 ships exactly "
            f"{pins['gcc']}/{pins['binutils']}"] if not is_arch(host) else
           [f"Arch packages are newer than {pins['gcc']}/{pins['binutils']}: export Ubuntu 24.04's "
            f"{riscv['prefix']}<tool> from a distrobox into a directory early on PATH (host setup BKM)"])
    return Item("riscv-gcc", "WARN", "; ".join(problems) + "; nand2linux boot and nand2doom images cannot build", fix)


def check_dtc(host, cfg, root: Path = ROOT) -> Item:
    # nand2linux boot device tree; n2l_boot_build.py takes it through --dtc.
    version = json.loads((root / cfg["riscv"]["pinned_from"]).read_text(encoding="utf-8"))["tools"]["dtc"]
    prefix = cfg["dtc_prefix"]
    for candidate in (f"{prefix}/bin/dtc", "dtc"):
        resolved, line = tool_version_line(host, candidate)
        if resolved and version in line:
            return Item("dtc", "PASS", f"DTC {version} at {resolved} (pass it with --dtc)")
    fix = [f"{system_install(host, 'device-tree-compiler', 'dtc')}   # Arch ships {version}"] if is_arch(host) else [
        f"git clone --depth 1 --branch v{version} https://git.kernel.org/pub/scm/utils/dtc/dtc.git dtc-src",
        f"make -C dtc-src NO_PYTHON=1 NO_YAML=1 install PREFIX={shell_path(prefix)}   # Ubuntu's apt dtc is older"]
    return Item("dtc", "WARN", f"no DTC {version} at {prefix}/bin/dtc or on PATH; nand2linux boot build cannot run", fix)


def run_checks(host, cfg, root: Path = ROOT) -> list[Item]:
    return [check_host_kind(host), check_python(host, cfg), check_zstd(host, cfg), check_git_lfs(host),
            check_build_tools(host), check_cocotb(host, cfg, root), check_level0_modules(host, cfg),
            check_pillow(host, cfg), check_verilator(host, cfg), *check_quartus(host, cfg),
            check_quartus_bin(host, cfg), check_quartus_rootdir(host, cfg), check_riscv(host, cfg, root),
            check_dtc(host, cfg, root), check_software_tools(host)]


def shim_text(executable: str) -> str:
    return f'#!/bin/sh\n{SHIM_MARKER}\nexec "{executable}" "$@"\n'


def write_shims(source: Path, directory: Path, dry_run: bool) -> list[str]:
    """Write one forwarder per quartus_*.exe; refuse to replace a foreign file or
    any symlink, and embed absolute paths so a shim works from any directory."""
    source = source.resolve()
    executables = sorted(source.glob("quartus_*.exe"))
    if not executables:
        raise ValueError(f"no quartus_*.exe in {source}")
    planned = []
    for executable in executables:
        target = directory / executable.stem
        if target.is_symlink():
            raise ValueError(f"refusing to write through symlink {target}")
        if target.exists() and SHIM_MARKER not in target.read_text(encoding="utf-8", errors="replace"):
            raise ValueError(f"refusing to overwrite non-shim file {target}")
        planned.append((target, shim_text(str(executable))))
    if not dry_run:
        directory.mkdir(parents=True, exist_ok=True)
        for target, text in planned:
            target.write_text(text, encoding="utf-8")
            target.chmod(0o755)
    return [str(target) for target, _ in planned]


def main(argv: list[str] | None = None, host=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="report host readiness without changing anything")
    check.add_argument("--json", action="store_true", help="print machine-readable items")
    shims = sub.add_parser("quartus-shims", help="write forwarders for a Windows Quartus under WSL2")
    shims.add_argument("--source", help="Windows quartus/bin64 directory (default: first configured match)")
    shims.add_argument("--dir", required=True, help="directory to write the forwarders into")
    shims.add_argument("--dry-run", action="store_true", help="list the forwarders without writing")
    args = parser.parse_args(argv)
    host = host or Host()
    cfg = load_config()

    if args.command == "check":
        items = run_checks(host, cfg)
        if args.json:
            print(json.dumps([asdict(item) for item in items], indent=2))
        else:
            for item in items:
                print(f"{item.status:<4} {item.name:<16} {item.detail}")
                for line in item.fix:
                    print(f"     fix: {line}")
        failed = [item.name for item in items if item.status == "FAIL"]
        if not args.json:
            print(f"{'NOT READY: ' + ', '.join(failed) if failed else 'READY'}")
        return 1 if failed else 0

    source = args.source or next(iter(windows_quartus_bins(host, cfg)), None)
    if source is None:
        print("error: no Windows Quartus install found; pass --source", file=sys.stderr)
        return 2
    try:
        written = write_shims(Path(source), Path(os.path.expanduser(args.dir)), args.dry_run)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    verb = "would write" if args.dry_run else "wrote"
    print(f"{verb} {len(written)} forwarders in {args.dir} for {source}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
