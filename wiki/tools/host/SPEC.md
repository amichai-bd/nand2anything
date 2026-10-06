# Host Readiness Specification

## Ownership and files

| Path | Role |
| --- | --- |
| [`tools/host/host_check.py`](../../../tools/host/host_check.py) | Standard-library entry point: checks and shim writer. |
| [`tools/host/tests/test_host_check.py`](../../../tools/host/tests/test_host_check.py) | Unit tests against injected native-Linux and WSL2 hosts; shim writer in a temporary directory. |
| [`cfg/host.json`](../../../cfg/host.json) | Pinned host facts: minimum Python, Python providing `compression.zstd`, Pillow baseline, DV requirements file, level0 Python modules with their pip/apt/pacman names, Verilator version and suggested prefix, Quartus release, canonical native root, Windows install globs, shim directory, RISC-V tool names and the file their pins come from (`src/nand2linux/cfg/platform.json`), DTC prefix. |
| [Host setup BKM](../../bkm/bkm_host.md) | Owner-facing inventory and install procedures for the WSL2 (Ubuntu) and native Arch/Omarchy hosts. |

## Command-line contract

```text
python3 tools/host/host_check.py check [--json]
python3 tools/host/host_check.py quartus-shims --dir DIR [--source BIN64] [--dry-run]
```

`check` runs every item below, prints `STATUS name detail` lines, each
followed by zero or more `fix:` lines, then `READY` or
`NOT READY: <failed names>`. It exits 1 when any item is FAIL and 0
otherwise. WARN never fails. `--json` prints a list of
`{name, status, detail, fix}` objects instead and keeps the same exit status.
`check` writes nothing. Probes run `<tool> --version` with a 120 s timeout.

`quartus-shims` writes one executable POSIX `sh` forwarder,
`DIR/quartus_<x>`, for every `quartus_<x>.exe` in `--source`. The default
source is the first `cfg/host.json` Windows glob match containing
`quartus_sh.exe`. The source is resolved to an absolute path, so each
forwarder works from any working directory. Each forwarder carries the marker
`# n2a quartus-wsl shim` and runs `exec "<source>/quartus_<x>.exe" "$@"`.
Before any write, it validates all targets. If any target is a symlink
(including a dangling one) or exists without the marker, it writes nothing
and exits 2. Rewriting its own shims is idempotent.
`--dry-run` lists the count and writes nothing. A missing source exits 2.

## Items

| Item | Resolution | PASS when | Otherwise |
| --- | --- | --- | --- |
| `host` | `/proc/sys/kernel/osrelease` contains `microsoft`, or `WSL_DISTRO_NAME` set | always (reports WSL2 or native Linux) | — |
| `python` | running interpreter | at least `python_minimum` | FAIL |
| `python-zstd` | running interpreter | at least `python_zstd` (standard-library `compression.zstd`) | WARN: nand2doom `.deb` `data.tar.zst` extraction needs it |
| `git-lfs` | `git-lfs` on `PATH` | `git-lfs version` succeeds | FAIL: worktree checkout of LFS paths fails; distribution install command |
| `build-tools` | `make`, `cc`, `c++` on `PATH` | all present | FAIL: `build-essential` / `base-devel` |
| `cocotb` | installed distribution | equals the `cocotb==` pin in `dv_requirements` | FAIL: `pip install --user [--break-system-packages] -r ...`; the flag is added when the interpreter is externally managed (PEP 668) |
| `level0-python` | `importlib.util.find_spec` for each `level0_python_modules` key | all present | FAIL: level0 tests import them; distribution packages, or `pip install --user` |
| `pillow` | installed distribution | any version installed | WARN: `pip install --user pillow==<pillow_baseline>`; nand2doom frame decode and nand2linux capture encoding need it |
| `verilator` | `VERILATOR`, then `PATH` (same order as `tools/build/build.py`) | `--version` major.minor equals the pin | FAIL: source build of the pinned tag into the configured prefix plus `export VERILATOR` |
| `quartus` | `quartus_sh` on `PATH` (nand2linux runs bare `quartus_*` names; nand2doom falls back to it) | `--version` starts with the configured release | FAIL. If `native_root` is installed, the fix is only the `PATH`/`QUARTUS_BIN`/`QUARTUS_ROOTDIR` export. Otherwise it is the native install into `native_root`, plus a `fallback only:` shim line on WSL2 with a Windows install |
| `quartus-sh` | only when `QUARTUS_SH` is set (nand2doom override) | the override resolves and its version matches | FAIL: fix or unset `QUARTUS_SH`; a valid override never masks a missing `PATH` entry |
| `quartus-bin` | `QUARTUS_BIN` (nand2tetris default `<native_root>/bin`) | `quartus_sh` exists there | WARN |
| `quartus-rootdir` | `QUARTUS_ROOTDIR` | `libraries/megafunctions/sld_hub.vhd` exists there | WARN: needed by nand2linux JTAG staging; suggests `native_root`, naming the Windows install only as a fallback |
| `riscv-gcc` | `<prefix><tool>` on `PATH` for each `riscv.tools` entry (gcc, objcopy, nm, readelf, objdump); some consumers have no override | each first `--version` line contains its `platform.json` pin (GCC or binutils), the nand2linux boot build rule | WARN: Ubuntu apt packages, or on Arch the same Ubuntu packages exported from a distrobox |
| `dtc` | `<dtc_prefix>/bin/dtc`, then `dtc` on `PATH` | first line contains the `platform.json` DTC pin | WARN: source build into `dtc_prefix` (Ubuntu) or the `dtc` package (Arch); pass it with `--dtc` |
| `software-tools` | `cpio`, `patch` on `PATH` | both present | WARN: the nand2linux Buildroot image needs them |

Printed paths under `~/` are spelled `$HOME/...` so they expand inside
quotes and after `=`.

Fix commands follow the distribution: `ID`/`ID_LIKE` in `/etc/os-release`
containing `arch` selects `sudo pacman -S --needed <pkg>`, and any other
distribution gets `sudo apt install <pkg>`. The check never runs them.

The `host` resolution is also the importable `is_wsl(Host())`.
[`n2t_quartus.py`](../../../src/nand2tetris/tools/n2t_quartus.py) uses it to
take no heavy lock on the WSL build host
([DE2-115 build flow](../../src/nand2tetris/fpga/DE2-115.md#build-flow)).

## WSL2 Windows Quartus

The canonical Quartus on WSL2 is the native Linux install (host setup BKM). It
passes the nand2doom DE10-Lite hardware gate unchanged. The shims are a
fallback for hosts without one. The Windows `quartus_*.exe` binaries run from WSL2 through interop and accept
`\\wsl.localhost` UNC paths for projects under the Linux filesystem. Through
the shims, the CPU-free playground DE10-Lite project and the nand2doom
DE10-Lite project complete Analysis & Synthesis, Fitter, Assembler and Timing
Analyzer. nand2doom also needs the explicit `altera_sld` staging tracked in
#178. Programming through the shims is not validated by this tool.

## Tests

```text
python3 -B -Werror -m unittest discover -s tools/host/tests -p test_host_check.py
```

Cases: a fully ready native host; old and `VERILATOR`-overridden Verilator;
missing git-lfs and cocotb with PEP 668 remediation; Python without
`compression.zstd` and missing Pillow as WARN only; wrong cocotb, Python
and Quartus versions; a WSL2 host with only a Windows install (native install first, shim as
`fallback only:`, `QUARTUS_ROOTDIR` naming both); an installed native Quartus off
`PATH` (export only, with its own message); missing level0 modules and git-lfs
with apt and pacman commands; RISC-V pin mismatch or a missing prefixed tool; a distrobox-exported
Ubuntu toolchain ahead of newer Arch tools (PASS) and an xPack 13.2.0 with
binutils 2.41 (rejected);
missing build tools (FAIL) and software tools (WARN) with distribution
commands; DTC version and distribution fix; a shimmed WSL2 host that passes; a native
host without Quartus; a valid `QUARTUS_SH` with `quartus_sh` absent from
`PATH` (and the reverse); CLI exit status for PASS, WARN-only and FAIL; JSON
output; shim dry run, write, idempotent rewrite, foreign-file and dangling-symlink
refusal with nothing written, a relative source whose shim runs from another
directory with arguments preserved, and empty source.
