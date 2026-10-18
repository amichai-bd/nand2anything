"""Checkout-local DE2-115 full compile and fail-closed evidence gates.

The bench owns publication. This module never programs or imports an image.
"""
import json
from datetime import datetime, timezone
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import n2l_quartus as stage

ROOT = stage.ROOT
sys.path.insert(0, str(ROOT / 'tools/host'))
PROJECT = 'n2l_de2_115'
CONFIG = ROOT / 'src/nand2linux/cfg/de2_115_build.json'


def sha(path):
    return stage.digest(Path(path).read_bytes())


def regular(path):
    if any(node.is_symlink() for node in (path, *path.parents)) or not path.is_file() or not path.stat().st_size:
        raise ValueError(f'missing, empty or symlinked artifact: {path}')
    return path.read_text(encoding='latin-1')


def diagnostics(text, prefix):
    warnings = []
    for raw in text.splitlines():
        line = raw.strip()
        if re.match(r'%?(?:(?:Fatal|Internal|Critical) )?(?:Error|Warning)(?:\s|:|\()', line, re.I):
            if not re.fullmatch(r'Warning \(\d+\): .+', line):
                raise ValueError(f'error/critical/unknown diagnostic: {line}')
            warnings.append(line.replace(prefix, ''))
    return warnings


def timing(summary, config):
    entries = re.findall(r"^Type\s*:\s*(.+?) Model (.+?) '([^']+)'\s*"
                         r"Slack\s*:\s*(-?\d+(?:\.\d+)?)\s*"
                         r"TNS\s*:\s*(-?\d+(?:\.\d+)?)", summary, re.M)
    if not entries or len(entries) != len(re.findall(r'^Type\s*:', summary, re.M)):
        raise ValueError('missing or malformed timing summary')
    keys = {(corner, kind, clock) for corner, kind, clock, _, _ in entries}
    if len(keys) != len(entries):
        raise ValueError('duplicate timing summary')
    required = {(corner, kind, clock) for corner in config['corners']
                for clock, kinds in config['timing_checks'].items() for kind in kinds}
    if not required <= keys or {r[0] for r in entries} != set(config['corners']):
        raise ValueError('incomplete or unexpected timing corners/checks')
    if any(float(slack) < 0 or float(tns) != 0 for _, _, _, slack, tns in entries):
        raise ValueError('negative timing slack or nonzero TNS')
    return dict(worst_slack_ns=min(float(r[3]) for r in entries),
                rows=[dict(corner=c, check=k, clock=n, slack_ns=float(s), tns_ns=float(t))
                      for c, k, n, s, t in entries])


def audit_tcl(config):
    # Native report collection only: no constraint changes or timing exceptions.
    return '''load_package sta
project_open n2l_de2_115
create_timing_netlist
read_sdc
update_timing_netlist
set f [open clocks.tsv w]
foreach_in_collection c [get_clocks *] {
    puts $f "[get_clock_info -name $c]\\t[get_clock_info -period $c]"
}
close $f
set f [open corners.tsv w]
set i 0
foreach_in_collection corner [get_available_operating_conditions -all] {
    set_operating_conditions $corner
    update_timing_netlist
    puts $f "$i\\t[get_operating_conditions_info -model $corner]\\t[get_operating_conditions_info -temperature $corner]"
    report_ucp -file ucp-$i.rpt
    check_timing -file check-$i.rpt
    report_sdc -ignored -file ignored-$i.rpt
    foreach kind {setup hold recovery removal} {
        report_timing -$kind -npaths 20 -detail full_path -file paths-$i-$kind.rpt
    }
    report_min_pulse_width -nworst 20 -file pulse-$i.rpt
    incr i
}
close $f
if {$i == 0} { error {no operating conditions} }
delete_timing_netlist
project_close
'''


def evaluate(output, config, acceptance, record):
    project = output / 'stage/src/nand2linux/fpga'
    reports = project / 'output_files'
    failures = record['failures']
    def gate(name, function):
        try:
            record[name] = function()
            record[name + '_passed'] = True
        except (OSError, ValueError, KeyError, TypeError) as exc:
            record[name + '_passed'] = False
            failures.append(f'{name}: {exc}')
    def fit_gate():
        for suffix in ('map.rpt', 'fit.rpt', 'sta.rpt', 'sta.summary', 'asm.rpt', 'sof'):
            regular(reports / f'{PROJECT}.{suffix}')
        fit = regular(reports / f'{PROJECT}.fit.summary')
        if len(re.findall(r'^Fitter Status\s*:\s*Successful(?: - .+)?$', fit, re.M)) != 1:
            raise ValueError('fit did not complete successfully')
        for key, value in config['fit_summary'].items():
            found = re.findall(r'^' + re.escape(key) + r'\s*:\s*(.+)$', fit, re.M)
            if found != [value]:
                raise ValueError(f'fit summary {key}: {found!r}')
        mapped = regular(reports / f'{PROJECT}.map.rpt')
        if not re.search(r';\s*BOOT_DMA_ENABLE\s*;\s*1\s*;', mapped):
            raise ValueError('missing fitted BOOT_DMA_ENABLE=1')
        return dict(device=config['fit_summary']['Device'])
    def timing_gate():
        result = timing(regular(reports / f'{PROJECT}.sta.summary'), config)
        clocks = [line.split('\t') for line in regular(project / 'clocks.tsv').splitlines()]
        if len(clocks) != len(config['clocks']) or any(len(row) != 2 for row in clocks):
            raise ValueError('incomplete or duplicate fitted clocks')
        actual = dict(clocks)
        if set(actual) != set(config['clocks']) or any(
                not math.isfinite(float(actual[k])) or abs(float(actual[k])-v) > .001
                for k, v in config['clocks'].items()):
            raise ValueError('wrong fitted clock periods')
        corners = [line.split('\t') for line in regular(project / 'corners.tsv').splitlines()]
        expected = config['audit_corners']
        if len(corners) != len(expected) or {tuple(row[1:]) for row in corners} != {tuple(r) for r in expected}:
            raise ValueError('incomplete native audit corners')
        if [row[0] for row in corners] != list(map(str, range(len(expected)))):
            raise ValueError('duplicate/malformed audit corner indices')
        for index in range(len(corners)):
            ignored = regular(project / f'ignored-{index}.rpt')
            if not re.fullmatch(r'\s*-+\s*;\s*SDC Assignments\s*;\s*-+\s*No constraints were ignored\.\s*', ignored):
                raise ValueError(f'ignored constraints at corner {index}')
            ucp = regular(project / f'ucp-{index}.rpt')
            for category in ('Illegal Clocks', 'Unconstrained Clocks', 'Unconstrained Input Ports',
                             'Unconstrained Input Port Paths', 'Unconstrained Output Ports', 'Unconstrained Output Port Paths'):
                rows = re.findall(r';\s*' + category + r'\s*;\s*(\d+)\s*;\s*(\d+)\s*;', ucp)
                if rows != [('0', '0')]:
                    raise ValueError(f'unconstrained {category} at corner {index}')
            for kind in ('setup', 'hold', 'recovery', 'removal'):
                regular(project / f'paths-{index}-{kind}.rpt')
            regular(project / f'pulse-{index}.rpt')
            regular(project / f'check-{index}.rpt')
        return result
    def warnings_gate():
        if len(re.findall(r'^Info \(293000\): Quartus Prime Full Compilation was successful\. 0 errors, \d+ warnings$', regular(output / 'compile.log'), re.M)) != 1:
            raise ValueError('missing full compilation success summary')
        inventories = {name: diagnostics(regular(output / f'{name}.log'), str(project) + '/')
                       for name in ('compile', 'audit')}
        record['warning_inventory'] = inventories
        if acceptance is None:
            raise ValueError('no reviewed source-bound acceptance contract')
        if acceptance.get('schema') != 'n2l.de2-115-acceptance.v1' or not acceptance.get('review'):
            raise ValueError('unreviewed acceptance contract')
        if (acceptance.get('source_commit') != record.get('source_commit') or acceptance['input_sha256'] != record['input_sha256'] or acceptance['tools'] != record['tools']
                or acceptance['config_sha256'] != record['config_sha256']
                or acceptance['audit_sha256'] != record['audit_sha256']):
            raise ValueError('acceptance input/tool identity differs')
        if acceptance['warnings'] != inventories:
            raise ValueError('new/missing/changed/reordered warning')
        # Exact reviewed diagnostics, not broad count or code exemptions.
        checks = {f'check-{i}.rpt': sha(project / f'check-{i}.rpt') for i in range(len(config['corners']))}
        if acceptance['check_timing_sha256'] != checks:
            raise ValueError('changed check_timing diagnostics')
        return dict(review=acceptance['review'], counts={k: len(v) for k, v in inventories.items()})
    def inputs_gate():
        manifest = json.loads(regular(output / 'stage' / stage.MANIFEST))
        if sha(output / 'stage' / stage.MANIFEST) != record['stage_manifest_sha256']:
            raise ValueError('stage manifest changed during native execution')
        for name, expected in manifest['files'].items():
            path = output / 'stage' / name
            regular(path)
            actual = sha(path)
            if actual != expected:
                if name == manifest['qsf'] and acceptance and acceptance.get('post_qsf_sha256') == actual:
                    continue  # Exact reviewed native rewrite, never an arbitrary QSF exemption.
                raise ValueError(f'staged input changed during compile: {name}')
        return dict(manifest_sha256=record['stage_manifest_sha256'])
    gate('inputs', inputs_gate)
    gate('fit', fit_gate)
    gate('timing', timing_gate)
    gate('warnings', warnings_gate)
    record['worst_slack_ns'] = record.get('timing', {}).get('worst_slack_ns')
    sof = reports / f'{PROJECT}.sof'
    if sof.is_file() and not sof.is_symlink():
        record.update(sof=str(sof.relative_to(Path(record.get('source_checkout', str(ROOT))))), sof_sha256=sha(sof), sof_bytes=sof.stat().st_size)
    record['report_sha256'] = {str(p.relative_to(output)): sha(p) for p in output.rglob('*')
                               if p.is_file() and not p.is_symlink() and p.suffix in ('.rpt', '.summary', '.tsv', '.log')}
    record['passed'] = not failures and all(record.get(k + '_passed') for k in ('inputs', 'fit', 'timing', 'warnings'))
    return record


def run_step(name, argv, cwd, output, timeout, record):
    # Each invocation has a separate ownership receipt; no shell or detached tool.
    from process_worker import run_owned
    directory = output / 'steps' / name
    directory.mkdir(parents=True)
    receipt = run_owned(argv, cwd, timeout, directory / 'tool.log')
    (directory / 'result.json').write_text(json.dumps(receipt, indent=2) + '\n')
    shutil.copyfile(directory / 'tool.log', output / f'{name}.log')
    record['commands'].append(dict(name=name, argv=argv, cwd=str(cwd), **receipt))
    print((output / f'{name}.log').read_text(errors='replace'), flush=True)
    if receipt['result'] != 'PASS':
        detail = '; timeout is a scheduling bound; increase --timeout-seconds for a rescheduled fresh run' if receipt['result'] == 'TIMEOUT' else ''
        raise ValueError(f'{name}: {receipt["result"]}{detail}')


def source_identity(root, expected=None):
    commit = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root, check=True,
                            capture_output=True, text=True, timeout=10).stdout.strip()
    dirty = subprocess.run(['git', 'status', '--porcelain'], cwd=root, check=True,
                           capture_output=True, text=True, timeout=10).stdout
    if dirty or not re.fullmatch(r'[0-9a-f]{40}', commit) or expected and commit != expected:
        raise ValueError('source checkout is dirty or differs from the exact expected commit')
    return commit


def artifact_hashes(output):
    # Inputs/reports/logs/ownership receipts only; vendor databases remain local.
    paths = set()
    for p in output.rglob('*'):
        if p.is_file() and (p.suffix in ('.rpt', '.summary', '.tsv', '.log', '.sof')
                           or p.name in ('inputs.json', 'original.qsf', 'audit.tcl', 'tools.json')
                           or 'steps' in p.relative_to(output).parts and p.suffix == '.json'):
            paths.add(p)
    manifest_path = output / 'stage' / stage.MANIFEST
    if manifest_path.is_file():
        manifest = json.loads(regular(manifest_path))
        for name in manifest['files']:
            if Path(name).is_absolute() or '..' in Path(name).parts:
                raise ValueError('unsafe staged input path')
            paths.add(output / 'stage' / name)
    hashes = {}
    for p in sorted(paths):
        if any(node.is_symlink() for node in (p, *p.parents)) or not p.is_file():
            raise ValueError(f'missing/symlinked evidence: {p}')
        hashes[str(p.relative_to(output))] = sha(p)
    return hashes


def check_build(args):
    output = args.check_build.absolute()
    original_path = output / 'compile.json'
    original_hash = sha(original_path)
    if original_hash != args.expected_build_sha256:
        raise ValueError('original build hash differs from required caller pin')
    if not args.acceptance:
        raise ValueError('--check-build requires --acceptance')
    original = json.loads(regular(original_path))
    if not output.is_relative_to(Path(original['source_checkout']) / 'workdir'):
        raise ValueError('preserved build must remain below its source checkout workdir/')
    qualification = dict(schema='n2l.de2-115-qualification.v1', build_sha256=original_hash,
                         acceptance_sha256=sha(args.acceptance), passed=False, failures=[])
    destination = output / 'qualification.json'
    # Exclusive creation: never overwrite an earlier qualification or original fit.
    with destination.open('x') as stream:
        try:
            acceptance = json.loads(regular(args.acceptance))
            if acceptance.get('build_sha256') != original_hash:
                raise ValueError('acceptance is not bound to this original build')
            if original['schema'] != 'n2l.de2-115-build.v1' or original['source_dirty'] is not False:
                raise ValueError('invalid original build identity')
            source_identity(Path(original['source_checkout']), original['source_commit'])
            if original.get('source_post_commit') != original['source_commit']:
                raise ValueError('source changed or post-build identity unavailable')
            if (sha(output / 'stage/src/nand2linux/fpga/output_files/n2l_de2_115.sof') != original['sof_sha256']
                    or (output / 'stage/src/nand2linux/fpga/output_files/n2l_de2_115.sof').stat().st_size != original['sof_bytes']):
                raise ValueError('preserved SOF identity differs')
            if original['evidence_sha256'] != artifact_hashes(output):
                raise ValueError('missing, added or mutated preserved evidence')
            if original['config_sha256'] != sha(CONFIG):
                raise ValueError('gate configuration changed')
            for name, expected in original['launcher_sha256'].items():
                if Path(name).is_absolute() or '..' in Path(name).parts or sha(ROOT / name) != expected:
                    raise ValueError('launcher changed; use exact recorded launcher')
            for name, path in original['tool_paths'].items():
                if sha(Path(path)) != original['tools'][name]['sha256']:
                    raise ValueError('native executable changed')
            for tool in original['boot_tools'].values():
                if sha(Path(tool['path'])) != tool['sha256']:
                    raise ValueError('boot producer executable changed')
            required = ['quartus_sh-version', 'quartus_sta-version', 'boot', 'stage', 'verify', 'compile', 'audit']
            if [c['name'] for c in original['commands']] != required or any(
                    c['result'] != 'PASS' or c['returncode'] != 0 or c['leftover_owned']
                    or c['unexpected_descendants'] or c['monitor_error'] or c['cancelled']
                    for c in original['commands']):
                raise ValueError('native command/cleanup did not pass')
            record = dict(original, failures=[])
            evaluate(output, json.loads(CONFIG.read_text()), acceptance, record)
            qualification.update({k: record[k] for k in ('passed', 'inputs_passed', 'fit_passed',
                'timing_passed', 'warnings_passed', 'failures', 'worst_slack_ns', 'sof_sha256')})
            qualification['source_commit'] = original['source_commit']
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            qualification['failures'].append(str(exc))
        qualification['qualified_utc'] = datetime.now(timezone.utc).isoformat()
        stream.write(json.dumps(qualification, indent=2, allow_nan=False) + '\n')
    print(json.dumps(qualification, indent=2))
    return 0 if qualification['passed'] else 1


def lock_paths():
    import host_check
    return ([] if host_check.is_wsl(host_check.Host()) else ['/tmp/n2l-heavy.lock']) + ['/tmp/n2l-quartus.lock']


def build(args):
    import fcntl
    config = json.loads(CONFIG.read_text())
    source_root = (args.source_checkout or ROOT).absolute()
    if source_root.is_symlink() or not (source_root / '.git').exists():
        raise ValueError('source checkout must be a real git checkout')
    output = Path(os.path.abspath(args.output))
    if not output.is_relative_to(source_root / 'workdir'):
        raise ValueError('build output must be below the source checkout workdir/')
    for node in (output, *output.parents):
        if node.is_symlink():
            raise ValueError(f'symlink in output path: {node}')
    if output.exists():
        raise ValueError('build output must be a fresh directory')
    if args.boot:
        raise ValueError('--build creates its own fresh boot; --boot is for plan/stage')
    if not math.isfinite(args.timeout_seconds) or args.timeout_seconds <= 0:
        raise ValueError('timeout must be finite and positive')
    root = args.quartus_root or Path(os.environ.get('QUARTUS_ROOTDIR') or
                                    str(Path(os.environ.get('QUARTUS_BIN', str(Path.home() / 'intelFPGA_lite/25.1/quartus/bin'))).parent))
    tools = {name: root / 'bin' / name for name in ('quartus_sh', 'quartus_sta', 'quartus_map', 'quartus_fit', 'quartus_asm', 'quartus_cdb')}
    for path in tools.values():
        if not path.is_file():
            raise ValueError(f'Quartus tool missing: {path}')
    acceptance_path = args.acceptance or ROOT / config['acceptance']
    acceptance = json.loads(acceptance_path.read_text()) if acceptance_path.is_file() else None
    source = source_identity(source_root, args.expected_source_commit)
    output.mkdir(parents=True)
    record = dict(schema='n2l.de2-115-build.v1', project='n2l', board='de2-115', device='EP4CE115F29C7',
                  source_commit=source, source_checkout=str(source_root), source_dirty=False, passed=False, fit_passed=False,
                  timing_passed=False, warnings_passed=False, inputs_passed=False, commands=[], failures=[],
                  launcher_sha256={str(p.relative_to(ROOT)): sha(p) for p in (Path(__file__), ROOT / 'src/nand2linux/tools/n2l_quartus.py', ROOT / 'tools/build/process_worker.py', ROOT / 'tools/host/host_check.py')},
                  config_sha256=sha(CONFIG), acceptance_sha256=sha(acceptance_path) if acceptance else None)
    locks = []
    try:
        # Registry declares quartus_lock=flow. The bench must not acquire this
        # same lock around us. WSL never takes the board-host heavy lock.
        for name in lock_paths():
            fd = os.open(name, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            locks.append(fd)
            fcntl.flock(fd, fcntl.LOCK_EX)
        record['tool_paths'] = {name: str(path.resolve()) for name, path in tools.items()}
        record['tools'] = {}
        for name, tool in tools.items():
            if name not in ('quartus_sh', 'quartus_sta'):
                record['tools'][name] = dict(sha256=sha(tool))
                continue
            run_step(name + '-version', [str(tool), '--version'], source_root, output, 30, record)
            version = regular(output / f'{name}-version.log').strip()
            if config['tool_version'] not in version:
                raise ValueError(f'unsupported {name} version')
            record['tools'][name] = dict(sha256=sha(tool), version=version)
        argv = [sys.executable, '-B', str(source_root / 'src/nand2linux/tools/n2l_boot_build.py'), '--output', str(output / 'boot')]
        for name in ('gcc', 'objcopy', 'dtc'):
            value = getattr(args, name)
            if value:
                argv += ['--' + name, str(value)]
        run_step('boot', argv, source_root, output, 120, record)
        record['boot_tools'] = json.loads(regular(output / 'boot/tools.json'))
        stager = str(source_root / 'src/nand2linux/tools/n2l_quartus.py')
        run_step('stage', [sys.executable, '-B', stager, '--stage', '--board', 'de2_115',
                          '--boot', str(output / 'boot'), '--quartus-root', str(root),
                          '--output', str(output / 'stage')], source_root, output, 120, record)
        staged = json.loads(regular(output / 'stage.log'))
        owner = json.loads(regular(output / 'stage' / stage.MANIFEST))
        record['input_sha256'] = staged['input_sha256']
        record['stage_manifest_sha256'] = staged['staged']['manifest_sha256']
        record['input_sha256'].update({name: value for name, value in owner['files'].items() if '/vendor/' in name})
        run_step('verify', [sys.executable, '-B', stager, '--verify', str(output / 'stage'),
                           '--expected-manifest-sha256', record['stage_manifest_sha256']], source_root, output, 120, record)
        # Preserve the exact pre-native QSF, which Quartus may rewrite.
        project = output / 'stage' / Path(owner['qsf']).parent
        shutil.copyfile(project / f'{PROJECT}.qsf', output / 'original.qsf')
        script = project / 'audit.tcl'
        script.write_text(audit_tcl(config))
        record['audit_sha256'] = sha(script)
        run_step('compile', [str(tools['quartus_sh']), '--flow', 'compile', PROJECT], project, output, args.timeout_seconds, record)
        run_step('audit', [str(tools['quartus_sta']), '-t', 'audit.tcl'], project, output, 600, record)
        record['source_post_commit'] = source_identity(source_root, source)
        if any(sha(tool) != record['tools'][name]['sha256'] for name, tool in tools.items()):
            raise ValueError('native executable changed during build')
        if any(sha(Path(tool['path'])) != tool['sha256'] for tool in record['boot_tools'].values()):
            raise ValueError('boot executable changed during build')
        evaluate(output, config, acceptance, record)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        record['failures'].append(str(exc))
        record['passed'] = False
    finally:
        try:
            record['evidence_sha256'] = artifact_hashes(output)
        except (OSError, ValueError, KeyError) as exc:
            record['passed'] = False
            record['failures'].append(str(exc))
        record['completed_utc'] = datetime.now(timezone.utc).isoformat()
        (output / 'compile.json').write_text(json.dumps(record, indent=2, allow_nan=False) + '\n')
        for fd in reversed(locks):
            os.close(fd)
    print(json.dumps(record, indent=2, allow_nan=False))
    return 0 if record['passed'] else 1
