#!/usr/bin/env python3
"""n2l FPGA history: fit one historical commit on the DE2-115 and parse its reports.

Owner document: wiki/src/nand2linux/perf-history.md ("FPGA (DE2-115)" and Method).
``n2l_perf_update.py fpga --pr N`` drives this module; it is not a user entry point.

A measurement checks the commit out as a detached ``worktrees/fpga-<sha7>`` and runs
that commit's own flow, unchanged:

  n2l_boot_build.py --output B  ->  n2l_quartus.py --stage --boot B --output S
  ->  quartus_sh --flow compile n2l_de2_115  ->  quartus_sta -t <worst-path query>

The reports are parsed into the row's ``fpga`` section, a small JSON copy is kept
below the caller's log directory, and the worktree is removed.
"""
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
REVISION = 'n2l_de2_115'
DEVICE = 'EP4CE115F29C7'
CORNERS = ('slow_1200mv_85c', 'slow_1200mv_0c', 'fast_1200mv_0c')
CORNER_TITLES = {'slow_1200mv_85c': 'Slow 1200mV 85C', 'slow_1200mv_0c': 'Slow 1200mV 0C',
                 'fast_1200mv_0c': 'Fast 1200mV 0C'}
COMPILE_TIMEOUT_S = 4 * 3600
STEP_TIMEOUT_S = 900

# Device totals reported in the fit summary are used for percentages; these keys
# name the fit-summary lines.
RESOURCES = {
    'le': 'Total logic elements',
    'registers': 'Total registers',
    'memory_bits': 'Total memory bits',
    'multipliers': 'Embedded Multiplier 9-bit elements',
    'plls': 'Total PLLs',
    'pins': 'Total pins',
}

# One worst setup path per clock at the slow 85C corner. Each line is a JSON
# object so the parser needs no Tcl list handling.
WORST_PATH_TCL = r'''
project_open {revision} -revision {revision}
create_timing_netlist -model slow -temperature 85 -voltage 1200
read_sdc
update_timing_netlist
proc json_str {{s}} {{ return [string map {{\\ \\\\ \" \\\"}} $s] }}
set out [open {out} w]
foreach_in_collection clk [all_clocks] {{
    set name [get_clock_info -name $clk]
    set paths [get_timing_paths -setup -to_clock $name -npaths 1]
    foreach_in_collection p $paths {{
        set from [get_node_info -name [get_path_info $p -from]]
        set to [get_node_info -name [get_path_info $p -to]]
        set fc [get_clock_info -name [get_path_info $p -from_clock]]
        set tc [get_clock_info -name [get_path_info $p -to_clock]]
        puts $out [format {{{{"clock":"%s","slack":%s,"from":"%s","to":"%s","from_clock":"%s","to_clock":"%s","data_delay":%s,"levels":%s}}}} \
            [json_str $name] [get_path_info $p -slack] [json_str $from] [json_str $to] \
            [json_str $fc] [json_str $tc] [get_path_info $p -data_delay] [get_path_info $p -num_logic_levels]]
    }}
}}
close $out
delete_timing_netlist
project_close
'''


# ------------------------------------------------------------------ parsing
def _int(text):
    return int(text.replace(',', ''))


def _table(report, title):
    """Rows (lists of stripped cells) of the report panel whose title line is exactly ``; <title> ;``."""
    lines = report.splitlines()
    for i, line in enumerate(lines):
        if line.strip().strip(';').strip() == title:
            rows, seen_header = [], False
            for row in lines[i + 1:]:
                if not row.strip():
                    break
                if row.startswith('+'):
                    continue
                cells = [c.strip() for c in row.strip().strip(';').split(';')]
                if not seen_header:
                    seen_header = True
                    continue
                rows.append(cells)
            return rows
    return None


def parse_fit_summary(text):
    first = text.splitlines()[0] if text.splitlines() else ''
    util = {}
    for key, label in RESOURCES.items():
        m = re.search(rf'^{re.escape(label)} : ([\d,]+)(?: / ([\d,]+))?', text, re.M)
        if m:
            used = _int(m.group(1))
            total = _int(m.group(2)) if m.group(2) else None
            util[key] = {'used': used, 'total': total,
                         'pct': round(100.0 * used / total, 1) if total else None}
    # Each EP4CE115 logic element holds one register, so LEs bound the registers.
    if 'registers' in util and util.get('le', {}).get('total'):
        reg = util['registers']
        reg['total'] = util['le']['total']
        reg['pct'] = round(100.0 * reg['used'] / reg['total'], 1)
    status = re.match(r'Fitter Status : (\w+)', first)
    version = re.search(r'^Quartus Prime Version : (.+)$', text, re.M)
    device = re.search(r'^Device : (.+)$', text, re.M)
    return {'status': status.group(1) if status else None,
            'version': version.group(1).strip() if version else None,
            'device': device.group(1).strip() if device else None,
            'utilization': util}


def parse_m9k(fit_report):
    m = re.search(r'^; M9Ks\s*;\s*([\d,]+) / ([\d,]+)', fit_report, re.M)
    if not m:
        return None
    used, total = _int(m.group(1)), _int(m.group(2))
    return {'used': used, 'total': total, 'pct': round(100.0 * used / total, 1)}


def parse_sta(report):
    """Per-corner, per-clock setup/hold slack and TNS, Fmax per clock, and the
    unconstrained-paths summary from a TimeQuest .sta.rpt."""
    corners = {}
    for corner, title in CORNER_TITLES.items():
        entry = {}
        for kind in ('setup', 'hold'):
            rows = _table(report, f'{title} Model {kind.capitalize()} Summary') or []
            entry[kind] = {r[0]: {'slack': float(r[1]), 'tns': float(r[2])}
                           for r in rows if len(r) >= 3 and _is_number(r[1])}
        fmax = _table(report, f'{title} Model Fmax Summary') or []
        entry['fmax_mhz'] = {r[2]: float(r[0].split()[0]) for r in fmax
                             if len(r) >= 3 and r[0].endswith('MHz')}
        entry['restricted_fmax_mhz'] = {r[2]: float(r[1].split()[0]) for r in fmax
                                        if len(r) >= 3 and r[1].endswith('MHz')}
        corners[corner] = entry
    unconstrained = {}
    for r in _table(report, 'Unconstrained Paths Summary') or []:
        if len(r) >= 3 and r[1].isdigit():
            unconstrained[r[0]] = {'setup': int(r[1]), 'hold': int(r[2]) if r[2].isdigit() else None}
    return {'corners': corners, 'unconstrained': unconstrained}


def _is_number(text):
    try:
        float(text)
    except ValueError:
        return False
    return True


def parse_compile_log(text):
    """Errors and warnings from the flow's final line, critical warnings by line."""
    m = None
    for m in re.finditer(r'Quartus Prime Full Compilation was (successful|unsuccessful)\. (\d+) errors?, (\d+) warnings?', text):
        pass
    return {'success': bool(m and m.group(1) == 'successful'),
            'errors': int(m.group(2)) if m else None,
            'warnings': int(m.group(3)) if m else None,
            'critical_warnings': len(re.findall(r'^Critical Warning', text, re.M))}


def failure_reason(text, rc):
    """The n/a reason for a failed compile: the error count and the first
    numbered Quartus error, without its knowledge-base boilerplate and paths."""
    health = parse_compile_log(text)
    reason = f'Quartus compile failed (exit {rc}, {health["errors"]} errors)'
    line = re.search(r'^Error \((\d+)\): (.*)$', text, re.M)
    if line:
        message = re.split(r' Check for and fix| The Intel FPGA| File: ', line.group(2))[0].strip()
        reason += f': Error ({line.group(1)}) {message}'
        # The location of that same error, when it names a repository source.
        where = re.search(r' File: \S*?/(src/\S+) Line: (\d+)', line.group(2))
        if where:
            reason += f' [{where.group(1)}:{where.group(2)}]'
    return reason


def parse_worst_paths(text):
    paths = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            p = json.loads(line)
            p['slack'] = round(float(p['slack']), 3)
            p['data_delay'] = round(float(p['data_delay']), 3)
            p['levels'] = int(p['levels'])
            paths.append(p)
    return paths


def summarize(sta):
    """Worst setup/hold slack and TNS per corner, over all clocks; and overall minima."""
    worst = {}
    for corner, entry in sta['corners'].items():
        row = {}
        for kind in ('setup', 'hold'):
            clocks = entry[kind]
            row[kind] = min((v['slack'] for v in clocks.values()), default=None)
            row[f'{kind}_tns'] = round(sum(v['tns'] for v in clocks.values()), 3) if clocks else None
        worst[corner] = row
    def overall(kind):
        values = [w[kind] for w in worst.values() if w[kind] is not None]
        return min(values) if values else None
    return {'by_corner': worst, 'setup_ns': overall('setup'), 'hold_ns': overall('hold'),
            'min_ns': min([v for v in (overall('setup'), overall('hold')) if v is not None], default=None)}


def section(output_files, compile_log, worst_paths_text, *, measured, seconds, host):
    """The row's ``fpga`` section from one finished compile."""
    out = Path(output_files)
    fit = parse_fit_summary((out / f'{REVISION}.fit.summary').read_text(errors='replace'))
    m9k = parse_m9k((out / f'{REVISION}.fit.rpt').read_text(errors='replace'))
    if m9k:
        fit['utilization']['m9k'] = m9k
    sta = parse_sta((out / f'{REVISION}.sta.rpt').read_text(errors='replace'))
    health = parse_compile_log(compile_log)
    health.update(compile_s=round(seconds), host=host,
                  unconstrained=sta.pop('unconstrained'))
    return {'measured': measured, 'board': 'de2_115', 'device': fit['device'], 'version': fit['version'],
            'fit_status': fit['status'], 'utilization': fit['utilization'],
            'timing': dict(sta, worst=summarize(sta)),
            'worst_paths': parse_worst_paths(worst_paths_text), 'health': health}


# ---------------------------------------------------------------- measuring
def _run(argv, *, cwd, log, timeout, env=None):
    with open(log, 'a') as fh:
        fh.write(f'$ {" ".join(map(str, argv))}\n')
        fh.flush()
        return subprocess.run(argv, cwd=cwd, stdout=fh, stderr=subprocess.STDOUT, timeout=timeout,
                              env=env).returncode


def _compile(quartus_sh, project, log, env, timeout=COMPILE_TIMEOUT_S):
    """Run the full flow in its own process group; on timeout kill the whole
    group (quartus_sh's map/fit/sta children too) and return None."""
    with open(log, 'w') as fh:
        proc = subprocess.Popen([str(quartus_sh), '--flow', 'compile', REVISION], cwd=project, stdout=fh,
                                stderr=subprocess.STDOUT, env=env, start_new_session=True)
        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(proc.pid, sig)
                except ProcessLookupError:
                    break
                try:
                    proc.wait(timeout=30)
                    break
                except subprocess.TimeoutExpired:
                    continue
            return None


def host_facts():
    return {'system': platform.system(), 'machine': platform.machine(), 'cpus': os.cpu_count()}


def measure(sha, log_dir, **kwargs):
    """Fit ``sha`` in a detached worktree; return its ``fpga`` section or an ``na``
    reason, and save it as ``<log_dir>/fpga-<sha7>.json`` for ``fpga --result``."""
    result = _measure(sha, log_dir, **kwargs)
    (Path(log_dir) / f'fpga-{sha[:7]}.json').write_text(json.dumps(result, indent=1) + '\n')
    return result


def _measure(sha, log_dir, *, quartus_bin=None, dtc=None, keep=False):
    quartus_bin = Path(quartus_bin or os.environ.get('QUARTUS_BIN')
                       or shutil.which('quartus_sh') and Path(shutil.which('quartus_sh')).parent or '')
    dtc = dtc or shutil.which('dtc')
    if not (quartus_bin / 'quartus_sh').is_file():
        raise SystemExit('quartus_sh not found: set QUARTUS_BIN or put Quartus on PATH')
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    log = log_dir / f'fpga-{sha[:7]}.log'
    log.write_text('')
    common = Path(subprocess.check_output(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                                          cwd=ROOT, text=True).strip())
    tree = common.parent / 'worktrees' / f'fpga-{sha[:7]}'
    if tree.exists():
        raise SystemExit(f'{tree} already exists; remove it first')
    subprocess.run(['git', 'worktree', 'add', '--detach', str(tree), sha], cwd=ROOT, check=True,
                   capture_output=True)
    finished = False
    try:
        head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=tree, text=True).strip()
        work = tree / 'workdir' / 'fpga'
        boot, stage = work / 'boot', work / 'stage'
        build = [sys.executable, '-B', 'src/nand2linux/tools/n2l_boot_build.py', '--output', str(boot.relative_to(tree))]
        helptext = subprocess.run(build[:3] + ['--help'], cwd=tree, capture_output=True, text=True).stdout
        if dtc and '--dtc' in helptext:
            build += ['--dtc', dtc]
        if _run(build, cwd=tree, log=log, timeout=STEP_TIMEOUT_S):
            finished = True
            return {'measured': head, 'na': 'n2l_boot_build.py failed at this commit (see log)'}
        stage_cmd = [sys.executable, '-B', 'src/nand2linux/tools/n2l_quartus.py', '--stage',
                     '--boot', str(boot.relative_to(tree)), '--output', str(stage.relative_to(tree))]
        # The commit's documented DE2-115 build: before #237 --board defaulted to de10_lite.
        stage_help = subprocess.run(stage_cmd[:3] + ['--help'], cwd=tree, capture_output=True, text=True).stdout
        if '--board' in stage_help:
            stage_cmd += ['--board', 'de2_115']
        if '--quartus-root' in stage_help:
            stage_cmd += ['--quartus-root', str(quartus_bin.parent)]
        if _run(stage_cmd, cwd=tree, log=log, timeout=STEP_TIMEOUT_S):
            finished = True
            return {'measured': head, 'na': 'n2l_quartus.py --stage failed at this commit (see log)'}
        qpf = sorted(stage.rglob(f'{REVISION}.qpf'))
        if not qpf:
            finished = True
            return {'measured': head, 'na': f'no staged {REVISION}.qpf at this commit'}
        project = qpf[0].parent
        env = dict(os.environ, LC_ALL='C.UTF-8')
        compile_log = project / 'compile.log'
        start = time.monotonic()
        rc = _compile(quartus_bin / 'quartus_sh', project, compile_log, env)
        seconds = time.monotonic() - start
        text = compile_log.read_text(errors='replace')
        shutil.copy(compile_log, log_dir / f'compile-{sha[:7]}.log')
        if rc is None:
            finished = True
            return {'measured': head, 'na': f'Quartus compile exceeded {COMPILE_TIMEOUT_S} s'}
        health = parse_compile_log(text)
        if rc or not health['success']:
            finished = True
            return {'measured': head, 'na': failure_reason(text, rc), 'health': health}
        tcl = project / 'worst_paths.tcl'
        paths_out = project / 'worst_paths.jsonl'
        tcl.write_text(WORST_PATH_TCL.format(revision=REVISION, out=paths_out.name))
        if _run([str(quartus_bin / 'quartus_sta'), '-t', tcl.name], cwd=project, log=log,
                timeout=STEP_TIMEOUT_S, env=env):
            finished = True
            return {'measured': head, 'na': 'worst-path query failed (see log)'}
        result = section(project / 'output_files', text, paths_out.read_text(), measured=head,
                         seconds=seconds, host=host_facts())
        finished = True
        return result
    finally:
        # A parser or query failure keeps the fitted project for a re-parse.
        if finished and not keep:
            subprocess.run(['git', 'worktree', 'remove', '--force', str(tree)], cwd=ROOT, capture_output=True)
