# Host Setup Best Known Methodology

## Scope

This page owns the host toolchain inventory, how to install it, and
[host routing](#host-routing). It covers
the supported host kinds:

| Host kind | Distribution | Package manager | Role |
| --- | --- | --- | --- |
| WSL2 desktop | Ubuntu 24.04 under WSL2 | `apt` | Build host: the faster CPU and larger memory, for long simulations, regressions and Quartus compiles, and the host of the two [CI runners](#ci-runners). No board is attached. |
| Native Linux laptop | Arch Linux (Omarchy) | `pacman`, plus the AUR where noted | Board host: an older, slower machine and the only one connected to the DE2-115. It may also run compute ([host routing](#host-routing)). |
| Claude Code cloud session | Ubuntu 24.04 container (claude.ai/code) | `apt`, provisioned by a [SessionStart hook](#claude-code-cloud-session) | Disposable simulation and Quartus build host. No board is attached and no physical evidence is possible. |
| Restricted cloud workspace | Debian 13 (validated) | [User-space installation](#restricted-debian-cloud-host-user-space-installation), no root | Simulation and Quartus build host; no attached board. |

[`tools/host/host_check.py`](../../tools/host/host_check.py) verifies this
inventory: `python3 tools/host/host_check.py check` prints `READY` when every
required item passes, and prints the distribution-specific fix for each gap.
The pinned versions live in [`cfg/host.json`](../../cfg/host.json). The RISC-V
and DTC pins come from
[`src/nand2linux/cfg/platform.json`](../../src/nand2linux/cfg/platform.json).
The [host readiness SPEC](../tools/host/SPEC.md) owns each check.

Install nothing system-wide that this page does not list. Never put
credentials or machine-private details in the repository.

## Host routing

This section is the single owner of host routing; other documents link here
rather than restate it. Herdr (`herdr --machine <label> ...`) reaches the WSL2
desktop and the Omarchy laptop, and **both may run compute**: simulations,
regressions, Quartus synthesis, fitting and timing analysis. Neither host is
compute-only or compute-free, and no standing order restricts compute to
Omarchy or keeps it off WSL2. Place a job on whichever host has the capacity
and scheduling room for it; the WSL2 desktop is the faster machine for long
jobs, and Omarchy's board-host coordination (its heavy lock) still applies to
compute there. Let an already progressing fit finish rather than restarting
it solely to move hosts.

Physical board work stays on Omarchy: FPGA programming/loading, UART and
webcam interaction, because it is the only host with the board attached.

When a SOF is built off the board host, transfer it with its SHA-256, exact
source and staged-input manifest, Quartus version, and timing/warning
evidence. The board-host agent verifies the received bytes and target identity
before separately authorized programming. Record the actual build host/source independently of physical
observations; a build host never claims physical evidence. A nand2linux board
session records its numbers in
the PR's performance-history record
([fit and board numbers](../perf-history/README.md#fit-and-board-numbers)),
not in board-host files.

## Canonical locations

Normal installations use the same locations. Restricted workspaces may use the
explicit user-space prefix below when home or system paths are unavailable. Tool defaults, documentation and
remediation all point at them first.

| Tool | Location on every host kind | Notes |
| --- | --- | --- |
| Quartus Prime Lite 25.1std | `~/intelFPGA_lite/25.1/quartus` | A native Linux install, also on WSL2. It is the nand2tetris default `QUARTUS_BIN` and the nand2linux console default. |
| Verilator 5.052 | `~/tools/verilator-5.052` (source build) | On Arch, the distribution package is acceptable when it reports exactly 5.052. |
| DTC 1.7.2 | `~/tools/dtc-1.7.2` (source build) on Ubuntu; `/usr/bin/dtc` on Arch | Pass it to the nand2linux boot build with `--dtc`. |
| Clang/LLD 18.1.8 | `~/tools/llvm-18.1.8` | Exact upstream Ubuntu 18.04 binaries; [user-space install](#clang-and-lld). |
| Python 3.12 venv (cloud session only) | `~/tools/n2a-py312` | Created by the [cloud session hook](#claude-code-cloud-session) and placed first on `PATH`; other hosts use their system `python3`. |
| Windows Quartus (WSL2 fallback only) | `/mnt/c/altera_lite/25.1std/quartus` through `quartus-shims` | Use it only when a native install is impossible. Some flows differ: see #178. |

The shell profile (`~/.bashrc`) holds one marked block. Keep exactly one copy
of it, because a second, later block silently overrides the first:

```bash
# >>> n2a host setup (tools/host/host_check.py) >>>
export VERILATOR=$HOME/tools/verilator-5.052/bin/verilator
export PATH="$HOME/tools/verilator-5.052/bin:$HOME/intelFPGA_lite/25.1/quartus/bin:$PATH"
export QUARTUS_BIN=$HOME/intelFPGA_lite/25.1/quartus/bin
export QUARTUS_ROOTDIR=$HOME/intelFPGA_lite/25.1/quartus
# <<< n2a host setup <<<
```

On Arch with a packaged Verilator 5.052, drop the two Verilator entries. Agent
sessions inherit this block, so open a new shell or terminal pane after
changing it.

## Inventory

Tiers: **core** is required for simulation and the level0 merge gate.
**synth** is required for FPGA builds. **software** builds RISC-V images.
**board**, **dashboard** and **agents** are optional for their own work.
The host check fails on a missing core item and on a missing or wrong
Quartus (`quartus`, `quartus-sh`). It warns on the other synth items
(`quartus-bin`, `quartus-rootdir`) and on missing software items. It checks every core, synth and software row except clang/lld,
whose separate binary hash checks are owned by the VGA-helper regression.

| Tool | Pinned version | Tier | Needed by | Ubuntu 24.04 / WSL2 | Arch / Omarchy |
| --- | --- | --- | --- | --- | --- |
| Python | ≥ 3.12; 3.14 for `compression.zstd` | core | everything; nand2doom `.deb` extraction needs 3.14 | system `python3` (3.12) | system `python` (3.14) |
| git, git-lfs | — | core | worktree checkout of LFS archives | `sudo apt install git git-lfs && git lfs install` | `sudo pacman -S --needed git git-lfs && git lfs install` |
| make, C/C++ compiler | — | core | Verilator models, host-side tests | `sudo apt install build-essential` | `sudo pacman -S --needed base-devel` |
| Verilator | 5.052 | core | every RTL simulation (`tools/build/build.py`) | [source build](#verilator) (apt has 5.020) | `sudo pacman -S --needed verilator` if it is 5.052, else [source build](#verilator) |
| cocotb | 2.1.0 (`tools/build/requirements-dv.txt`) | core | every cocotb test | `python3 -m pip install --user --break-system-packages -r tools/build/requirements-dv.txt` | same command |
| PyYAML, pytest | — | core | level0 memory-map and file-store tests | `sudo apt install python3-yaml python3-pytest` | `sudo pacman -S --needed python-yaml python-pytest` |
| Pillow | baseline 10.2.0 | optional | nand2doom frame decode, nand2linux capture | `sudo apt install python3-pil` | `sudo pacman -S --needed python-pillow` |
| Quartus Prime Lite | 25.1std.0 Build 1129 with MAX 10 and Cyclone IV device files | synth | every Quartus flow; `quartus_pgm`/`jtagconfig` for boards | [native install](#quartus) | [native install](#quartus) |
| RISC-V GCC, binutils (`gcc objcopy nm readelf objdump` under `riscv64-unknown-elf-`) | GCC 13.2.0, binutils 2.42 | software | nand2linux boot/monitor/loader, nand2doom images | `sudo apt install gcc-riscv64-unknown-elf binutils-riscv64-unknown-elf` (exactly 13.2.0/2.42) | [Ubuntu packages through distrobox](#risc-v-toolchain-on-arch) |
| DTC | 1.7.2 | software | nand2linux boot device tree | [source build](#dtc) (apt has 1.7.0) | `sudo pacman -S --needed dtc` |
| clang-18, ld.lld-18 | 18.1.8, pinned by binary SHA-256 in `src/nand2linux/tools/vga_helper_regression.py` | software | nand2linux VGA-helper and host-relay regressions | [user-space install](#clang-and-lld) (apt's 18.1.3 does not match) | same exact binary pins |
| cpio, patch | — | software | nand2linux Buildroot image (`linux_software.py`) | `sudo apt install cpio patch` | `sudo pacman -S --needed cpio patch` |
| pyserial | 3.5 | board | live UART tools | `sudo apt install python3-serial`; WSL2 COM ports use a native Windows Python with pyserial (`--windows-python`) | `sudo pacman -S --needed python-pyserial` |
| ffmpeg, v4l-utils | — | board | board webcam skill | `sudo apt install ffmpeg v4l-utils` | `sudo pacman -S --needed ffmpeg v4l-utils` |
| Textual 0.89.1 venv | `tools/dashboard/requirements.txt` | dashboard | dashboard and nand2linux console app | [dashboard SPEC](../tools/dashboard/SPEC.md) venv recipe | same |
| gh (authenticated) | — | dashboard, agents | dashboard, issue/PR flow | `sudo apt install gh` | `sudo pacman -S --needed github-cli` |
| herdr, codex, claude | baselines in the [herdr skill](../../.agents/skills/herdr-orchestration/SKILL.md) | agents | crewmate orchestration, console Doctor | per the skill | per the skill |

Pure-Python flows need nothing else. These are the nand2tetris and nand2mario
software tools, and the Doom picolibc extraction.

## Procedures

### CI runners

The WSL2 desktop hosts two GitHub Actions self-hosted runners for this
repository, so two PRs do not queue behind each other. They run the
[`ci-gate` workflow](bkm_devops.md#continuous-integration). Both carry the
labels `self-hosted, Linux, X64, wsl, n2a-ci`; the workflow targets
`runs-on: [self-hosted, n2a-ci]`.

| Runner | Directory | Work folder | systemd user unit |
| --- | --- | --- | --- |
| `wsl-n2a-ci` | `~/actions-runner` | `_work` | `~/.config/systemd/user/github-runner-n2a.service` |
| `wsl-n2a-ci-2` | `~/actions-runner-2` | `_work` | `~/.config/systemd/user/github-runner-n2a-2.service` |

Both units run `%h/<directory>/run.sh` from that directory with
`Restart=always`, `RestartSec=10`, `KillMode=process`, `KillSignal=SIGTERM`,
`TimeoutStopSec=5min`, `Nice=10`, `CPUWeight=20`, `IOWeight=20`,
`MemoryMax=3G`, and `WantedBy=default.target`. User lingering is enabled
(`loginctl show-user $USER -p Linger` prints `Linger=yes`), so the units start
when WSL boots, without a login. The workflow additionally runs `ci.py` under
`nice -n 10` with at most two concurrent suites per job, so CI stays light
next to Quartus and simulation work.

**Install** (runner 2.338.0; repeat with `-2` names for the second instance;
the registration token is fetched inside the command and never printed):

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

The runner updates itself when GitHub publishes a new version. The pinned
version and sha256 apply only to the first install.

**Status and logs:**

```text
systemctl --user status github-runner-n2a.service github-runner-n2a-2.service
journalctl --user -u github-runner-n2a.service -n 50 --no-pager   # expect "Listening for Jobs"
gh api repos/amichai-bd/nand2anything/actions/runners --jq '.runners[] | [.name,.status,.busy] | @tsv'
```

Job logs are also under `~/actions-runner*/_diag/`.

**Re-register** (for example after a runner is removed on GitHub): stop the
unit, run `./config.sh remove --token "$(gh api -X POST repos/amichai-bd/nand2anything/actions/runners/remove-token --jq .token)"`
in its directory, repeat the `config.sh` command above, and start the unit.
**Remove**: stop and disable the unit, run the same `config.sh remove`, then
delete the unit file and the runner directory.

**Keep-alive.** WSL2 stops the distribution when no Windows process holds it.
The runners rely on the existing Windows scheduled tasks; there is no
CI-specific Windows task:

- `Herdr-WSL-KeepAlive` runs at boot and at logon with a stored password,
  so it runs before anyone logs in. It has no time limit and uses
  `IgnoreNew`. It runs `%LOCALAPPDATA%\Herdr\KeepWslAlive.ps1` hidden, which
  loops `wsl.exe -d Ubuntu-24.04 --user <user> --exec /bin/sleep infinity`,
  restarting it 5 s after it exits.
- `WSL-AlwaysOn` runs at logon and every minute. It runs
  `Start-ScheduledTask -TaskName 'Herdr-WSL-KeepAlive'`, which restarts the
  keep-alive if it stopped.

Check both from WSL without changing them:

```text
/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe -NoProfile -Command \
  "Get-ScheduledTask Herdr-WSL-KeepAlive,WSL-AlwaysOn | Select TaskName,State"
```

Recovery after `wsl --shutdown` follows this chain: the keep-alive loop
restarts `wsl.exe` within 5 s; the distribution boots systemd; lingering
starts the user manager; and `default.target` starts both runner units. This
chain has not yet been exercised, because `wsl --shutdown` stops every WSL
agent. Prove it in a planned window with no active agents, as follows:

1. From Windows, run `wsl --shutdown`.
2. Wait about a minute without opening a WSL terminal.
3. Run `wsl -d Ubuntu-24.04 --exec systemctl --user is-active github-runner-n2a.service github-runner-n2a-2.service`
   and the runner listing above. Both must show `active` and `online`.

If they do not, open a WSL terminal; that starts the distribution and the
units.

### Linux vendor inputs in worktrees

`git lfs fetch` populates the clone's shared LFS store. Linux input verification
and staging resolve canonical pointers to that store and check each object's
manifest size and SHA256, so a new worktree can retain its small pointer files.
They do not download or rewrite inputs. This avoids duplicating the archives
in every issue or review worktree. See the
[vendor contract](../tools/n2l-vendor/SPEC.md).

If another tool needs materialized files, run
`git lfs checkout src/nand2linux/sw/third_party` in that worktree after fetching.
This copies local objects into the worktree without network access.

### Verilator

The repository pins Verilator 5.052. Older releases cannot build the pinned
cocotb runner.

```bash
git clone --depth 1 --branch v5.052 https://github.com/verilator/verilator verilator-src
cd verilator-src && autoconf && ./configure --prefix=$HOME/tools/verilator-5.052
make -j$(nproc) && make install
```

Build prerequisites are `autoconf flex bison help2man perl` plus the
compiler. On Ubuntu, also install `libfl-dev zlib1g-dev`.

### Clang and LLD

The existing binary pins match the upstream **LLVM 18.1.8 Ubuntu 18.04
x86_64** release. Version equality alone does not satisfy them. The archive
SHA256 is published by its builder in the
[LLVM release thread](https://discourse.llvm.org/t/18-1-8-has-been-tagged/79726).
The Ubuntu 18.04 `libtinfo5` package supplies its missing `libtinfo.so.5` on
Ubuntu 24.04; its SHA256 is from the
[Ubuntu bionic-updates package index](https://archive.ubuntu.com/ubuntu/dists/bionic-updates/main/binary-amd64/Packages.xz).
Both installs stay beneath the user's tools directory and require no sudo.

From an issue worktree, use a fresh output directory:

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

Stop on any failed download or checksum; do not execute unverified binaries.
Compare the executable hashes with the unchanged
[VGA helper pins](../../src/nand2linux/sw/vga_text/README.md#pinned-local-toolchain-and-bounded-command).
Keep the `ld.lld` invocation name: LLD chooses its driver from `argv[0]`.
The selected headers and sanitizer runtimes support the sanitized host-relay
tests; compilation still obeys the host budget. After verifying the install,
delete the two downloaded archives. Opt in by sourcing `env.sh` only in the
nand2linux command's shell; do not add these exports to the shared shell
profile. For example, after the host-budget gate:

```bash
setsid --wait timeout -k 30 1800 bash -c \
  'source "$HOME/tools/llvm-18.1.8/env.sh"; exec python3 tools/build/regress.py run --level level1 --area linux --jobs 1'
```

This leaves other projects' compiler selection and library environment intact.

### Quartus

Install the **native Linux** Quartus Prime Lite 25.1std on every host kind,
including WSL2. Its project paths stay on the Linux filesystem, and it runs
the repository flows unchanged.

1. Download in a browser from Altera's
   [Quartus Prime Lite 25.1 for Linux](https://www.altera.com/downloads/fpga-development-tools/quartus-prime-lite-edition-design-software-version-25-1-linux)
   page, **Individual Files** tab. Scripted downloads are refused, and the old
   `downloads.intel.com` paths return 404. On WSL2 the browser saves to the
   Windows side; copy the files into the Linux filesystem.

   | File | SHA1 | Needed for |
   | --- | --- | --- |
   | `QuartusLiteSetup-25.1std.0.1129-linux.run` | `ce0773469eacab5b7035c175484625f4ec3737d1` | Quartus itself |
   | `max10-25.1std.0.1129.qdz` | `8936dac1b092853f3b49a67fef22968ec10f8087` | DE10-Lite (`10M50DAF484C7G`) |
   | `cyclone-25.1std.0.1129.qdz` | `835d2b1732549294eed625b692d044135499b5e8` | DE2-115 (`EP4CE115F29C7`) |

2. Verify with `sha1sum` and keep the three files in one directory.
3. Install without the GUI. The installer adds the `.qdz` device files from
   the same directory:

   ```bash
   chmod +x QuartusLiteSetup-25.1std.0.1129-linux.run
   ./QuartusLiteSetup-25.1std.0.1129-linux.run --mode unattended --unattendedmodeui none \
     --accept_eula 1 --installdir $HOME/intelFPGA_lite/25.1
   ```

4. Add the Quartus lines of the shell block above. The installer also appends
   `QSYS_ROOTDIR` to `~/.bashrc`; leave it there.
5. Check that `quartus_sh --version` reports `25.1std.0 Build 1129` and
   `host_check.py check` reports `quartus` PASS at
   `~/intelFPGA_lite/25.1/quartus/bin`.

On a host without an `en_US.UTF-8` locale, Quartus prints a harmless
`setlocale` warning. Generate the locale to silence it: on Ubuntu
`sudo locale-gen en_US.UTF-8`; on Arch, enable the line in
`/etc/locale.gen` and run `sudo locale-gen`.

**WSL2 fallback:** a Windows-only Quartus can run through
`python3 tools/host/host_check.py quartus-shims --dir $HOME/tools/quartus-wsl/bin`
on `PATH`. Known limitation: the nand2doom DE10-Lite synthesis needs the
`altera_sld` staging tracked in #178.

### Claude Code cloud session

[`.claude/hooks/session-start.sh`](../../.claude/hooks/session-start.sh),
registered in `.claude/settings.json`, provisions this inventory at session
start and is a no-op outside a cloud session (`CLAUDE_CODE_REMOTE`). It
installs the core, synth and software items the host check verifies, except
clang/lld, at the canonical locations above. It reads their versions and
locations from `cfg/host.json` and the platform file it names, so it keeps no
copy of them; only the Quartus installer build and its SHA-1s live in the hook.
A missing, malformed or incomplete config stops the hook before it installs
anything. It adds a Python 3.12 virtual environment at `~/tools/n2a-py312` with
cocotb, PyYAML, pytest and Pillow, because the image's default `python3` may be
older than the 3.12 minimum. It exports `PATH`, `VERILATOR`, `QUARTUS_BIN`,
`QUARTUS_ROOTDIR` and `LC_ALL` through `CLAUDE_ENV_FILE`. Every step is skipped
when its tool is present, so a cached container starts in seconds; a fresh one
takes several minutes.

Altera's CDN refuses the cloud container's address, so Quartus comes from the
owner's private Google Drive folder of the three installer files split into
parts below 100 MB. Set its link as `N2A_QUARTUS_GDRIVE_FOLDER` in the cloud
environment's settings; never commit it, because the files are licensed. The
hook downloads the folder with `gdown`, joins the parts, verifies them against
SHA-1s pinned in the hook, installs unattended and then unzips the Cyclone IV
device file, which the installer does not pick up. Without the variable it
skips Quartus and says so. `python3 tools/host/host_check.py check` then prints
`READY`; `python-zstd` stays a warning because the image has no Python 3.14.

### Restricted Debian cloud host (user-space installation)

This route was validated on Debian 13 without root. It requires existing
Python >= 3.12, GCC/G++, make, Perl, zlib headers/libraries, `curl`, `dpkg-deb`,
`git-lfs`, `patch`, `unzip`, and `en_US.utf8`. Inspect those prerequisites first. The
Ubuntu SessionStart hook is not portable unchanged: its apt and locale steps
require system write access. Never bypass a permission denial.

An explicitly permitted writable prefix below `workdir/` is an exception to
the usual home-directory locations. Export actual paths; do not change the
repository's pins to accommodate the host. Commands below match the current
[host pins](../../cfg/host.json) and [platform pins](../../src/nand2linux/cfg/platform.json);
reconcile them with those owners before use after a version change.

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

Download Ubuntu 24.04 (`noble`) packages from the official HTTPS archive.
Verify each `.deb` against its official index SHA256 before extraction. This
does not run maintainer scripts or change the system package database.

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

The existing Debian runtime libraries satisfied these packages in the
validated environment. Check versions and `ldd` on ELF binaries before using
another host. If a dependency is missing, obtain its official verified package
rather than replacing host libraries. Do not substitute newer RISC-V versions.

#### Build-tool relocation and source builds

Extracted autoconf assumes system paths. Relocate its extracted data (not
repository files), expose Flex headers, and point Bison at its installed data:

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

Limit make parallelism to available memory; four jobs were used here. The
`CPATH` setting prevents the `FlexLexer.h` failure seen with an unrelocated
user-space install. Auxiliary DTC programs such as `fdtget` need the installed
`lib` directory on `LD_LIBRARY_PATH`; `dtc` itself passed without that addition.

#### Quartus and environment

Follow the [Quartus procedure](#quartus), including the independently pinned
SHA-1 checks, and the [private cloud download precautions](#claude-code-cloud-session).
Download into a fresh directory under `workdir/`, with the owner's folder URL
only in an environment variable. Disable shell tracing and keep the URL out
of logs. Join chunks in numeric order, verify all three assembled files against
the table above, and stop on a mismatch. Obtain authorization for the vendor
license before using `--accept_eula 1`.

Use `$N2A_TOOLS/intelFPGA_lite/25.1` for `--installdir`; keep MAX 10 adjacent
to the installer and separately unzip the verified Cyclone archive into that
prefix. Verify both families before deleting the private download directory,
chunks and assembled installers. Never republish licensed files. The validated
host already had `en_US.utf8`; inspect `locale -a` rather than attempting an
unauthorized system locale edit.

Save the following in a local `workdir/` environment file, with the selected
absolute `N2A_TOOLS` prefix (replace the example path), and source it for
every task shell:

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

Recheck paths and versions after an environment replacement. This procedure
does not promise cloud persistence, resource allocations or usage quotas.

#### Genuine checkout and acceptance

A connector source export alone cannot satisfy mandatory run recording.
Prefer a supported authenticated clone. When only authenticated Git object
reads are available, exact shallow reconstruction must preserve every blob,
mode, original tree and original signed commit byte sequence, verify all
object hashes against GitHub, mark the original commit shallow, and pass
`git fsck --full`, `git rev-parse HEAD` and `git status --porcelain`. Do not
forge Git output, present a synthetic import commit as upstream, or bypass
recording. Obtain a supported checkout if original metadata cannot be verified.

Run the original commands unchanged; all generated output stays below the
checkout's `workdir/`:

```bash
python3 tools/host/host_check.py check
quartus_sh --tcl_eval get_family_list
python3 tools/build/build.py test n2l_atomic_boundary
python3 tools/build/regress.py run --area tetris --level level1
python3 src/nand2doom/tools/quartus.py --board de2_115
```

Only the documented `python-zstd` warning is expected with `READY` here.
Compile exit zero alone is insufficient: the Quartus launcher also audits
resources, timing and reviewed warnings before its full hardware gate passes.

### RISC-V toolchain on Arch

nand2linux requires each tool's first `--version` line to name GCC 13.2.0 or
binutils 2.42 exactly. Several consumers also run the `riscv64-unknown-elf-*`
names directly, with no override: `n2d_cache_study.py`, `n2d_doom.py` (nm next
to objcopy) and two nand2linux DV tests. Arch's `riscv64-elf-*` packages are
newer and use a different prefix. Common prebuilt bundles do not match
either: xPack `riscv-none-elf` 13.2.0 ships binutils 2.41.

Use the same Ubuntu 24.04 packages as the WSL2 desktop
(`gcc-riscv64-unknown-elf` 13.2.0-11ubuntu1+12,
`binutils-riscv64-unknown-elf` 2.42-1ubuntu1+6). Run them in a distrobox
container and export them under their own names. Distrobox shares `$HOME`, so
repository and `workdir/` paths work unchanged:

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

`host_check.py check` then verifies all five names against the pins
(`riscv-gcc`). This Arch procedure is unvalidated until someone runs it on
the Omarchy host and records it here.

### DTC

```bash
git clone --depth 1 --branch v1.7.2 https://git.kernel.org/pub/scm/utils/dtc/dtc.git dtc-src
make -C dtc-src NO_PYTHON=1 NO_YAML=1 install PREFIX=$HOME/tools/dtc-1.7.2
```

Pass `--dtc $HOME/tools/dtc-1.7.2/bin/dtc` (Ubuntu) or `--dtc /usr/bin/dtc`
(Arch) to the nand2linux boot build.

### Board access

- **Native Linux:** USB-Blaster access for `jtagconfig`/`quartus_pgm` needs a
  udev rule that grants the user the Altera USB device (vendor `09fb`). The
  FTDI UART needs the serial group: `uucp` on Arch, `dialout` on Ubuntu. Log
  out and back in after a group change. Agent sessions keep their old groups
  until restarted.
- **WSL2:** use usbipd-win from Windows to pass the USB-Blaster through to the
  distribution (`usbipd list`, `usbipd bind --busid <id>`,
  `usbipd attach --wsl --busid <id>`); the udev rule then applies inside WSL2.
  This path is unvalidated. Until a board session proves it, the WSL2 board
  tools keep the native Windows Python and Quartus paths their SPECs define.

## Validation record

Run on the WSL2 desktop (Ubuntu 24.04), 2026-10-05:
- native Quartus 25.1std install;
- Verilator 5.052 and DTC 1.7.2 source builds;
- cocotb, Pillow, PyYAML and pytest present;
- Ubuntu's RISC-V GCC 13.2.0 / binutils 2.42.

The host check reported `READY`, and `python3 src/nand2doom/tools/quartus.py`
(DE10-Lite) passed its full hardware gate natively.

The Arch commands are the documented package names. The Omarchy laptop's
recorded regression profiles show Python 3.14.8, Verilator 5.052 and cocotb
2.1.0. Run `host_check.py check` there after any change and record the result
on this page.


Run on a restricted Debian 13 cloud workspace, 2026-10-10, source
`d323791df0cfcad08bb7938bc4de494defd8ca45` (unchanged original main):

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

Timing comparisons use identical source, pins and QSF/SDC. Elapsed times are
observations, not normalized CPU benchmarks; Quartus used the unchanged
two-processor QSF setting. Compilation reported zero errors and 96 warnings,
all accepted by the unchanged repository audit. Evidence belongs under
`workdir/quartus/n2d_de2_115/`: `evidence.json`, `compile.log`, `audit.log` and
`output_files/n2d_de2_115.sta.rpt`. Tetris results are under
`workdir/regression/<run-id>/summary.json`; atomic evidence is under
`workdir/cocotb/n2l_atomic_boundary/`. No physical board claim is made.

A separate freestanding RV32IMA/Zicsr ILP32 compile/link smoke passed with
GCC 13.2.0 and binutils 2.42 (`readelf`, `nm`, `objdump`, `objcopy`). DTC 1.7.2
passed a byte-identical DTS/DTB round trip. The private Quartus downloads were
removed after version and family validation.
