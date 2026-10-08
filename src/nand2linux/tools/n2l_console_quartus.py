"""FPGA · SOF · Programmed detectors and the Synthesize / Program runners for the console strip.

Detectors are cheap and explicit: `detect_fpga` runs `jtagconfig` once (≈0.4 s measured) and parses
the cable/chain with the shared programmer parser; `newest_sof` scans the known SOF locations below
`workdir/` and `sof_status` compares the staged snapshot's recorded RTL source hashes with the current
tree to flag a stale SOF; `boot_dir_status` compares a configured boot ROM directory's recorded input
digests with the checkout and names the changed inputs, and `rebuild_boot_dir` builds a fresh stamped
sibling (`bootYYYYMMDD-NN`, never overwriting) and moves the `boot_dir` setting to it. `synthesize`
builds the boot ROM directory from the current sources
(`n2l_boot_build.py`, ≈1 s) unless a directory is configured, then reuses the canonical staged flow
(`n2l_quartus.py --stage --boot` then `quartus_sh --flow compile`, ≈152 s measured) and `program` issues exactly one `quartus_pgm`
SRAM configuration of a named SOF. Every runner streams its log through the pipeline `StepRun`, has a
finite deadline, kills its whole process group on cancel/timeout and writes `result.json` next to the
log. Nothing here touches the UART; programming resets the CPU, so the app requires the UART to be
disconnected first and the Programmed chip stays "last known" until the Linux prompt syncs again.
"""
from __future__ import annotations
import hashlib
import json
import math
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

from src.nand2linux.tools.n2l_console_sdk import repository_root

CHECKOUT = Path(__file__).resolve().parents[3]
WSL_QUARTUS_BIN = '/mnt/c/altera_lite/25.1std/quartus/bin64'   # Windows Quartus seen from WSL
NATIVE_QUARTUS_BIN = str(Path.home() / 'intelFPGA_lite/25.1/quartus/bin')   # native Linux install
# The machine default (setting): the native Linux install when present, else the WSL one
QUARTUS_BIN = NATIVE_QUARTUS_BIN if Path(NATIVE_QUARTUS_BIN).is_dir() else WSL_QUARTUS_BIN
# Board selection. nand2linux has one board, the DE2-115 (wiki/project/architecture.md). The
# persisted console setting `board` is `auto` (default) or `de2_115`; the N2L_BOARD environment
# variable is an explicit per-process override of it. `auto` takes the board from the last
# jtagconfig detection (the first device's IDCODE) and refuses any other device. The board has
# exactly one n2l_quartus.py --board value, Quartus project and FPGA IDCODE; programming refuses
# a detected device that is not the board's.
BOARD_PROJECTS = {'de2_115': 'n2l_de2_115'}
BOARD_IDCODES = {'de2_115': '020F70DD'}   # Cyclone IV EP4CE115
BOARD_SETTINGS = ('auto', *BOARD_PROJECTS)
QSF_DIR = 'src/nand2linux/fpga'                                 # where n2l_quartus stages the project (the QSF's directory)
LEGACY_QSF_DIR = 'src/nand2linux/fpga/cached'                    # recorded evidence runs of the earlier board profile
# Compile cap: the DE2-115 n2l compile takes ~45-60 min on a 4-core host; the cap only stops a
# hung flow, never a healthy one.
SYNTH_TIMEOUTS = {'de2_115': 5400}


def normal_idcode(idcode):
    """jtagconfig prints bare hex; accept an optional 0x prefix and any case."""
    text = str(idcode or '').strip().upper()
    return text[2:] if text.startswith('0X') else text


def board_for_idcode(idcode):
    """The board whose FPGA has this IDCODE, or None for any other device."""
    return next((board for board, code in BOARD_IDCODES.items() if code == normal_idcode(idcode)), None)


def resolve_board(setting='auto', detected_idcode=None, env=None):
    """The effective board: N2L_BOARD when set, else an explicit setting, else (auto) the detected
    device's board. Raises ValueError naming what to do when none applies."""
    env = os.environ if env is None else env
    override = env.get('N2L_BOARD')
    if override:
        if override not in BOARD_PROJECTS:
            raise ValueError(f'N2L_BOARD={override!r}: expected one of {sorted(BOARD_PROJECTS)}')
        return override
    setting = setting or 'auto'
    if setting not in BOARD_SETTINGS:
        raise ValueError(f'board setting {setting!r}: expected one of {list(BOARD_SETTINGS)}')
    if setting != 'auto':
        return setting
    board = board_for_idcode(detected_idcode)
    if board is None:
        raise ValueError('board unknown: detect the FPGA (FPGA chip) or choose the board in Settings'
                         if not detected_idcode else
                         f'detected IDCODE {detected_idcode} is not the DE2-115 ({BOARD_IDCODES["de2_115"]}); '
                         'nand2linux supports only the DE2-115')
    return board


def check_device(board, detected_idcode):
    """Programming gate: the detected first device must be the selected board's FPGA."""
    if not detected_idcode:
        raise ValueError('detect the FPGA first (FPGA chip): the device must match the selected board')
    if normal_idcode(detected_idcode) != BOARD_IDCODES[board]:
        found = board_for_idcode(detected_idcode)
        raise ValueError(f'board mismatch: selected {board} ({BOARD_IDCODES[board]}) but the cable reports '
                         f'{found or "an unknown device"} ({normal_idcode(detected_idcode)}); nothing programmed')


def project(board):
    return BOARD_PROJECTS[board]


def sof_name(board):
    return project(board) + '.sof'                               # only the Linux project's bitstream is ever a candidate


def sof_patterns(board):
    name = sof_name(board)
    return ('workdir/console/quartus/*/stage/' + QSF_DIR + '/output_files/' + name,          # the console's own runs
            'workdir/console/quartus/*/stage/' + LEGACY_QSF_DIR + '/output_files/' + name,   # imported evidence copies
            'workdir/*/project/output_files/' + name,
            'workdir/*/project/' + LEGACY_QSF_DIR + '/output_files/' + name,
            'workdir/*/output_files/' + name)


PROGRAM_TIMEOUT_S = 120
DETECT_TIMEOUT_S = 15
PROGRAM_OK = ('Configuration succeeded', 'Successfully performed operation(s)')


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def windows_path(path, distro='Ubuntu'):
    """A WSL path as the Windows tools see it: drive letters for /mnt/<x>, \\\\wsl.localhost otherwise."""
    path = Path(path)
    if len(path.parts) >= 4 and path.parts[1] == 'mnt' and re.fullmatch('[a-zA-Z]', path.parts[2]):
        return path.parts[2].upper() + ':\\' + '\\'.join(path.parts[3:])
    if not re.fullmatch('[A-Za-z0-9_.-]{1,80}', distro or ''):
        raise ValueError('explicit WSL distribution required for Windows-accessible paths')
    return '\\\\wsl.localhost\\' + distro + str(path).replace('/', '\\')


def tools(quartus_bin=QUARTUS_BIN):
    """The three executables the runners use (Windows `.exe` under WSL, else the native Linux
    binary); existence is checked, nothing is run."""
    base = Path(quartus_bin)
    found = {name: (base / (name + '.exe') if (base / (name + '.exe')).is_file() else base / name)
             for name in ('jtagconfig', 'quartus_sh', 'quartus_pgm')}
    for name, path in found.items():
        if not path.is_file():
            raise ValueError(f'{name}: {path} is not a file — set the Quartus bin directory in Settings')
    return found


def parse_chain(text):
    """Plain jtagconfig output: cables with their device chains; diagnostics and empty chains fail.
    Same shape as tools/build/fpga_program.parse_chain (the dashboard programmer's parser)."""
    if not isinstance(text, str) or not text.strip() or len(text) > 65536:
        raise ValueError('missing or oversized JTAG identity')
    result = []
    for raw in text.splitlines():
        if not raw.strip():
            continue
        cable = re.fullmatch(r'([1-9][0-9]*)\) ([A-Za-z0-9 _.:/+()\[\]\\-]{1,160})', raw)
        if cable:
            result.append(dict(index=int(cable[1]), cable=cable[2], chain=[]))
            continue
        device = re.fullmatch(r'\s+([0-9A-Fa-f]{8})\s+([A-Za-z0-9_().|/+ -]{1,160})', raw)
        if device and result and device[1].upper() not in ('00000000', 'FFFFFFFF'):
            result[-1]['chain'].append(dict(idcode=device[1].upper(), name=device[2].strip()))
            continue
        raise ValueError('unrecognized JTAG identity line: ' + raw.strip()[:80])
    if not result or any(not item['chain'] for item in result):
        raise ValueError('no cable with a device chain: ' + text.strip().splitlines()[0][:80])
    return result


def _run(argv, *, cwd, timeout, note, cancel=None, env=None):
    """One child with a finite deadline; lines go to `note` as they arrive (a reader thread, so a
    silent hang still hits the deadline); cancel/timeout kill the whole process group."""
    import threading
    proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, start_new_session=True, text=True, errors='replace')
    lines, seen = [], 0

    def reader():
        for line in proc.stdout:
            lines.append(line.rstrip('\r\n'))
    thread = threading.Thread(target=reader, daemon=True); thread.start()
    started = time.monotonic()
    while True:
        while seen < len(lines):
            note(lines[seen]); seen += 1
        if proc.poll() is not None and not thread.is_alive():
            break
        reason = ('cancelled' if cancel is not None and cancel.is_set() else
                  f'timeout after {timeout} s' if time.monotonic() - started > timeout else None)
        if reason:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait(timeout=5)
            thread.join(timeout=5); proc.stdout.close()
            raise RuntimeError(f'{Path(argv[0]).name}: {reason}')
        time.sleep(0.1)
    while seen < len(lines):
        note(lines[seen]); seen += 1
    thread.join(timeout=5)
    proc.stdout.close()
    return proc.returncode, lines


def detect_fpga(quartus_bin=QUARTUS_BIN, *, timeout=DETECT_TIMEOUT_S, note=lambda line: None):
    """One jtagconfig run: the cable and device chain, or a ValueError with jtagconfig's own text."""
    exe = tools(quartus_bin)['jtagconfig']
    rc, lines = _run([str(exe)], cwd=str(exe.parent), timeout=timeout, note=note)
    text = '\n'.join(lines)
    if rc != 0:
        raise ValueError(f'jtagconfig exited {rc}: {text.strip()[:160] or "no output"}')
    chains = parse_chain(text)
    # Enumeration order must never choose the synthesis/programming target: exactly one cable
    # with exactly one device identifies it, anything else is refused.
    if len(chains) != 1:
        raise ValueError(f'ambiguous JTAG target: {len(chains)} cables ('
                         + ', '.join(item['cable'] for item in chains) + '); connect exactly one board')
    first = chains[0]
    if len(first['chain']) != 1:
        raise ValueError(f"ambiguous JTAG target: {len(first['chain'])} devices on {first['cable']}; "
                         'the board chain must hold exactly its FPGA')
    return {'cable': first['cable'], 'chain': first['chain'], 'device': first['chain'][0]['name'],
            'idcode': first['chain'][0]['idcode'], 'cables': 1, 'text': text}


def newest_sof(root=None, board='de2_115'):
    """The newest board project SOF below the known locations (mtime), or None; other projects' bitstreams never qualify."""
    roots = {repository_root(root or CHECKOUT), Path(root) if root else CHECKOUT}   # main checkout and this checkout
    found = []
    for base in roots:
        for pattern in sof_patterns(board):
            found.extend(p for p in base.glob(pattern) if p.is_file() and not p.is_symlink())
    if not found:
        return None
    return max(found, key=lambda p: p.stat().st_mtime)


def _generated_entries(manifest):
    """Files the staging itself generates under the QSF directory (rewritten QSF, QPF, the audit
    script of earlier stagings, ROM MIFs): they are not working-tree sources and never make a SOF stale."""
    if not isinstance(manifest, dict) or not isinstance(manifest.get('qsf'), str):
        return set()
    qsf = Path(manifest['qsf']); qsf_dir = qsf.parent.as_posix()
    names = {manifest['qsf'], f"{qsf_dir}/{qsf.stem}.qpf", f"{qsf_dir}/audit.tcl"}
    for record in (manifest.get('rom_images') or {}).values():
        if isinstance(record, dict) and isinstance(record.get('mif'), str):
            names.add(f"{qsf_dir}/{record['mif']}")
    for record in (manifest.get('vendor_libraries') or {}).values():
        if isinstance(record, dict) and isinstance(record.get('staged'), str):
            names.add(record['staged'])
    return names


def _snapshot_files(sof):
    """The staged snapshot's recorded input hashes next to a SOF (either manifest shape) without the
    staging-generated entries, or {}."""
    candidates = [sof.parent.parent / 'inputs.json']                     # staged project dir (retained runs)
    for depth in (4, 5):                                                  # n2l_quartus stage root: stage/<QSF dir>/output_files
        if len(sof.parents) > depth:
            candidates.append(sof.parents[depth] / 'inputs.json')
    for candidate in candidates:
        if candidate.is_file():
            try:
                data = json.loads(candidate.read_text())
            except ValueError:
                continue
            files = data.get('files', data) if isinstance(data, dict) else {}
            skip = _generated_entries(data)
            return {k: v for k, v in files.items() if isinstance(k, str) and isinstance(v, str) and k not in skip}
    return {}


def sof_status(root=None, sof=None, board='de2_115'):
    """Newest SOF of the board's project with age and a stale flag: stale when any recorded `src/` input
    hash differs from the console's own working tree (a SOF without a recorded snapshot is unverifiable,
    not stale). `root` is the console's checkout, a worktree included; the scan also covers the main one."""
    root = Path(root) if root else CHECKOUT
    sof = Path(sof) if sof else newest_sof(root, board)
    if sof is None:
        return {'path': None, 'stale': None, 'board': board, 'detail': f'no {sof_name(board)} found below workdir/ — Synthesize'}
    files = _snapshot_files(sof)
    changed = []
    for rel, digest in files.items():
        if rel.startswith('src/'):
            path = root / rel
            if not path.is_file() or sha256(path) != digest:
                changed.append(rel)
    stat = sof.stat()
    tracked = sum(1 for rel in files if rel.startswith('src/'))
    if not tracked:
        stale, detail = None, 'no recorded source snapshot; freshness unknown'
    elif changed:
        stale, detail = True, f'STALE: {len(changed)} of {tracked} recorded sources changed'
    else:
        stale, detail = False, f'sources unchanged ({tracked} recorded)'
    return {'path': str(sof), 'name': sof.name, 'bytes': stat.st_size, 'mtime': stat.st_mtime, 'sha256': sha256(sof),
            'stale': stale, 'changed': changed[:10], 'detail': detail, 'board': board}


def run_dir(checkout=None):
    """A fresh run directory below the *checkout's* workdir/ (the boot builder and n2l_quartus refuse
    outputs outside their own checkout, so a console launched from a worktree keeps its runs there)."""
    return Path(checkout or CHECKOUT) / 'workdir/console/quartus' / time.strftime('%Y%m%d-%H%M%S')


def boot_dir_status(boot_dir, checkout=None):
    """The configured boot ROM directory against the checkout Synthesize would stage it from (filesystem
    facts, no tool runs): `stale` is the list of changed declared inputs (`n2l_quartus.stale_boot_inputs`
    shape), [] when fresh, None when the directory carries no readable N2L1 manifest; `detail` is the
    one line the SOF chip and the Synthesize dialog show. A blank setting means "build it" and is never stale."""
    checkout = Path(checkout) if checkout else CHECKOUT
    if not boot_dir:
        return {'path': '', 'name': '', 'stale': [], 'detail': 'boot ROM built from the current sources at Synthesize'}
    boot = Path(boot_dir)
    manifest_path = boot / 'manifest.json'
    if not (boot / 'boot_loader.bin').is_file() or not manifest_path.is_file():
        return {'path': str(boot), 'name': boot.name, 'stale': None,
                'detail': f'{boot.name}: no boot_loader.bin/manifest.json — Settings → Advanced'}
    try:
        inputs = json.loads(manifest_path.read_text()).get('inputs')
    except (ValueError, AttributeError):
        inputs = None
    if not isinstance(inputs, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in inputs.items()):
        return {'path': str(boot), 'name': boot.name, 'stale': None, 'detail': f'{boot.name}: manifest.json is not an N2L1 producer manifest'}
    from src.nand2linux.tools import n2l_quartus
    stale = n2l_quartus.stale_boot_inputs(inputs, checkout)
    detail = (f'boot inputs stale: {n2l_quartus.stale_boot_text(stale)} — {boot.name} was built before they changed'
              if stale else f'{boot.name}: boot inputs fresh ({len(inputs)} recorded)')
    return {'path': str(boot), 'name': boot.name, 'stale': stale, 'detail': detail}


def stale_names(stale):
    """Short input names for dialog text (`memory_map.h, nand2linux.dts`)."""
    return ', '.join(Path(c['name']).name for c in stale or [])


def stamped_boot_dir(old_dir, checkout=None, stamp=None):
    """The fresh sibling a rebuild writes: `boot<YYYYMMDD>-NN` with the first free NN next to the old
    directory, or below `workdir/console/boot/` of the checkout when the old one is not under that
    checkout's workdir/ (the builder refuses outputs elsewhere). Naming creates nothing and never
    names an existing path, so the old directory is never overwritten."""
    checkout = Path(checkout) if checkout else CHECKOUT
    workdir = (checkout / 'workdir').resolve()
    parent = Path(old_dir).absolute().parent
    if not parent.resolve().is_relative_to(workdir):
        parent = checkout / 'workdir/console/boot'
    stamp = stamp or time.strftime('%Y%m%d')
    for index in range(1, 100):
        candidate = parent / f'boot{stamp}-{index:02d}'
        if not candidate.exists() and not candidate.is_symlink():
            return candidate
    raise ValueError(f'no free boot{stamp}-NN name below {parent}')


def build_boot_dir(out, *, step, checkout=None, log=None):
    """One `n2l_boot_build.py --output OUT` run from `checkout` (≈1 s, 120 s cap) streaming into the step;
    the transcript goes to `log` when given. Returns the built directory."""
    checkout = Path(checkout) if checkout else CHECKOUT
    rc, lines = _run([sys.executable, '-B', str(checkout / 'src/nand2linux/tools/n2l_boot_build.py'), '--output', str(out)],
                     cwd=str(checkout), timeout=120, note=step.note, cancel=step.cancel)
    if log:
        Path(log).write_text('\n'.join(lines) + '\n')
    if rc != 0:
        raise RuntimeError(f'boot ROM build failed (exit {rc})' + (f'; see {log}' if log else ''))
    return Path(out)


def rebuild_boot_dir(step, settings, *, checkout=None, save=None):
    """A stale configured boot ROM directory → a fresh stamped sibling built from the current sources
    with the same builder Synthesize uses, then the `boot_dir` setting moved to it through the settings
    writer (`n2l_console_setup.save`). The old directory is kept untouched. Returns the updated settings
    dict; the step log records old → new."""
    old = settings.get('boot_dir') or ''
    if not old:
        raise ValueError('no boot ROM directory configured: Synthesize builds one from the current sources')
    new = stamped_boot_dir(old, checkout)
    step.note(f'boot ROM: rebuilding {old} → {new} (n2l_boot_build.py) …')
    build_boot_dir(new, step=step, checkout=checkout)
    updated = {**settings, 'boot_dir': str(new)}
    if save is None:
        from src.nand2linux.tools import n2l_console_setup as setup
        save = setup.save
    save(updated)
    step.note(f'boot ROM: settings boot_dir {old} → {new}')
    return updated


def synthesize(step, *, board, boot_dir='', quartus_bin=QUARTUS_BIN, root=None, output=None, timeout=None, checkout=None):
    """Build the boot ROM directory from the current sources (unless `boot_dir` names one), stage the
    canonical project from it and compile; returns the result dict. `checkout` is the source tree the
    boot ROM and the staged project come from (default: this module's checkout). A configured directory
    whose declared inputs changed fails closed here naming them (the app offers the rebuild first)."""
    checkout = Path(checkout) if checkout else CHECKOUT
    timeout = SYNTH_TIMEOUTS[board] if timeout is None else timeout
    exe = tools(quartus_bin)['quartus_sh']
    out = Path(output) if output else run_dir(checkout)
    out.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    if boot_dir:
        if not (Path(boot_dir) / 'boot_loader.bin').is_file():
            raise ValueError(f'boot ROM directory without boot_loader.bin: {boot_dir} (Settings → Advanced, or leave blank to build one)')
        status = boot_dir_status(boot_dir, checkout)
        if status['stale']:
            raise ValueError(f"{status['detail']} — Rebuild boot dir and synthesize (SOF chip), or leave the setting blank")
        step.note(f'boot ROM: using {boot_dir}')
    else:
        step.note('boot ROM: building from the current sources (n2l_boot_build.py) …')
        boot_dir = build_boot_dir(out / 'boot', step=step, checkout=checkout, log=out / 'boot.log')
    step.note(f'stage: n2l_quartus.py --stage --boot {boot_dir} → {out / "stage"}')
    stage_argv = [sys.executable, '-B', str(checkout / 'src/nand2linux/tools/n2l_quartus.py'), '--stage',
                  '--boot', str(boot_dir), '--output', str(out / 'stage'), '--board', board,
                  '--quartus-root', str(Path(quartus_bin).parent)]
    rc, lines = _run(stage_argv, cwd=str(checkout), timeout=120, note=lambda line: None, cancel=step.cancel)
    (out / 'stage.log').write_text('\n'.join(lines) + '\n')
    if rc != 0:
        raise RuntimeError(f'stage failed (exit {rc}); see {out / "stage.log"}')
    try:
        staged = json.loads('\n'.join(lines))
    except ValueError:
        raise RuntimeError(f'stage printed no plan JSON; see {out / "stage.log"}') from None
    name = staged.get('project') or project(board)          # the plan names the QSF; the project is the pinned one
    project_dir = out / 'stage' / Path(staged['qsf']).parent
    step.note(f'compile: quartus_sh --flow compile {name} in {project_dir} (~{int(timeout)} s cap)')
    step.fraction = None
    rc, lines = _run([str(exe), '--flow', 'compile', name], cwd=str(project_dir), timeout=timeout,
                     note=step.note, cancel=step.cancel)
    (out / 'compile.log').write_text('\n'.join(lines) + '\n')
    sof = project_dir / 'output_files' / (name + '.sof')
    result = {'status': 'ok' if rc == 0 and sof.is_file() else 'failed', 'rc': rc, 'seconds': round(time.monotonic() - started, 1),
              'sof': str(sof) if sof.is_file() else None, 'sof_sha256': sha256(sof) if sof.is_file() else None,
              'board': board, 'boot_dir': str(boot_dir), 'stage_manifest_sha256': staged['staged']['manifest_sha256'],
              'log': str(out / 'compile.log'), 'warnings': sum(1 for line in lines if line.startswith('Warning')),
              'errors': sum(1 for line in lines if line.startswith('Error'))}
    (out / 'result.json').write_text(json.dumps(result, indent=1) + '\n')
    if result['status'] != 'ok':
        raise RuntimeError(f'compile exited {rc}; see {out / "compile.log"}')
    return result


def check_sof(board, sof):
    """The SOF must be the selected board's own project bitstream."""
    sof = Path(sof)
    if sof.name != sof_name(board):
        raise ValueError(f'{sof_name(board)} required: {sof}')
    return sof


def verify_target(found, *, cable, board, idcode, position=1):
    """A fresh detection must name exactly the confirmed target: the same cable, its one device at
    `position`, the same IDCODE, and that IDCODE is the board's FPGA."""
    if found['cable'] != cable:
        raise ValueError(f"JTAG cable changed: confirmed {cable!r}, now {found['cable']!r}; detect again")
    if int(position) != 1 or len(found['chain']) != 1:
        raise ValueError(f'JTAG position {position} is not the one device on {cable}')
    if normal_idcode(found['idcode']) != normal_idcode(idcode):
        raise ValueError(f"JTAG device changed: confirmed {normal_idcode(idcode)}, now "
                         f"{normal_idcode(found['idcode'])}; detect again")
    check_device(board, found['idcode'])


def program(step, *, sof, cable, board, idcode, quartus_bin=QUARTUS_BIN, position=1, distro='Ubuntu', root=None,
            output=None, timeout=PROGRAM_TIMEOUT_S, admission=None):
    """Exactly one `quartus_pgm -c CABLE -m jtag -o p;SOF@POS`; success needs exit 0 and the tool's own
    success line. Refused before any tool runs unless the SOF is the selected board's project and the
    confirmed device (`idcode`) is that board's FPGA; then a fresh `jtagconfig` must show that same
    cable, device and IDCODE before the programmer runs. Resets the CPU: the caller confirms and
    disconnects the UART first. `timeout` is one prospective phase budget,
    including fresh detection and programming; a late success is rejected."""
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('finite positive program phase timeout required')
    started = last = time.monotonic()
    if not math.isfinite(started):
        raise ValueError('invalid monotonic program clock')
    deadline = started + timeout
    if not math.isfinite(deadline):
        raise ValueError("invalid program deadline")
    def remaining():
        nonlocal last
        now = time.monotonic()
        if not math.isfinite(now) or now < last:
            raise RuntimeError('program monotonic clock rollback/invalid')
        last = now
        if now >= deadline:
            raise RuntimeError('program phase timeout; no retry')
        return deadline-now
    check_device(board, idcode)
    sof = check_sof(board, sof)
    if not sof.is_file():
        raise ValueError(f'{sof_name(board)} required: {sof}')
    exe = tools(quartus_bin)['quartus_pgm']
    if not cable:
        raise ValueError('detect the cable first (FPGA chip)')
    if admission is not None:
        admission()  # candidate source/driver identity, before the first device command
    remaining()
    # The confirmed identity may be stale (board swapped, cable replugged): re-establish it now.
    verify_target(detect_fpga(quartus_bin, timeout=min(DETECT_TIMEOUT_S, remaining()), note=step.note),
                  cable=cable, board=board, idcode=idcode, position=position)
    remaining()
    out = Path(output) if output else run_dir()
    out.mkdir(parents=True, exist_ok=False)
    digest = sha256(sof)
    target = windows_path(sof, distro) if exe.suffix == '.exe' else str(sof.resolve())   # native tools take the Linux path
    argv = [str(exe), '-c', str(cable), '-m', 'jtag', '-o', f'p;{target}@{int(position)}']
    step.note('program: ' + ' '.join(argv[1:]))
    rc, lines = _run(argv, cwd=str(exe.parent), timeout=remaining(), note=step.note, cancel=step.cancel)
    (out / 'program.log').write_text('\n'.join(lines) + '\n')
    error = None
    try:
        remaining()
    except RuntimeError as exc:
        error = str(exc)
    ok = error is None and rc == 0 and any(marker in line for line in lines for marker in PROGRAM_OK)
    result = {'status': 'ok' if ok else 'failed', 'rc': rc, 'seconds': round(last - started, 1),
              'phase_start_monotonic': started, 'phase_end_monotonic': last,
              'phase_deadline_monotonic': deadline, 'error': error,
              'sof': str(sof), 'sof_sha256': digest, 'board': board, 'idcode': normal_idcode(idcode), 'cable': cable, 'position': int(position), 'log': str(out / 'program.log')}
    (out / 'result.json').write_text(json.dumps(result, indent=1) + '\n')
    if not ok:
        if error:
            raise RuntimeError(error+'; see '+str(out / 'program.log'))
        raise RuntimeError(f'quartus_pgm exited {rc} without a success line; see {out / "program.log"}')
    return result
