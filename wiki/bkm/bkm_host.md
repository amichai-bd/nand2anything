# Host Setup Best Known Methodology

<!-- wiki-budget: install procedures are verbatim, checksum-pinned command blocks -->

## Scope

| Host kind | Distribution | Package manager | Role |
| --- | --- | --- | --- |
| WSL2 desktop | Ubuntu 24.04 under WSL2 | `apt` | Build host (faster CPU, more memory) for long simulations, regressions and Quartus; hosts two of the [CI runners](#ci-runners). No board. |
| Native Linux laptop | Arch Linux (Omarchy) | `pacman`, AUR where noted | Board host: older and slower, the only one connected to the DE2-115. May also run compute; `omarchy-asus` hosts the third [CI runner](#ci-runners). |
| Claude Code cloud session | Ubuntu 24.04 container (claude.ai/code) | `apt` via a [SessionStart hook](#claude-code-cloud-session) | Disposable simulation and Quartus host. No board; no physical evidence possible. |
| Restricted cloud workspace | Debian 13 (validated) | [User-space install](#restricted-debian-cloud-host-user-space-installation), no root | Simulation and Quartus host. No board. |

`python3 tools/host/host_check.py check` prints `READY` or a fix per gap
([host readiness SPEC](../tools/host/SPEC.md)); pins live in
[`cfg/host.json`](../../cfg/host.json) and, for RISC-V and DTC,
[`src/nand2linux/cfg/platform.json`](../../src/nand2linux/cfg/platform.json).
Install nothing system-wide that is not listed here.

## Host routing

Single owner of host routing. Herdr (`herdr --machine <label> ...`) reaches
both hosts.

| Work | Where |
| --- | --- |
| Compute: simulation, regression, Quartus | **Either host** by capacity (WSL2 is faster); Omarchy's heavy lock applies there; never restart a progressing fit to move it. |
| Board work: programming, UART, webcam | **Omarchy only** |

An off-host SOF travels with its SHA-256, source and staged-input manifest,
Quartus version and timing/warning evidence; the board host verifies bytes and
target before separately authorized programming. A build host never claims
physical evidence. nand2linux board numbers go in the PR's
[performance-history record](../perf-history/README.md#fit-and-board-numbers).

## Canonical locations

Tool defaults, documentation and remediation point here first. A restricted
workspace may use the [user-space prefix](#restricted-debian-cloud-host-user-space-installation).

| Tool | Location on every host kind | Notes |
| --- | --- | --- |
| Quartus Prime Lite 25.1std | `~/intelFPGA_lite/25.1/quartus` | Native Linux install, also on WSL2. Default `QUARTUS_BIN` for nand2tetris and the nand2linux console. |
| Verilator 5.052 | `~/tools/verilator-5.052` (source build) | On Arch, the package is fine if it reports exactly 5.052. |
| DTC 1.7.2 | `~/tools/dtc-1.7.2` ([source build](#dtc) on Ubuntu and Arch) | Pass to the nand2linux boot build with `--dtc`. |
| Clang/LLD 18.1.8 | `~/tools/llvm-18.1.8` | Exact upstream Ubuntu 18.04 binaries ([install](#clang-and-lld)). |
| Python 3.12 venv (cloud session only) | `~/tools/n2a-py312` | Made by the [cloud hook](#claude-code-cloud-session), first on `PATH`; other hosts use system `python3`. |
| Windows Quartus (WSL2 fallback only) | `/mnt/c/altera_lite/25.1std/quartus` via `quartus-shims` | Only when a native install is impossible; some flows differ (#178). |

`~/.bashrc` holds exactly one copy of this block (a second silently
overrides it); on Arch with packaged Verilator drop its two Verilator entries;
open a new shell after a change.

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
| tclsh | 8.6 | core | ASIC floorplan Tcl mocks in level0 and `ci-gate` suites (they skip, and so fail the gate, without it) | `sudo apt install tcl` | `sudo pacman -S --needed tcl` |
| Verilator | 5.052 | core | every RTL simulation (`tools/build/build.py`) | [source build](#verilator) (apt has 5.020) | `sudo pacman -S --needed verilator` if 5.052, else [source build](#verilator) |
| cocotb | 2.1.0 (`tools/build/requirements-dv.txt`) | core | every cocotb test | `python3 -m pip install --user --break-system-packages -r tools/build/requirements-dv.txt` | same |
| PyYAML, pytest | — | core | level0 memory-map and file-store tests | `sudo apt install python3-yaml python3-pytest` | `sudo pacman -S --needed python-yaml python-pytest` |
| aiohttp | ≥ 3.14, < 4 (`web.RequestKey`); tested 3.14.5 in `tools/bench/requirements.txt` | core | [bench](../tools/bench/SPEC.md#daemon) daemon and its level0 server tests | `python3 -m pip install --user --break-system-packages 'aiohttp>=3.14,<4'` (apt's `python3-aiohttp` is 3.9.1, too old) | same pip command (`extra/python-aiohttp` is 3.13.5, too old) |
| markdown-it-py, pygments, jsonschema, numpy | markdown-it-py 3.0.0, pygments 2.17.2 ([wiki site](../tools/wiki-site/SPEC.md)); others any | core | wiki site build and anchor checks; nand2linux performance history and perf models; their level0 and `ci-gate` suites | `sudo apt install python3-markdown-it python3-pygments python3-jsonschema python3-numpy` | `sudo pacman -S --needed python-jsonschema python-numpy` and `python3 -m pip install --user --break-system-packages 'markdown-it-py==3.0.0' 'pygments==2.17.2'` (`extra` ships markdown-it-py 4.x) |
| Pillow | baseline 10.2.0 | optional | nand2doom frame decode, nand2linux capture | `sudo apt install python3-pil` | `sudo pacman -S --needed python-pillow` |
| Quartus Prime Lite | 25.1std.0 Build 1129, MAX 10 and Cyclone IV device files | synth | every Quartus flow; `quartus_pgm`/`jtagconfig` | [native install](#quartus) | [native install](#quartus) plus `sudo pacman -S --needed libxcrypt-compat` |
| RISC-V GCC, binutils (`gcc objcopy nm readelf objdump`, prefix `riscv64-unknown-elf-`) | GCC 13.2.0, binutils 2.42 | software | nand2linux boot/monitor/loader, nand2doom images | `sudo apt install gcc-riscv64-unknown-elf binutils-riscv64-unknown-elf` (exactly 13.2.0/2.42) | [distrobox](#risc-v-toolchain-on-arch) |
| DTC | 1.7.2 | software | nand2linux device tree | [source build](#dtc) (apt has 1.7.0) | [source build](#dtc) (`extra` has 1.8.1) |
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

Three self-hosted runners run
[`ci-gate`](bkm_devops.md#continuous-integration) and the wiki site build:
two on the WSL2 desktop and one on the Omarchy laptop. The workflows target
`runs-on: [self-hosted, n2a-ci]`; a runner joins that pool only after
`python3 -B tools/ci/ci.py run --all --diff HEAD^1 HEAD` passes on its host
with the core tier installed.

| Runner | Host | Labels | Directory | systemd user unit |
| --- | --- | --- | --- | --- |
| `wsl-n2a-ci` | WSL2 desktop | `self-hosted, Linux, X64, wsl, n2a-ci` | `~/actions-runner` | `~/.config/systemd/user/github-runner-n2a.service` |
| `wsl-n2a-ci-2` | WSL2 desktop | `self-hosted, Linux, X64, wsl, n2a-ci` | `~/actions-runner-2` | `~/.config/systemd/user/github-runner-n2a-2.service` |
| `omarchy-asus-n2a-ci` | Omarchy laptop `omarchy-asus` | `self-hosted, Linux, X64, omarchy, n2a-ci` | `~/actions-runner` | `~/.config/systemd/user/github-runner-n2a.service` |

Every runner uses work folder `_work`.

Each unit runs `%h/<directory>/run.sh` from its directory with
`Restart=always`, `RestartSec=10`, `KillMode=process`, `KillSignal=SIGTERM`,
`TimeoutStopSec=5min`, `Nice=10`, `CPUWeight=20`, `IOWeight=20`,
`MemoryMax=3G`, `WantedBy=default.target`. Lingering is on
(`loginctl show-user $USER -p Linger` prints `Linger=yes`), so units start at
boot. The workflow runs `ci.py` under `nice -n 10`, at most two suites per
job.

**Install** runner 2.338.0 (repeat with `-2` names for the second; the token
is fetched inline and never printed; on Omarchy use `--name
omarchy-asus-n2a-ci --labels omarchy,n2a-ci`). The runner then self-updates;
the pin and sha256 apply only to the first install.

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

**Keep-alive (WSL2 only).** WSL2 stops when no Windows process holds it. The runners rely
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

Recovery after `wsl --shutdown` (keep-alive → systemd → lingering → both
units) is **unproven**; test it with no active agents: `wsl --shutdown`, wait a
minute, then
`wsl -d Ubuntu-24.04 --exec systemctl --user is-active github-runner-n2a.service github-runner-n2a-2.service`
and the runner listing must show `active` and `online`. Opening a WSL terminal
otherwise starts them.

### Linux vendor inputs in worktrees

After `git lfs fetch`, Linux input staging resolves worktree pointers to the
shared LFS store, checking manifest size and SHA256 without downloading
([vendor contract](../tools/n2l-vendor/SPEC.md)). For materialized files run
`git lfs checkout src/nand2linux/sw/third_party` (local, no network).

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

Stop on any failed checksum; compare executable hashes with the
[VGA helper pins](../../src/nand2linux/sw/vga_text/README.md#pinned-local-toolchain-and-bounded-command);
keep the name `ld.lld` (LLD picks its driver from `argv[0]`); delete both
downloads. The sanitizer runtimes serve the host-relay tests. Source `env.sh`
only in the nand2linux command's shell, never the shared profile:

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

A harmless `setlocale` warning means no `en_US.UTF-8`: `sudo locale-gen
en_US.UTF-8` (Ubuntu) or enable it in `/etc/locale.gen` and `sudo locale-gen`
(Arch).

On Arch, `quartus_map`, `quartus_syn` and `quartus_cdb` link `libcrypt.so.1`,
which only `libxcrypt-compat` provides: without it they exit 127 with
`error while loading shared libraries: libcrypt.so.1`, although
`quartus_sh --version` and `host_check.py check` pass. Install it with
`sudo pacman -S --needed libxcrypt-compat`.

**WSL2 fallback:** a Windows-only Quartus runs through
`python3 tools/host/host_check.py quartus-shims --dir $HOME/tools/quartus-wsl/bin`
on `PATH`. Known limitation: nand2doom DE10-Lite synthesis needs the
`altera_sld` staging tracked in #178.

### Claude Code cloud session

[`.claude/hooks/session-start.sh`](../../.claude/hooks/session-start.sh),
registered in `.claude/settings.json`, provisions the inventory at session
start and is a no-op outside a cloud session (`CLAUDE_CODE_REMOTE`).

It installs the checked core, synth and software items except clang/lld at
the canonical locations, reading versions from `cfg/host.json` and the
platform file (only the Quartus build and SHA-1s live in the hook; a bad
config stops it before installing). It adds a Python 3.12 venv at
`~/tools/n2a-py312` (cocotb, PyYAML, pytest, Pillow), exports `PATH`,
`VERILATOR`, `QUARTUS_BIN`, `QUARTUS_ROOTDIR` and `LC_ALL` via
`CLAUDE_ENV_FILE`, and skips present tools (seconds cached, minutes fresh).

Altera's CDN refuses the container, so Quartus comes from the owner's
private Google Drive folder (the three files in parts below 100 MB), linked by
`N2A_QUARTUS_GDRIVE_FOLDER` in the environment settings and never committed.
The hook fetches with `gdown`, joins, verifies the SHA-1s, installs and unzips
the Cyclone IV file the installer misses; without the variable it skips
Quartus. Result: `READY` with a `python-zstd` warning.

### Restricted Debian cloud host (user-space installation)

Validated on Debian 13 without root. Needs Python >= 3.12, GCC/G++, make,
Perl, zlib, `curl`, `dpkg-deb`, `git-lfs`, `patch`, `unzip` and `en_US.utf8`
(the Ubuntu hook needs system writes). Never bypass a permission denial. A
permitted prefix below `workdir/` replaces home locations; never change pins
for the host, and reconcile commands with the [host](../../cfg/host.json) and
[platform](../../src/nand2linux/cfg/platform.json) pins after a version change.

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

On another host check `ldd` of the binaries; fetch missing dependencies as
verified official packages, never newer RISC-V versions.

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

Size make jobs to memory. `CPATH` prevents the `FlexLexer.h` failure; DTC
helpers such as `fdtget` need its `lib` on `LD_LIBRARY_PATH`.

#### Quartus and environment

Install Quartus per [the procedure](#quartus) with the
[private download precautions](#claude-code-cloud-session): fresh `workdir/`
download, URL only in an environment variable, no shell tracing; join chunks
in order and verify the SHA-1s; get license authorization before
`--accept_eula 1`; `--installdir $N2A_TOOLS/intelFPGA_lite/25.1`, unzipping the
verified Cyclone archive into it; verify both families, then delete all
private downloads and never republish them. Check `locale -a` instead of
editing system locales.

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

Recheck paths after an environment replacement; persistence is not promised.

#### Genuine checkout and acceptance

Recording needs a genuine checkout, not a connector export. A shallow
reconstruction from authenticated object reads must preserve every blob, mode,
tree and signed commit byte, verify all hashes against GitHub and pass
`git fsck --full`, `git rev-parse HEAD` and `git status --porcelain`; never
forge Git output or a synthetic upstream commit. Acceptance commands, run
unchanged with output below `workdir/`:

```bash
python3 tools/host/host_check.py check
quartus_sh --tcl_eval get_family_list
python3 tools/build/build.py test n2l_atomic_boundary
python3 tools/build/regress.py run --area tetris --level level1
python3 src/nand2doom/tools/quartus.py --board de2_115
```

Expect `READY` with only the `python-zstd` warning; the Quartus gate passes
only after its resource, timing and warning audit, not on compile exit 0.

### RISC-V toolchain on Arch

nand2linux requires exactly GCC 13.2.0 / binutils 2.42 in each first
`--version` line, and `n2d_cache_study.py`, `n2d_doom.py` and two nand2linux
DV tests call `riscv64-unknown-elf-*` directly. Arch's `riscv64-elf-*` is newer
with another prefix; xPack 13.2.0 ships binutils 2.41. Run Ubuntu 24.04's
`gcc-riscv64-unknown-elf` 13.2.0-11ubuntu1+12 and
`binutils-riscv64-unknown-elf` 2.42-1ubuntu1+6 in distrobox (shares `$HOME`):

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

`host_check.py check` then verifies all five names (`riscv-gcc`). Validated
on Omarchy (`omarchy-asus`): the exports report GCC `13.2.0-11ubuntu1+12` and
binutils `2.42-1ubuntu1+6`.

### DTC

```bash
git clone --depth 1 --branch v1.7.2 https://git.kernel.org/pub/scm/utils/dtc/dtc.git dtc-src
make -C dtc-src NO_PYTHON=1 NO_YAML=1 install PREFIX=$HOME/tools/dtc-1.7.2
```

On Arch, add `EXTRA_CFLAGS=-Wno-error=discarded-qualifiers` to the `make`
line: current glibc's const-preserving `memchr`/`strrchr` turn 1.7.2's
`-Werror` build red. Pass `--dtc $HOME/tools/dtc-1.7.2/bin/dtc` to the
nand2linux boot build.

### Board access

- **Native Linux:** a udev rule grants the Altera USB device (vendor `09fb`)
  for `jtagconfig`/`quartus_pgm`; the FTDI UART needs group `uucp` (Arch) or
  `dialout` (Ubuntu). Re-login (and restart agents) after a group change.
- **WSL2 (unvalidated):** usbipd-win (`usbipd list`, `usbipd bind --busid <id>`,
  `usbipd attach --wsl --busid <id>`), then the udev rule applies; until
  proven, WSL2 board tools keep the Windows Python and Quartus paths of their
  SPECs.

## ASIC toolchain

Install for [`tools/asic/asic.py`](../tools/asic/SPEC.md) on Ubuntu 24.04,
native or WSL2, or on Debian 13, by any agent or person. It needs no Docker
and no Nix daemon, and changes nothing on the board host. Pins live in
[`cfg/asic.json`](../../cfg/asic.json). Everything lands in `/nix` (or
`~/.nix-portable` on the [no-root route](#no-root-route-nix-portable)) and in
`$N2A_ASIC_HOME` (default `~/.cache/n2a-asic`), outside every checkout.
`asic.py doctor` is the canonical check of the result.

| Need | Amount |
| --- | --- |
| Root | Once only, to create `/nix` (step 1). Without root, use the [no-root route](#no-root-route-nix-portable). |
| Disk | `/nix` peaks at 4–4.5 GB during the install, because the yosys-slang build inputs count too; a Debian 13 run measured 4.2 GB. The runtime closure left after `nix-collect-garbage` is about 2.9 GB. ORFS adds about 0.6 GB, and each run's `workdir/asic/` 30–60 MB; delete those after recording evidence. |
| RAM | Peak under 1 GB for hack_cpu (detailed route); 4 GB is comfortable. |
| Time | 3–10 minutes: cache downloads, a 5-minute yosys-slang build on 3–4 cores, and a 15-second ORFS fetch. A hack_cpu `finish` takes 2–7 minutes per platform. |

**Network.** The install needs HTTPS to:
- `nixos.org` and `releases.nixos.org` (installer, pinned nixpkgs);
- `cache.nixos.org` (prebuilt binaries);
- `github.com` git (ORFS, yosys-slang and its slang/fmt submodules; the
  no-root route also downloads its binary from a `github.com` release);
- `raw.githubusercontent.com` (the IHP SRAM macro views, about 4 MB).

It does not need `api.github.com` or Docker Hub. Behind a TLS-intercepting
proxy, keep `HTTPS_PROXY` set and point `NIX_SSL_CERT_FILE`, `SSL_CERT_FILE`
and `GIT_SSL_CAINFO` at a proxy CA bundle your user can read.
`toolchain.nix` fetches git sources with `builtins.fetchGit` on the host, so
the host's git proxy and CA settings apply. After the install, runs are
offline.

1. **Host packages, `/nix` and Nix, single-user.** Skip the Nix part if
   `nix-build --version` already works. The installer needs `curl` and
   `xz-utils`, or it stops with "you do not have 'xz' installed". It creates
   `/nix` through `sudo`. On a host without `sudo` it fails with
   `sudo: not found … please manually run 'mkdir -m 0755 /nix && chown <user>
   /nix' as root`. In that case, have someone with root (the host owner or
   admin) run exactly that command once, then rerun the installer. With no
   root at all, use the [no-root route](#no-root-route-nix-portable).

   ```bash
   sudo apt install -y git make python3 python3-yaml curl xz-utils
   sudo mkdir -m 0755 /nix && sudo chown "$USER" /nix
   sh <(curl --proto '=https' --tlsv1.2 -L https://nixos.org/nix/install) --no-daemon
   . ~/.nix-profile/etc/profile.d/nix.sh
   ```

   Do not relocate the Nix store (`--store`, a custom `NIX_STORE_DIR`). A store
   outside `/nix/store` cannot use cache.nixos.org, so OpenROAD and KLayout
   would build from source.

2. **Pinned toolchain and ORFS.** Run from a checkout of this repository:

   ```bash
   export N2A_ASIC_HOME=$HOME/.cache/n2a-asic
   python3 -B tools/asic/asic.py install --dry-run   # shows the plan
   python3 -B tools/asic/asic.py install
   ```

   This builds `tools/asic/toolchain.nix` to `$N2A_ASIC_HOME/toolchain`. That
   gives OpenROAD 26Q2, Yosys 0.62 with yosys-slang `64b44616`, KLayout 0.30.8
   and GNU time. It also checks out ORFS `26Q2` (`036d1062`) sparsely into
   `$N2A_ASIC_HOME/orfs`, with only the `common`, `sky130hd`, `ihp-sg13g2` and
   `asap7` platforms, plus sky130hd's RCX rules target in `sky130hs`. Last it
   downloads the IHP SRAM macro views the full chips use into
   `$N2A_ASIC_HOME/ihp-sram`, each checked against its sha256 in
   `cfg/asic.json` (a mismatch is deleted and stops the install). The
   toolchain link is a Nix GC root, so `nix-collect-garbage` keeps it and
   frees the build inputs.

3. **Environment.** `asic.py` reads only `N2A_ASIC_HOME`; it passes the tool
   paths to ORFS itself. Add it to `~/.bashrc` when it is not the default:

   ```bash
   export N2A_ASIC_HOME=$HOME/.cache/n2a-asic
   ```

4. **Verify.** `doctor` must end in `doctor: PASS`, and `smoke` must end in
   `smoke: PASS`. The smoke synthesizes hack_cpu on ihp-sg13g2 in about
   5 seconds. `doctor` also proves the slang plugin loads; an ad-hoc
   `yosys … | head -3` shows only the banner.

   ```bash
   python3 -B tools/asic/asic.py doctor
   python3 -B tools/asic/asic.py smoke
   ```

### No-root route (nix-portable)

[nix-portable](https://github.com/DavHau/nix-portable) is a static Nix that
mounts its own store at `/nix/store` inside a user namespace (bwrap, with
proot as fallback). Binary-cache substitution keeps working, and it builds
the same toolchain store path. It needs unprivileged user namespaces
(`/proc/sys/user/max_user_namespaces` greater than 0) for bwrap; otherwise it
uses the slower proot. Run this block from the repository checkout. It
downloads the binary pinned in `cfg/asic.json` `nix_portable`, and a sha256
mismatch stops the block before anything runs the binary. It then does
steps 2–4:

```bash
( set -euo pipefail   # the subshell stops at the first failure, keeping your shell
pin() { python3 -c "import json; print(json.load(open('cfg/asic.json'))['nix_portable']['$1'])"; }
mkdir -p ~/bin && curl -fL -o ~/bin/nix-portable "$(pin url)"
echo "$(pin sha256)  $HOME/bin/nix-portable" | sha256sum -c -   # mismatch: exit here
chmod +x ~/bin/nix-portable
export N2A_ASIC_HOME=$HOME/.cache/n2a-asic
~/bin/nix-portable nix-build tools/asic/toolchain.nix -o $N2A_ASIC_HOME/toolchain
python3 -B tools/asic/asic.py install --orfs-only
NP="$HOME/bin/nix-portable nix shell $(readlink $N2A_ASIC_HOME/toolchain) --command"
$NP python3 -B tools/asic/asic.py doctor
$NP python3 -B tools/asic/asic.py smoke
)
```

The checksum line stands alone: `set -e` does not stop on a failure inside
an `&&` list, but it does stop on a failed standalone pipeline. The tools exist
only inside the nix-portable namespace, so every later `asic.py` command runs
under `~/bin/nix-portable nix shell $(readlink $N2A_ASIC_HOME/toolchain)
--command`. `doctor` prints `WARN nix-build` there; that is expected and does not fail it. The store
lives in `~/.nix-portable`, which reached 4.5 GB after the build.

### Reproduced on

| Host | Steps | Result |
| --- | --- | --- |
| Claude Code cloud container, Ubuntu 24.04, root, Nix preinstalled | 2–4 from a fresh `env -i` shell with a new `HOME` | `doctor: PASS`, `smoke: PASS`. Step 1's installer was not rerun here. |
| Debian 13 container, 8 vCPU, `sudo` available | 1–2 (installer, then `nix-build` of `toolchain.nix`) | Nix 2.35.3, `nix-build` 186 s, `/nix` 4.2 GB, versions as pinned. Needed `xz-utils`. ORFS, `doctor` and `smoke` are not yet reported. |
| Same cloud container, non-root user `np`, nix-portable v012 | No-root route, end to end | Build 6 min 5 s (yosys-slang built locally, same store path), ORFS 17 s, `doctor: PASS` (with `WARN nix-build`), `smoke: PASS` |
| Debian 13 host without `sudo` or root | 1 | Blocked at `sudo: not found`. The no-root route has not yet been tried on that host. |

## Validation record

| Host, date | Result |
| --- | --- |
| WSL2 desktop (Ubuntu 24.04), 2026-10-05 | `READY`; native Quartus, Verilator and DTC source builds, Ubuntu RISC-V toolchain; nand2doom DE10-Lite Quartus gate passed |
| Restricted Debian 13 workspace, 2026-10-10, main `d323791` | `READY` (only `python-zstd` WARN); [user-space procedure](#restricted-debian-cloud-host-user-space-installation) and its acceptance commands passed, with fit and timing identical to the reference; RV32IMA compile/link smoke and DTC round trip passed |
| Omarchy laptop | Arch package names documented; Python 3.14.8, Verilator 5.052, cocotb 2.1.0 seen in regression profiles. Run `host_check.py check` after any change and record it here. |
