# Host readiness

One read-only check that a host can run the repository's Verilator (native
and cocotb) simulation and Quartus synthesis before issue work is validated,
plus a WSL2 shim writer. Supported hosts are Ubuntu 24.04 under WSL2 and
native Arch Linux (Omarchy), both with a native Linux Quartus at
`~/intelFPGA_lite/25.1/quartus`. The [host setup BKM](../../bkm/bkm_host.md)
owns inventory and install procedures. The tool installs nothing, edits no
profile, never touches cables or boards and changes no project Quartus flow;
project Quartus staging gaps are project-owned (for example #178).

## Outcomes

1. One command names the host kind and reports every prerequisite PASS, FAIL
   or WARN, exiting nonzero only on FAIL; `--json` for agents.
2. Every FAIL or WARN carries an exact remediation in the host's package
   manager (apt or pacman).
3. On WSL2 with only a Windows Quartus, forwarders let the project flows run
   the Windows binaries unmodified.

## Command line

```text
python3 tools/host/host_check.py check [--json]
python3 tools/host/host_check.py quartus-shims --dir DIR [--source BIN64] [--dry-run]
```

**`check`** prints `STATUS name detail` lines, each followed by zero or more
`fix:` lines, then `READY` or `NOT READY: <failed names>`; exit 1 on any FAIL,
WARN never fails. `--json` prints `{name, status, detail, fix}` objects with
the same exit status. Writes nothing; probes run `<tool> --version` with a
120 s timeout.

**`quartus-shims`** writes an executable POSIX `sh` forwarder
`DIR/quartus_<x>` for every `quartus_<x>.exe` in `--source` (default: the
first `cfg/host.json` Windows glob match containing `quartus_sh.exe`),
resolved to an absolute path so it works from any directory. Each carries
`# n2a quartus-wsl shim` and runs `exec "<source>/quartus_<x>.exe" "$@"`. All
targets are validated first: a symlink (even dangling) or an existing file
without the marker writes nothing and exits 2. Rewriting its own shims is
idempotent; `--dry-run` lists the count; a missing source exits 2.

## Items

Pinned facts come from [`cfg/host.json`](../../../cfg/host.json): minimum
Python, `compression.zstd` Python, Pillow baseline, DV requirements file,
level0 modules with pip/apt/pacman names and an optional minimum release, Verilator version and prefix,
Quartus release, native root, Windows install globs, shim directory, RISC-V
tool names with pins from `src/nand2linux/cfg/platform.json`, DTC prefix.

| Item | Resolution | PASS when | Otherwise |
| --- | --- | --- | --- |
| `host` | `/proc/sys/kernel/osrelease` contains `microsoft`, or `WSL_DISTRO_NAME` set | always (WSL2 or native Linux) | — |
| `python` | running interpreter | ≥ `python_minimum` | FAIL |
| `python-zstd` | running interpreter | ≥ `python_zstd` (`compression.zstd`) | WARN: nand2doom `.deb` `data.tar.zst` extraction |
| `git-lfs` | `PATH` | `git-lfs version` succeeds | FAIL: LFS worktree checkout fails |
| `build-tools` | `make`, `cc`, `c++` | all present | FAIL: `build-essential` / `base-devel` |
| `cocotb` | installed distribution | equals the `cocotb==` pin in `dv_requirements` | FAIL: `pip install --user [--break-system-packages] -r ...` (flag when PEP 668 externally managed) |
| `level0-python` | `importlib.util.find_spec` per `level0_python_modules` key; a key with `minimum` also needs its distribution release at least that (unknown counts as too old) | all present and new enough | FAIL: distribution packages or `pip install --user`; a module with `minimum` (missing or too old) gets only `pip install --user 'NAME>=MINIMUM,<NEXT-MAJOR'`, since the distributions lag it |
| `pillow` | installed distribution | any version | WARN: `pip install --user pillow==<pillow_baseline>` (nand2doom frame decode, nand2linux capture) |
| `verilator` | `VERILATOR`, then `PATH` (as `tools/build/build.py`) | major.minor equals the pin | FAIL: source build of the pinned tag into the prefix plus `export VERILATOR` |
| `quartus` | `quartus_sh` on `PATH` (nand2linux runs bare names; nand2doom falls back to it) | version starts with the release | FAIL: export only if `native_root` is installed; else native install, plus a `fallback only:` shim line on WSL2 with a Windows install |
| `quartus-sh` | only when `QUARTUS_SH` is set (nand2doom override) | resolves and version matches | FAIL: fix or unset; never masks a missing `PATH` entry |
| `quartus-bin` | `QUARTUS_BIN` (nand2tetris default `<native_root>/bin`) | `quartus_sh` there | WARN |
| `quartus-rootdir` | `QUARTUS_ROOTDIR` | `libraries/megafunctions/sld_hub.vhd` there | WARN: nand2linux JTAG staging; suggests `native_root`, Windows install only as fallback |
| `riscv-gcc` | `<prefix><tool>` per `riscv.tools` entry (gcc, objcopy, nm, readelf, objdump) | first `--version` line contains its GCC or binutils pin | WARN: Ubuntu apt packages, or on Arch the same packages exported from a distrobox |
| `dtc` | `<dtc_prefix>/bin/dtc`, then `PATH` | first line contains the DTC pin | WARN: source build (Ubuntu) or `dtc` package (Arch); pass with `--dtc` |
| `software-tools` | `cpio`, `patch` | both present | WARN: nand2linux Buildroot image |

Paths under `~/` print as `$HOME/...`. `ID`/`ID_LIKE` in `/etc/os-release`
containing `arch` selects `sudo pacman -S --needed <pkg>`, otherwise `sudo apt
install <pkg>`; the check never runs them. The `host` resolution is the
importable `is_wsl(Host())`, used by
[`n2t_quartus.py`](../../../src/nand2tetris/tools/n2t_quartus.py) to take no
heavy lock on the WSL build host
([DE2-115 build flow](../../src/nand2tetris/system/HAS.md#build-flow)).

## WSL2 Windows Quartus

The native Linux install is canonical and passes the nand2doom DE10-Lite
hardware gate unchanged; shims are a fallback. Windows `quartus_*.exe` run
through interop and accept `\\wsl.localhost` UNC paths. Through the shims the
CPU-free playground and nand2doom DE10-Lite projects complete Analysis &
Synthesis, Fitter, Assembler and Timing Analyzer; nand2doom also needs the
`altera_sld` staging of #178. Programming through shims is not validated.

## Files

| Path | Role |
| --- | --- |
| [`tools/host/host_check.py`](../../../tools/host/host_check.py) | Checks and shim writer. |
| [`tools/host/tests/test_host_check.py`](../../../tools/host/tests/test_host_check.py) | Unit tests on injected hosts. |
| [`cfg/host.json`](../../../cfg/host.json) | Pinned host facts. |

## Tests

```text
python3 -B -Werror -m unittest discover -s tools/host/tests -p test_host_check.py
```

Ready native host; old and `VERILATOR`-overridden Verilator; missing git-lfs
and cocotb with PEP 668 remediation; no `compression.zstd` and no Pillow as
WARN; wrong cocotb, Python and Quartus versions; WSL2 with only Windows
Quartus (native first, `fallback only:` shim, `QUARTUS_ROOTDIR` naming both);
native Quartus off `PATH` (export only); missing level0 modules and git-lfs
with apt and pacman; RISC-V pin mismatch or missing tool; distrobox Ubuntu
toolchain ahead of newer Arch tools (PASS), xPack 13.2.0 with binutils 2.41
(rejected); missing build tools (FAIL) and software tools (WARN); DTC version
and fix; shimmed WSL2 passes; native host without Quartus; valid `QUARTUS_SH`
without `quartus_sh` on `PATH` and the reverse; exit status for PASS,
WARN-only, FAIL; JSON; shim dry run, write, idempotent rewrite, foreign-file
and dangling-symlink refusal, relative source run from another directory with
arguments preserved, empty source.
