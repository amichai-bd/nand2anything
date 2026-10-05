"""Explicit preview/start report-only extraction into an isolated staged copy."""
import fcntl
import glob
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import threading
import sys
import hashlib
import time
import uuid
from hw_data import RECIPE, atomic_json, digest, parse_reports, report_files, report_identity, compiled_inputs, staged_root

NATIVE_TOOL = str(Path.home() / 'intelFPGA_lite/25.1/quartus/bin/quartus_sta')   # canonical native install
WINDOWS_TOOL = '/mnt/c/altera_lite/25.1std/quartus/bin64/quartus_sta.exe'          # WSL2 fallback


def default_tool(env=None):
    """quartus_sta to use when HW_QUARTUS_STA is unset: QUARTUS_BIN, PATH, the canonical
    native install, then the Windows install seen from WSL2 (host setup BKM order)."""
    env = os.environ if env is None else env
    candidates = []
    if env.get('QUARTUS_BIN'):
        candidates.append(str(Path(env['QUARTUS_BIN']) / 'quartus_sta'))
    candidates += [shutil.which('quartus_sta', path=env.get('PATH')) or '', NATIVE_TOOL, WINDOWS_TOOL]
    return next((c for c in candidates if c and Path(c).is_file()), NATIVE_TOOL)


def winpath(path):
    return subprocess.run(['wslpath', '-w', str(Path(path).resolve())], capture_output=True,
                          text=True, check=True, timeout=5).stdout.strip()


def native_python():
    if os.environ.get('HW_NATIVE_PYTHON'):
        return os.environ['HW_NATIVE_PYTHON']
    choices = glob.glob('/mnt/c/Users/*/AppData/Local/Programs/Python/Python*/python.exe')
    if not choices:
        raise ValueError('Windows Python unavailable; configure HW_NATIVE_PYTHON')
    return os.environ.get('HW_NATIVE_PYTHON', sorted(choices)[-1])


def tcl(project):
    if not re.fullmatch(r'[\w.-]+', project):
        raise ValueError('unsupported Quartus project name')
    return r'''load_package report
project_open PROJECT
set dest [file join [pwd] hw_reports]
file mkdir $dest
set failures [open [file join $dest unsupported.txt] w]
proc attempt {command} {
    global failures
    if {[catch {uplevel 1 $command} reason]} { puts $failures "$command: $reason"; flush $failures }
}
attempt {load_report}
set index 0
foreach panel [get_report_panel_names] {
    set id [get_report_panel_id $panel]
    set f [open [file join $dest panel_${index}.rpt] w]
    puts $f "; $panel ;"
    for {set r 0} {$r < [get_number_of_rows -id $id]} {incr r} {
        puts $f "; [join [get_report_panel_row -id $id -row $r] { ; }] ;"
    }
    close $f
    incr index
}
create_timing_netlist
read_sdc
update_timing_netlist
foreach_in_collection corner [get_available_operating_conditions] {
    set_operating_conditions $corner
    update_timing_netlist
    set label "[get_operating_conditions_info -model $corner]_[get_operating_conditions_info -temperature $corner]"
    foreach cmd {report_clocks report_clock_transfers report_sdc report_ucp check_timing} {
        attempt {$cmd -file [file join $dest ${cmd}_${label}.rpt]}
    }
    attempt {report_sdc -ignored -file [file join $dest ignored_${label}.rpt]}
    foreach check {setup hold recovery removal} {
        set f [open [file join $dest domains_${label}_${check}.rpt] w]
        puts $f "; Clock summary $label $check ;"
        puts $f "; Clock ; Slack ; Endpoint TNS ; Edge TNS ;"
        foreach domain [get_clock_domain_info -$check] { puts $f "; [join $domain { ; }] ;" }
        close $f
        attempt {report_timing -$check -npaths 20 -detail full_path -file [file join $dest paths_${label}_${check}.rpt]}
    }
}
close $failures
set f [open [file join $dest complete.txt] w]
puts $f "Report collection complete; not hardware acceptance"
close $f
project_close
'''.replace('PROJECT', project)


def input_manifest(folder):
    """Complete compiled input membership and content, relative to its stage."""
    root = staged_root(folder)
    return {path.relative_to(root).as_posix(): digest(path) for path in compiled_inputs(folder)}


def validate_inputs(plan, *, copy_folder=None):
    """Re-enumerate, rather than rehashing only the preview's old file list."""
    folder = Path(copy_folder or plan['run']['folder'])
    try:
        manifest = input_manifest(folder)
        if manifest != plan['input_manifest']:
            raise ValueError('Compiled input set/content changed since preview; preview again')
        if copy_folder is None:
            if (str(staged_root(folder)) != plan['stage']
                    or report_identity(compiled_inputs(folder)) != plan['identity']
                    or digest(plan['tool']) != plan['tool_hash']):
                raise ValueError('Inputs/tool changed since preview; preview again')
    except (OSError, KeyError) as exc:
        raise ValueError('Preview inputs unavailable or incomplete; preview again') from exc


def preview(run, store, scratch, tool=None):
    folder = Path(run['folder'])
    projects = list(folder.glob('*.qpf'))
    if len(projects) != 1 or not (folder / 'db').is_dir():
        raise ValueError('Extraction unavailable: requires one recorded .qpf and compiled db in run folder')
    # Full staged repository preserves relative SDC/RTL/ROM paths.
    stage = staged_root(folder)
    if stage == folder and re.search(r'(?:\.\./)', projects[0].with_suffix('.qsf').read_text()):
        raise ValueError('Cannot isolate relative inputs: add a complete staged project with inputs.json and src/')
    tool = str(Path(tool or os.environ.get('HW_QUARTUS_STA') or default_tool()).resolve())
    if not Path(tool).is_file():
        raise ValueError('quartus_sta unavailable; set HW_QUARTUS_STA')
    windows = tool.lower().endswith('.exe') and os.name != 'nt'
    # Version probe occurs only in explicit Extract Reports preview.
    version = subprocess.run([tool, '--version'], capture_output=True, text=True, timeout=15, check=True).stdout.strip()
    inputs = compiled_inputs(folder)
    identity = report_identity(inputs)
    output = Path(scratch).resolve() / ('extract-' + uuid.uuid4().hex)
    return dict(run=run, stage=str(stage), relative=str(folder.relative_to(stage)), project=projects[0].stem,
                tool=tool, tool_hash=digest(tool), version=version, windows=windows,
                native_python=native_python() if windows else None, identity=identity,
                inputs=[str(p) for p in inputs], input_manifest=input_manifest(folder), output=str(output),
                persistent=str(store.path), timeout=600, recipe=RECIPE,
                command=[tool, '-t', 'hw_extract.tcl'],
                scope='Recorded resource panels, clocks, applied/ignored constraints, diagnostics, per-clock summaries; 20 worst paths per setup/hold/recovery/removal per available corner. Existing database only.')


class Extraction:
    def __init__(self, plan, store):
        self.plan, self.store = plan, store
        self.cancelled = threading.Event()
        self.state, self.message = 'ready', ''
        self.process = None

    def cancel(self):
        self.cancelled.set()
        output = Path(self.plan['output'])
        if output.exists():
            (output / 'cancel').touch()

    def run(self):
        try:
            return self._run()
        except BaseException as exc:
            self.state = 'cancelled' if isinstance(exc, InterruptedError) or self.cancelled.is_set() else 'failed'
            self.message = str(exc)
            raise

    def _run(self):
        p = self.plan
        self.store.path.mkdir(parents=True, exist_ok=True)
        with (self.store.path / 'extraction.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError('Another HW extraction is active')
            guard = self.store.path / 'extraction-owner.json'
            if guard.exists():
                raise ValueError('Unresolved extraction ownership; inspect extraction-owner.json and verify native process cleanup before removing it')
            # Validate even when a previous completed extraction might be reused.
            validate_inputs(p)
            if self.cancelled.is_set():
                raise InterruptedError('cancelled before reuse or copy')
            for snapshot in self.store.snapshots():
                extraction = snapshot['data'].get('extraction',{})
                if snapshot['run']['id'] == p['run']['id'] and extraction.get('identity') == p['identity'] and extraction.get('version') == p['version'] and extraction.get('recipe') == RECIPE:
                    self.state, self.message = 'complete', 'Existing completed extraction reused; no duplicate invocation'
                    return snapshot['data']
            self.state = 'running'
            output = Path(p['output'])
            output.mkdir(parents=True, exist_ok=False)
            validate_inputs(p)
            if self.cancelled.is_set():
                raise InterruptedError('cancelled before copy')
            self.message = 'Copying full staged project'
            copy_start = time.monotonic()
            def copy_file(source, target):
                if self.cancelled.is_set() or time.monotonic() - copy_start > p['timeout']:
                    raise InterruptedError('copy cancelled or timed out; tool not launched')
                return shutil.copy2(source,target)
            shutil.copytree(p['stage'], output / 'stage', symlinks=False, copy_function=copy_file)
            if self.cancelled.is_set():
                raise InterruptedError('cancelled during copy; tool not launched')
            cwd = output / 'stage' / p['relative']
            # Copying can race source writes. Check the complete copied set
            # using relative paths before adding our generated report script.
            validate_inputs(p, copy_folder=cwd)
            validate_inputs(p)
            (cwd / 'hw_extract.tcl').write_text(tcl(p['project']))
            self.message = 'Extracting reports (no synthesis or fitting)'
            started = time.monotonic()
            if p['windows']:
                request = dict(argv=[winpath(p['tool']), '-t', 'hw_extract.tcl'], cwd=winpath(cwd),
                               cancel=winpath(output / 'cancel'), owner=winpath(output / 'owner.json'),
                               result=winpath(output / 'native-result.json'), log=winpath(output / 'tool.log'), timeout=p['timeout'])
                atomic_json(output / 'request.json', request)
                argv = [p['native_python'], winpath(Path(__file__).with_name('hw_native.py')), winpath(output / 'request.json')]
            else:
                atomic_json(output / 'request.json',dict(argv=[p['tool'],'-t','hw_extract.tcl'],cwd=str(cwd),log=str(output/'tool.log'),result=str(output/'posix-result.json'),timeout=p['timeout']))
                argv = [sys.executable, str(Path(__file__).with_name('hw_posix.py')), str(output/'request.json')]
            atomic_json(guard, dict(output=str(output), plan=p, state='starting'))
            with (output / 'extract.log').open('wb') as log:
                self.process = subprocess.Popen(argv, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                                stdin=subprocess.DEVNULL, start_new_session=True)
                while self.process.poll() is None:
                    if self.cancelled.is_set() or time.monotonic() - started > p['timeout']:
                        self.cancel()
                        if not p['windows']:
                            if (output / 'ownership.json').exists():
                                self.process.send_signal(signal.SIGTERM)
                        elif time.monotonic() - started > p['timeout'] + 30:
                            raise RuntimeError('Native guardian did not confirm cleanup; retained extraction lock required')
                    time.sleep(.1)
                code = self.process.wait()
            if p['windows']:
                result = json.loads((output / 'native-result.json').read_text())
                if result['active_processes'] != 0:
                    raise RuntimeError('Native descendants not terminal')
            else:
                result = json.loads((output/'posix-result.json').read_text())
                if result['leftover_owned']:
                    raise RuntimeError('Linux descendants not terminal; ownership retained')
            guard.unlink()
            if self.cancelled.is_set():
                raise InterruptedError('cancelled; previous completed snapshot retained')
            reports = cwd / 'hw_reports'
            if code or not (reports / 'complete.txt').exists():
                raise RuntimeError(f'Report extraction failed (exit {code}); see {output}')
            # Includes newly added/deleted files, not only original members.
            validate_inputs(p)
            key = hashlib.sha256(f"{p['run']['id']}:{p['identity']}:{RECIPE}:{p['version']}".encode()).hexdigest()
            saved = self.store.path / 'reports' / key
            saved.parent.mkdir(parents=True, exist_ok=True)
            if not saved.exists():
                pending = saved.with_name('.pending-' + uuid.uuid4().hex)
                shutil.copytree(reports, pending)
                os.replace(pending, saved)
            data = parse_reports(list(saved.glob('*.rpt')), 'sta')
            data['extraction'] = {k: p[k] for k in ('identity', 'version', 'command', 'scope', 'recipe', 'input_manifest')}
            data['extraction']['reports'] = str(saved)
            unsupported = (saved / 'unsupported.txt').read_text()
            if unsupported.strip():
                data['Diagnostics'].append(dict(severity='unsupported', message=unsupported))
            saved_run = dict(p['run'], stages=[s for s in ('map','fit','sta') if s in p['run']['stages'] or s == 'sta'])
            self.store.save(saved_run, data, p['version'] + ':' + p['identity'])
            self.state, self.message = 'complete', str(saved)
            return data
