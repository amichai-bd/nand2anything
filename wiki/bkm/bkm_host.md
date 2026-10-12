# Host Setup Best Known Methodology

<!-- wiki-budget: install procedures are verbatim, checksum-pinned command blocks; the prose is already minimal -->

## Scope

This page owns the host toolchain inventory, its installation and
[host routing](#host-routing).

| Host kind | Distribution | Package manager | Role |
| --- | --- | --- | --- |
| WSL2 desktop | Ubuntu 24.04 under WSL2 | `apt` | Build host (faster CPU, more memory) for long simulations, regressions and Quartus; hosts the [CI runners](#ci-runners). No board. |
| Native Linux laptop | Arch Linux (Omarchy) | `pacman`, AUR where noted | Board host: older and slower, the only one connected to the DE2-115. May also run compute. |
| Claude Code cloud session | Ubuntu 24.04 container (claude.ai/code) | `apt` via a [SessionStart hook](#claude-code-cloud-session) | Disposable simulation and Quartus host. No board; no physical evidence possible. |
| Restricted cloud workspace | Debian 13 (validated) | [User-space install](#restricted-debian-cloud-host-user-space-installation), no root | Simulation and Quartus host. No board. |

`python3 tools/host/host_check.py check` prints `READY` when every required
item passes and a distribution-specific fix for each gap. Pins live in
[`cfg/host.json`](../../cfg/host.json); RISC-V and DTC pins in
[`src/nand2linux/cfg/platform.json`](../../src/nand2linux/cfg/platform.json).
The [host readiness SPEC](../tools/host/SPEC.md) owns each check.

Install nothing system-wide that this page does not list. Never commit
credentials or machine-private details.

## Host routing

This section is the single owner of host routing. Herdr
(`herdr --machine <label> ...`) reaches the WSL2 desktop and the Omarchy
laptop.

| Work | Where |
| --- | --- |
| Compute: simulation, regression, Quartus synthesis, fit, timing | **Either host**, by capacity and scheduling room. WSL2 is faster for long jobs. Omarchy's heavy lock still applies to compute there. Let a progressing fit finish rather than restart it to move hosts. |
| Physical board work: programming, UART, webcam | **Omarchy only**: the only host with the board. |

A SOF built off the board host travels with its SHA-256, exact source and
staged-input manifest, Quartus version and timing/warning evidence. The
board-host agent verifies the received bytes and target identity before
separately authorized programming. Record the build host and source apart
from physical observations; a build host never claims physical evidence. A
nand2linux board session records its numbers in the PR's
[performance-history record](../perf-history/README.md#fit-and-board-numbers),
not in board-host files.

## Canonical locations

Tool defaults, documentation and remediation point here first. A restricted
workspace may use the [user-space prefix](#restricted-debian-cloud-host-user-space-installation).

| Tool | Location on every host kind | Notes |
| --- | --- | --- |
| Quartus Prime Lite 25.1std | `~/intelFPGA_lite/25.1/quartus` | Native Linux install, also on WSL2. Default `QUARTUS_BIN` for nand2tetris and the nand2linux console. |
| Verilator 5.052 | `~/tools/verilator-5.052` (source build) | On Arch, the package is fine if it reports exactly 5.052. |
| DTC 1.7.2 | `~/tools/dtc-1.7.2` (Ubuntu source build); `/usr/bin/dtc` (Arch) | Pass to the nand2linux boot build with `--dtc`. |
| Clang/LLD 18.1.8 | `~/tools/llvm-18.1.8` | Exact upstream Ubuntu 18.04 binaries ([install](#clang-and-lld)). |
| Python 3.12 venv (cloud session only) | `~/tools/n2a-py312` | Made by the [cloud hook](#claude-code-cloud-session), first on `PATH`; other hosts use system `python3`. |
| Windows Quartus (WSL2 fallback only) | `/mnt/c/altera_lite/25.1std/quartus` via `quartus-shims` | Only when a native install is impossible; some flows differ (#178). |

`~/.bashrc` holds exactly one copy of this block (a later second copy
silently overrides the first). On Arch with packaged Verilator 5.052, drop
the two Verilator entries. Agent sessions inherit it: open a new shell after
a change.

```bash
# >>> n2a host setup (tools/host/host_check.py) >>>
export VERILATOR=$HOME/tools/verilator-5.052/bin/verilator
export PATH="$HOME/tools/verilator-5.052/bin:$HOME/intelFPGA_lite/25.1/quartus/bin:$PATH"
export QUARTUS_BIN=$HOME/intelFPGA_lite/25.1/quartus/bin
export QUARTUS_ROOTDIR=$HOME/intelFPGA_lite/25.1/quartus
# <<< n2a host setup <<<
```

## Inventory

| Tier | Needed for | Host check |
| --- | --- | --- |
| core | simulation and the level0 merge gate | FAIL if missing |
| synth | FPGA builds | FAIL on missing/wrong `quartus`, `quartus-sh`; WARN on `quartus-bin`, `quartus-rootdir` |
| software | RISC-V images | WARN if missing; clang/lld hashes are checked by the VGA-helper regression instead |
| board, dashboard, agents, optional | their own work | not checked |

| Tool | Pinned version | Tier | Needed by | Ubuntu 24.04 / WSL2 | Arch / Omarchy |
| --- | --- | --- | --- | --- | --- |
| Python | ≥ 3.12; 3.14 for `compression.zstd` | core | everything; nand2doom `.deb` extraction needs 3.14 | system `python3` (3.12) | system `python` (3.14) |
| git, git-lfs | — | core | LFS archives in worktrees | `sudo apt install git git-lfs && git lfs install` | `sudo pacman -S --needed git git-lfs && git lfs install` |
| make, C/C++ compiler | — | core | Verilator models, host tests | `sudo apt install build-essential` | `sudo pacman -S --needed base-devel` |
| Verilator | 5.052 | core | every RTL simulation (`tools/build/build.py`) | [source build](#verilator) (apt has 5.020) | `sudo pacman -S --needed verilator` if 5.052, else [source build](#verilator) |
| cocotb | 2.1.0 (`tools/build/requirements-dv.txt`) | core | every cocotb test | `python3 -m pip install --user --break-system-packages -r tools/build/requirements-dv.txt` | same |
| PyYAML, pytest | — | core | level0 memory-map and file-store tests | `sudo apt install python3-yaml python3-pytest` | `sudo pacman -S --needed python-yaml python-pytest` |
| Pillow | baseline 10.2.0 | optional | nand2doom frame decode, nand2linux capture | `sudo apt install python3-pil` | `sudo pacman -S --needed python-pillow` |
| Quartus Prime Lite | 25.1std.0 Build 1129, MAX 10 and Cyclone IV device files | synth | every Quartus flow; `quartus_pgm`/`jtagconfig` | [native install](#quartus) | [native install](#quartus) |
| RISC-V GCC, binutils (`gcc objcopy nm readelf objdump`, prefix `riscv64-unknown-elf-`) | GCC 13.2.0, binutils 2.42 | software | nand2linux boot/monitor/loader, nand2doom images | `sudo apt install gcc-riscv64-unknown-elf binutils-riscv64-unknown-elf` (exactly 13.2.0/2.42) | [distrobox](#risc-v-toolchain-on-arch) |
| DTC | 1.7.2 | software | nand2linux device tree | [source build](#dtc) (apt has 1.7.0) | `sudo pacman -S --needed dtc` |
| clang-18, ld.lld-18 | 18.1.8, binary SHA-256 pinned in `src/nand2linux/tools/vga_helper_regression.py` | software | nand2linux VGA-helper and host-relay regressions | [user-space install](#clang-and-lld) (apt's 18.1.3 does not match) | same binary pins |
| cpio, patch | — | software | nand2linux Buildroot image (`linux_software.py`) | `sudo apt install cpio patch` | `sudo pacman -S --needed cpio patch` |
| pyserial | 3.5 | board | live UART tools | `sudo apt install python3-serial`; WSL2 COM ports use native Windows Python (`--windows-python`) | `sudo pacman -S --needed python-pyserial` |
| ffmpeg, v4l-utils | — | board | board webcam skill | `sudo apt install ffmpeg v4l-utils` | `sudo pacman -S --needed ffmpeg v4l-utils` |
| Textual 0.89.1 venv | `tools/dashboard/requirements.txt` | dashboard | dashboard, nand2linux console | [dashboard SPEC](../tools/dashboard/SPEC.md) recipe | same |
| gh (authenticated) | — | dashboard, agents | dashboard, issue/PR flow | `sudo apt install gh` | `sudo pacman -S --needed github-cli` |
| herdr, codex, claude | [herdr skill](../../.agents/skills/herdr-orchestration/SKILL.md) baselines | agents | crewmates, console Doctor | per skill | per skill |

Pure-Python flows (nand2tetris and nand2mario software tools, Doom picolibc
extraction) need nothing else.

## Procedures

### CI runners

Two GitHub Actions self-hosted runners on the WSL2 desktop run the
[`ci-gate` workflow](bkm_devops.md#continuous-integration), so two PRs do not
queue. Both carry labels `self-hosted, Linux, X64, wsl, n2a-ci`; the workflow
targets `runs-on: [self-hosted, n2a-ci]`.

| Runner | Directory | Work folder | systemd user unit |
| --- | --- | --- | --- |
| `wsl-n2a-ci` | `~/actions-runner` | `_work` | `~/.config/systemd/user/github-runner-n2a.service` |
| `wsl-n2a-ci-2` | `~/actions-runner-2` | `_work` | `~/.config/systemd/user/github-runner-n2a-2.service` |

Each unit runs `%h/<directory>/run.sh` from its directory with
`Restart=always`, `RestartSec=10`, `KillMode=process`, `KillSignal=SIGTERM`,
`TimeoutStopSec=5min`, `Nice=10`, `CPUWeight=20`, `IOWeight=20`,
`MemoryMax=3G`, `WantedBy=default.target`. User lingering is on
(`loginctl show-user $USER -p Linger` prints `Linger=yes`), so units start at
WSL boot without a login. The workflow runs `ci.py` under `nice -n 10` with at
most two concurrent suites per job.

**Install** runner 2.338.0 (repeat with `-2` names for the second; the token
is fetched inline and never printed). The runner then self-updates; the pin
and sha256 apply only to the first install.

```text
mkdir -p ~/actions-runner && cd ~/actions-runner
curl -fsSL -o runner.tar.gz https://github.com/actions/runner/releases/download/v2.338.0/actions-runner-linux-x64-2.338.0.tar.gz
echo "af4b794c1bc41d73d40535e3fe092a39f9679cd8d965954c2aca25a05ca41d32  runner.tar.gz" | sha256sum -c -
tar xzf runner.tar.gz && rm runner.tar.gz
./config.sh --unattended --url https://github.com/amichai-bd/nand2anything \
  --token "$(gh api -X POST repos/amichai-bd/nand2anything/actions/runners/registration-token --jq .token)" \
  --name wsl-n2a-ci --labels wsl,n2a-ci --work _work --replace
# write the unit above, then:
systemctl --user daemon-reload
systemctl --user enable --now github-runner-n2a.service
```

**Status and logs** (job logs also in `~/actions-runner*/_diag/`):

```text
systemctl --user status github-runner-n2a.service github-runner-n2a-2.service
journalctl --user -u github-runner-n2a.service -n 50 --no-pager   # expect "Listening for Jobs"
gh api repos/amichai-bd/nand2anything/actions/runners --jq '.runners[] | [.name,.status,.busy] | @tsv'
```

**Re-register** (for example after removal on GitHub): stop the unit, run
`./config.sh remove --token "$(gh api -X POST repos/amichai-bd/nand2anything/actions/runners/remove-token --jq .token)"`
in its directory, repeat `config.sh` above and start the unit. **Remove**:
stop and disable the unit, run the same `config.sh remove`, delete the unit
file and runner directory.

**Keep-alive.** WSL2 stops when no Windows process holds it. The runners rely
on existing Windows scheduled tasks; there is no CI-specific task.

| Task | Trigger | Action |
| --- | --- | --- |
| `Herdr-WSL-KeepAlive` | boot and logon, stored password (runs before login); no time limit; `IgnoreNew` | Runs `%LOCALAPPDATA%\Herdr\KeepWslAlive.ps1` hidden: loops `wsl.exe -d Ubuntu-24.04 --user <user> --exec /bin/sleep infinity`, restarting 5 s after exit. |
| `WSL-AlwaysOn` | logon and every minute | `Start-ScheduledTask -TaskName 'Herdr-WSL-KeepAlive'` |

Check both from WSL without changing them:

```text
/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe -NoProfile -Command \
  "Get-ScheduledTask Herdr-WSL-KeepAlive,WSL-AlwaysOn | Select TaskName,State"
```

Expected recovery after `wsl --shutdown`: keep-alive restarts `wsl.exe`
within 5 s, systemd boots, lingering starts the user manager and
`default.target` starts both units. This chain is **unproven** because
`wsl --shutdown` stops every WSL agent. Prove it in a window with no active
agents: run `wsl --shutdown` from Windows, wait about a minute without opening
a WSL terminal, then run
`wsl -d Ubuntu-24.04 --exec systemctl --user is-active github-runner-n2a.service github-runner-n2a-2.service`
and the runner listing; both must show `active` and `online`. Otherwise,
opening a WSL terminal starts the distribution and units.

### Linux vendor inputs in worktrees

`git lfs fetch` fills the clone's shared LFS store. Linux input verification
and staging resolve pointers to that store and check each object's manifest
size and SHA256, so worktrees keep small pointer files; they neither download
nor rewrite inputs ([vendor contract](../tools/n2l-vendor/SPEC.md)). A tool
that needs materialized files runs
`git lfs checkout src/nand2linux/sw/third_party` after fetching (local, no
network).

### Verilator

Pinned 5.052; older releases cannot build the pinned cocotb runner.
Prerequisites: `autoconf flex bison help2man perl` and a compiler; on Ubuntu
also `libfl-dev zlib1g-dev`.

```bash
git clone --depth 1 --branch v5.052 https://github.com/verilator/verilator verilator-src
cd verilator-src && autoconf && ./configure --prefix=$HOME/tools/verilator-5.052
make -j$(nproc) && make install
```

### Clang and LLD

The binary pins match the upstream **LLVM 18.1.8 Ubuntu 18.04 x86_64**
release; version equality alone does not satisfy them. The archive SHA256 is
from the [LLVM release thread](https://discourse.llvm.org/t/18-1-8-has-been-tagged/79726).
Ubuntu 18.04 `libtinfo5` supplies the missing `libtinfo.so.5` on 24.04; its
SHA256 is from the
[bionic-updates index](https://archive.ubuntu.com/ubuntu/dists/bionic-updates/main/binary-amd64/Packages.xz).
No sudo; install from an issue worktree with a fresh output directory:

```bash
set -euo pipefail
mkdir -p workdir/llvm-18.1.8 "$HOME/tools/llvm-18.1.8"
curl -fL --connect-timeout 20 --max-time 600 \
  https://github.com/llvm/llvm-project/releases/download/llvmorg-18.1.8/clang%2Bllvm-18.1.8-x86_64-linux-gnu-ubuntu-18.04.tar.xz \
  -o workdir/llvm-18.1.8/release.tar.xz
echo '54ec30358afcc9fb8aa74307db3046f5187f9fb89fb37064cdde906e062ebf36  workdir/llvm-18.1.8/release.tar.xz' | sha256sum -c -
tar -xJf workdir/llvm-18.1.8/release.tar.xz \
  -C "$HOME/tools/llvm-18.1.8" --strip-components=1 --wildcards \
  '*/bin/clang-18' '*/bin/lld' '*/lib/clang/18/include/*' '*/lib/clang/18/lib/*'
curl -fL --connect-timeout 20 --max-time 60 \
  https://archive.ubuntu.com/ubuntu/pool/main/n/ncurses/libtinfo5_6.1-1ubuntu1.18.04.1_amd64.deb \
  -o workdir/llvm-18.1.8/libtinfo5.deb
echo 'f7a59966bba0f997dd1bee0994c43cd563026a81e791cacc6540a2a8c9a49e53  workdir/llvm-18.1.8/libtinfo5.deb' | sha256sum -c -
dpkg-deb -x workdir/llvm-18.1.8/libtinfo5.deb "$HOME/tools/llvm-18.1.8/compat"
ln -s lld "$HOME/tools/llvm-18.1.8/bin/ld.lld"
cat > "$HOME/tools/llvm-18.1.8/env.sh" <<'EOF'
export N2L_CLANG="$HOME/tools/llvm-18.1.8/bin/clang-18"
export N2L_LLD="$HOME/tools/llvm-18.1.8/bin/ld.lld"
export LD_LIBRARY_PATH="$HOME/tools/llvm-18.1.8/compat/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
EOF
source "$HOME/tools/llvm-18.1.8/env.sh"
sha256sum "$N2L_CLANG" "$N2L_LLD"
"$N2L_CLANG" --version
"$N2L_LLD" --version
```

- Stop on any failed download or checksum; never run unverified binaries.
  Compare executable hashes with the
  [VGA helper pins](../../src/nand2linux/sw/vga_text/README.md#pinned-local-toolchain-and-bounded-command).
- Keep the name `ld.lld`: LLD picks its driver from `argv[0]`.
- The headers and sanitizer runtimes serve the sanitized host-relay tests;
  compilation still obeys the host budget.
- Delete both downloads after verifying.
- Source `env.sh` only in the nand2linux command's shell, never in the shared
  profile, so other projects' compiler and library environment stay intact:

```bash
setsid --wait timeout -k 30 1800 bash -c \
  'source "$HOME/tools/llvm-18.1.8/env.sh"; exec python3 tools/build/regress.py run --level level1 --area linux --jobs 1'
```

### Quartus

Install **native Linux** Quartus Prime Lite 25.1std on every host kind,
including WSL2, so project paths stay on the Linux filesystem.

1. Download in a browser from Altera's
   [Quartus Prime Lite 25.1 for Linux](https://www.altera.com/downloads/fpga-development-tools/quartus-prime-lite-edition-design-software-version-25-1-linux)
   page, **Individual Files** tab. Scripted downloads are refused and old
   `downloads.intel.com` paths return 404. On WSL2, copy the files from the
   Windows side into the Linux filesystem.

   | File | SHA1 | Needed for |
   | --- | --- | --- |
   | `QuartusLiteSetup-25.1std.0.1129-linux.run` | `ce0773469eacab5b7035c175484625f4ec3737d1` | Quartus itself |
   | `max10-25.1std.0.1129.qdz` | `8936dac1b092853f3b49a67fef22968ec10f8087` | DE10-Lite (`10M50DAF484C7G`) |
   | `cyclone-25.1std.0.1129.qdz` | `835d2b1732549294eed625b692d044135499b5e8` | DE2-115 (`EP4CE115F29C7`) |

2. Verify with `sha1sum`; keep the three files in one directory.
3. Install without the GUI (the installer picks up the `.qdz` files beside it):

   ```bash
   chmod +x QuartusLiteSetup-25.1std.0.1129-linux.run
   ./QuartusLiteSetup-25.1std.0.1129-linux.run --mode unattended --unattendedmodeui none \
     --accept_eula 1 --installdir $HOME/intelFPGA_lite/25.1
   ```

4. Add the Quartus lines of the shell block. Leave the `QSYS_ROOTDIR` line the
   installer appends to `~/.bashrc`.
5. Check `quartus_sh --version` reports `25.1std.0 Build 1129` and
   `host_check.py check` reports `quartus` PASS at
   `~/intelFPGA_lite/25.1/quartus/bin`.

Without an `en_US.UTF-8` locale Quartus prints a harmless `setlocale`
warning. Silence it with `sudo locale-gen en_US.UTF-8` (Ubuntu) or by enabling
the line in `/etc/locale.gen` and running `sudo locale-gen` (Arch).

**WSL2 fallback:** a Windows-only Quartus runs through
`python3 tools/host/host_check.py quartus-shims --dir $HOME/tools/quartus-wsl/bin`
on `PATH`. Known limitation: nand2doom DE10-Lite synthesis needs the
`altera_sld` staging tracked in #178.

### Claude Code cloud session

[`.claude/hooks/session-start.sh`](../../.claude/hooks/session-start.sh),
registered in `.claude/settings.json`, provisions the inventory at session
start and is a no-op outside a cloud session (`CLAUDE_CODE_REMOTE`).

- Installs the core, synth and software items the host check verifies,
  except clang/lld, at the canonical locations.
- Reads versions and locations from `cfg/host.json` and the platform file it
  names; only the Quartus installer build and its SHA-1s live in the hook. A
  missing, malformed or incomplete config stops it before installing anything.
- Adds a Python 3.12 venv at `~/tools/n2a-py312` with cocotb, PyYAML, pytest
  and Pillow (the image's `python3` may be older than 3.12).
- Exports `PATH`, `VERILATOR`, `QUARTUS_BIN`, `QUARTUS_ROOTDIR` and `LC_ALL`
  through `CLAUDE_ENV_FILE`.
- Skips each step whose tool is present: seconds on a cached container,
  several minutes on a fresh one.

Altera's CDN refuses the container's address, so Quartus comes from the
owner's private Google Drive folder holding the three installer files split
into parts below 100 MB. Set its link as `N2A_QUARTUS_GDRIVE_FOLDER` in the
cloud environment settings; never commit it (the files are licensed). The hook
downloads with `gdown`, joins the parts, verifies the pinned SHA-1s, installs
unattended and unzips the Cyclone IV device file, which the installer misses.
Without the variable it skips Quartus and says so. `host_check.py check` then
prints `READY`; `python-zstd` stays a warning (no Python 3.14 in the image).

### Restricted Debian cloud host (user-space installation)

Validated on Debian 13 without root. Prerequisites to inspect first: Python
>= 3.12, GCC/G++, make, Perl, zlib headers/libraries, `curl`, `dpkg-deb`,
`git-lfs`, `patch`, `unzip` and `en_US.utf8`. The Ubuntu hook is not portable
unchanged (its apt and locale steps need system write access). Never bypass a
permission denial.

An explicitly permitted writable prefix below `workdir/` replaces the home
locations. Export actual paths; never change repository pins for the host.
The commands match the current [host pins](../../cfg/host.json) and
[platform pins](../../src/nand2linux/cfg/platform.json); reconcile with those
owners after a version change.

```bash
set -euo pipefail
export REPO=$(git rev-parse --show-toplevel)
export N2A_TOOLS="$REPO/workdir/toolchain"
export DEPS="$N2A_TOOLS/host-deps"
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$N2A_TOOLS"/{downloads,build,logs} "$DEPS"
python3 -m venv "$N2A_TOOLS/n2a-py312"
"$N2A_TOOLS/n2a-py312/bin/python3" -m pip install --no-cache-dir \
  -r "$REPO/tools/build/requirements-dv.txt" pyyaml pytest pillow==10.2.0 gdown
```

#### Official packages without root

Fetch Ubuntu 24.04 (`noble`) packages over official HTTPS, verify each `.deb`
against the index SHA256 and extract it. No maintainer scripts run and the
system package database is untouched.

```bash
python3 - <<'PY'
import hashlib, json, lzma, os, pathlib, subprocess
root = pathlib.Path(os.environ['N2A_TOOLS'])
needed = {'autoconf', 'm4', 'flex', 'bison', 'help2man', 'libfl-dev',
          'libfl2', 'cpio', 'gcc-riscv64-unknown-elf',
          'binutils-riscv64-unknown-elf'}
pins = {'gcc-riscv64-unknown-elf': '13.2.0-11ubuntu1+12',
        'binutils-riscv64-unknown-elf': '2.42-1ubuntu1+6'}
base = 'https://archive.ubuntu.com/ubuntu/'
records = {}
for component in ('main', 'universe'):
    index = root / 'downloads' / f'noble-{component}-Packages.xz'
    subprocess.run(['curl', '-fLsS', '--max-time', '180',
                    base + f'dists/noble/{component}/binary-amd64/Packages.xz',
                    '-o', str(index)], check=True)
    for block in lzma.open(index, 'rt').read().split('\n\n'):
        row = dict(line.split(': ', 1) for line in block.splitlines()
                   if ': ' in line and not line.startswith(' '))
        if row.get('Package') in needed:
            records[row['Package']] = row
assert set(records) == needed, needed - set(records)
for name, row in records.items():
    if name in pins:
        assert row['Version'] == pins[name], (name, row['Version'])
    archive = root / 'downloads' / pathlib.Path(row['Filename']).name
    subprocess.run(['curl', '-fLsS', '--max-time', '180',
                    base + row['Filename'], '-o', str(archive)], check=True)
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == row['SHA256'], name
    prefix = root / ('riscv' if name in pins else 'host-deps')
    prefix.mkdir(exist_ok=True)
    subprocess.run(['dpkg-deb', '-x', str(archive), str(prefix)], check=True)
(root / 'downloads' / 'packages.json').write_text(json.dumps(
    [{key: row[key] for key in ('Package', 'Version', 'Filename', 'SHA256')}
     for row in records.values()], indent=2) + '\n')
PY
```

The validated host's Debian runtime libraries satisfied these packages. On
another host, check versions and `ldd` of ELF binaries; fetch a missing
dependency as an official verified package rather than replace host
libraries. Never substitute newer RISC-V versions.

#### Build-tool relocation and source builds

Relocate the extracted autoconf data (not repository files), expose Flex
headers and point Bison at its data:

```bash
export PATH="$N2A_TOOLS/n2a-py312/bin:$DEPS/usr/bin:$N2A_TOOLS/riscv/usr/bin:$PATH"
export AUTOM4TE="$DEPS/usr/bin/autom4te"
export autom4te_perllibdir="$DEPS/usr/share/autoconf"
export AC_MACRODIR="$DEPS/usr/share/autoconf"
export AUTOM4TE_CFG="$DEPS/usr/share/autoconf/autom4te.cfg"
export trailer_m4="$DEPS/usr/share/autoconf/autoconf/trailer.m4"
export M4="$DEPS/usr/bin/m4"
export BISON_PKGDATADIR="$DEPS/usr/share/bison"
export CPATH="$DEPS/usr/include${CPATH:+:$CPATH}"
python3 - <<'PY'
import os, pathlib
root = pathlib.Path(os.environ['AC_MACRODIR'])
for path in root.rglob('*'):
    if path.is_file():
        data = path.read_bytes()
        if b'/usr/share/autoconf' in data:
            path.write_bytes(data.replace(b'/usr/share/autoconf', str(root).encode()))
PY
git clone --depth 1 --branch v5.052 https://github.com/verilator/verilator \
  "$N2A_TOOLS/build/verilator-src"
(cd "$N2A_TOOLS/build/verilator-src" && autoconf && \
  ./configure --prefix="$N2A_TOOLS/verilator-5.052" && make -j4 && make install)
git clone --depth 1 --branch v1.7.2 \
  https://git.kernel.org/pub/scm/utils/dtc/dtc.git "$N2A_TOOLS/build/dtc-src"
make -C "$N2A_TOOLS/build/dtc-src" NO_PYTHON=1 NO_YAML=1 \
  install PREFIX="$N2A_TOOLS/dtc-1.7.2"
```

Limit make jobs to available memory (four were used). `CPATH` prevents the
`FlexLexer.h` failure of an unrelocated install. DTC helpers such as `fdtget`
need the installed `lib` on `LD_LIBRARY_PATH`; `dtc` itself does not.

#### Quartus and environment

- Follow the [Quartus procedure](#quartus) with its SHA-1 checks and the
  [private download precautions](#claude-code-cloud-session).
- Download into a fresh `workdir/` directory with the folder URL only in an
  environment variable; disable shell tracing and keep the URL out of logs.
- Join chunks in numeric order, verify the three assembled files against the
  table, stop on a mismatch.
- Obtain authorization for the vendor license before `--accept_eula 1`.
- Use `--installdir $N2A_TOOLS/intelFPGA_lite/25.1`; keep MAX 10 beside the
  installer and separately unzip the verified Cyclone archive into that prefix.
- Verify both families, then delete the private downloads, chunks and
  assembled installers. Never republish licensed files.
- Inspect `locale -a` rather than make an unauthorized system locale edit
  (the validated host already had `en_US.utf8`).

Save this in a local `workdir/` environment file with the real absolute
`N2A_TOOLS` and source it in every task shell:

```bash
export N2A_TOOLS="/absolute/path/to/checkout/workdir/toolchain"
export DEPS="$N2A_TOOLS/host-deps"
export LC_ALL=C.UTF-8
export PYTHONDONTWRITEBYTECODE=1
export VERILATOR="$N2A_TOOLS/verilator-5.052/bin/verilator"
export QUARTUS_ROOTDIR="$N2A_TOOLS/intelFPGA_lite/25.1/quartus"
export QUARTUS_BIN="$QUARTUS_ROOTDIR/bin"
export PATH="$N2A_TOOLS/n2a-py312/bin:$N2A_TOOLS/verilator-5.052/bin:$N2A_TOOLS/dtc-1.7.2/bin:$N2A_TOOLS/riscv/usr/bin:$DEPS/usr/bin:$QUARTUS_BIN:$PATH"
export LD_LIBRARY_PATH="$N2A_TOOLS/dtc-1.7.2/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
```

Recheck paths and versions after an environment replacement. Cloud
persistence, resources and quotas are not promised.

#### Genuine checkout and acceptance

A connector source export alone cannot satisfy run recording. Prefer an
authenticated clone. With only authenticated Git object reads, an exact
shallow reconstruction must preserve every blob, mode, original tree and
signed commit byte sequence, verify all object hashes against GitHub, mark
the original commit shallow and pass `git fsck --full`, `git rev-parse HEAD`
and `git status --porcelain`. Never forge Git output, present a synthetic
import commit as upstream or bypass recording; get a supported checkout if
metadata cannot be verified.

Run the original commands unchanged, with output below `workdir/`:

```bash
python3 tools/host/host_check.py check
quartus_sh --tcl_eval get_family_list
python3 tools/build/build.py test n2l_atomic_boundary
python3 tools/build/regress.py run --area tetris --level level1
python3 src/nand2doom/tools/quartus.py --board de2_115
```

Only the `python-zstd` warning is expected with `READY`. A zero compile exit
is not enough: the Quartus launcher also audits resources, timing and
reviewed warnings before its full hardware gate passes.

### RISC-V toolchain on Arch

nand2linux requires each tool's first `--version` line to name exactly GCC
13.2.0 or binutils 2.42. `n2d_cache_study.py`, `n2d_doom.py` (nm beside
objcopy) and two nand2linux DV tests call the `riscv64-unknown-elf-*` names
directly. Arch's `riscv64-elf-*` packages are newer with another prefix;
xPack `riscv-none-elf` 13.2.0 ships binutils 2.41. Use the WSL2 desktop's
Ubuntu 24.04 packages (`gcc-riscv64-unknown-elf` 13.2.0-11ubuntu1+12,
`binutils-riscv64-unknown-elf` 2.42-1ubuntu1+6) in distrobox, which shares
`$HOME` so repository paths work unchanged:

```bash
sudo pacman -S --needed distrobox podman
distrobox create --name n2a-riscv --image docker.io/library/ubuntu:24.04
distrobox enter n2a-riscv -- sudo apt-get update
distrobox enter n2a-riscv -- sudo apt-get install -y gcc-riscv64-unknown-elf binutils-riscv64-unknown-elf
mkdir -p ~/tools/riscv64-unknown-elf/bin
for tool in gcc objcopy nm readelf objdump; do
  distrobox enter n2a-riscv -- distrobox-export --bin /usr/bin/riscv64-unknown-elf-$tool \
    --export-path ~/tools/riscv64-unknown-elf/bin
done
export PATH="$HOME/tools/riscv64-unknown-elf/bin:$PATH"   # in the n2a host setup block, ahead of /usr/bin
```

`host_check.py check` then verifies all five names (`riscv-gcc`). This
procedure is **unvalidated** until run on Omarchy and recorded here.

### DTC

```bash
git clone --depth 1 --branch v1.7.2 https://git.kernel.org/pub/scm/utils/dtc/dtc.git dtc-src
make -C dtc-src NO_PYTHON=1 NO_YAML=1 install PREFIX=$HOME/tools/dtc-1.7.2
```

Pass `--dtc $HOME/tools/dtc-1.7.2/bin/dtc` (Ubuntu) or `--dtc /usr/bin/dtc`
(Arch) to the nand2linux boot build.

### Board access

- **Native Linux:** `jtagconfig`/`quartus_pgm` need a udev rule granting the
  user the Altera USB device (vendor `09fb`). The FTDI UART needs the serial
  group (`uucp` on Arch, `dialout` on Ubuntu). Log out and in after a group
  change; agent sessions keep old groups until restarted.
- **WSL2:** pass the USB-Blaster through with usbipd-win (`usbipd list`,
  `usbipd bind --busid <id>`, `usbipd attach --wsl --busid <id>`); the udev
  rule then applies. **Unvalidated**: until a board session proves it, WSL2
  board tools keep the native Windows Python and Quartus paths their SPECs
  define.

## Validation record

| Host, date | Result |
| --- | --- |
| WSL2 desktop (Ubuntu 24.04), 2026-10-05 | Native Quartus 25.1std; Verilator 5.052 and DTC 1.7.2 source builds; cocotb, Pillow, PyYAML, pytest; Ubuntu RISC-V GCC 13.2.0 / binutils 2.42. Host check `READY`; `python3 src/nand2doom/tools/quartus.py` (DE10-Lite) passed its full hardware gate natively. |
| Omarchy laptop | Arch commands are the documented package names. Recorded regression profiles show Python 3.14.8, Verilator 5.052, cocotb 2.1.0. Run `host_check.py check` after any change and record it here. |

Restricted Debian 13 cloud workspace, 2026-10-10, unchanged main
`d323791df0cfcad08bb7938bc4de494defd8ca45`:

| Command / measurement | Result | Reference comparison |
| --- | --- | --- |
| `python3 tools/host/host_check.py check` | `READY`; only `python-zstd` WARN | Expected |
| `quartus_sh --tcl_eval get_family_list` | Cyclone IV E, Cyclone IV GX, MAX 10 | Both required families present |
| `python3 tools/build/build.py test n2l_atomic_boundary` | PASS, 21 cases, seed 85; 8 s wall | Matches 21-case contract |
| `python3 tools/build/regress.py run --area tetris --level level1` | 11/11 PASS; 35.81 s group / 39 s wrapper wall; 4 jobs | Prior approximately 90 s on 4 vCPU |
| `python3 src/nand2doom/tools/quartus.py --board de2_115` | Full hardware gate passed; 368 s including audit | Prior approximately 390 s on 8 vCPU / 510 s on 4 vCPU |
| Fitted LEs | 27,765 / 114,480 (24%) | 27,765 (24%) |
| Worst setup, Slow 1200 mV 85 C, `sdram_clock` | 6.717 ns | 6.717 ns |
| Hold, Slow 1200 mV 85 C | 0.376 ns | 0.376 ns |
| Minimum slack across all audited corners | 0.149 ns (Fast 1200 mV 0 C hold) | 0.149 ns |

Timing comparisons use identical source, pins and QSF/SDC; elapsed times are
observations, not normalized benchmarks (Quartus kept the two-processor QSF
setting). Compilation: zero errors, 96 warnings, all accepted by the
unchanged audit. Evidence lived under `workdir/quartus/n2d_de2_115/`
(`evidence.json`, `compile.log`, `audit.log`,
`output_files/n2d_de2_115.sta.rpt`), `workdir/regression/<run-id>/summary.json`
and `workdir/cocotb/n2l_atomic_boundary/`. No physical board claim. A
freestanding RV32IMA/Zicsr ILP32 compile/link smoke passed with GCC 13.2.0
and binutils 2.42 (`readelf`, `nm`, `objdump`, `objcopy`); DTC 1.7.2 passed a
byte-identical DTS/DTB round trip. The private Quartus downloads were removed
after version and family validation.
