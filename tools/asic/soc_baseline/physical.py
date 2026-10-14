"""Bounded, fresh-process admission for an unchanged placed SoC database.

The unchanged ideal/no-RC default and the separate propagated/placement-RC
producer share exact input admission. Neither proves CTS topology, route,
extracted closure, RTL equivalence or signoff.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

STAGE = 'placed_ideal_clocks_no_parasitics'
RC_STAGE = 'placed_propagated_clocks_placement_rc'
STAGES = (STAGE, RC_STAGE)
RC_INPUTS = {'placement_rc_python', 'placement_rc_tcl'}
RC_OUTPUTS = ('physical-common.sdc', 'physical-rc-before.tsv', 'physical-rc-after.tsv')
SCHEMA = 'n2a-soc-physical-stage/2'
ROOT = Path(__file__).resolve().parents[3]
REFERENCE = Path(__file__).with_name('reference')
INT_FACTS = ('cells', 'macros', 'standard_cells', 'placed_standard_cells',
             'fixed_macros', 'inputs', 'outputs', 'placed_signal_io',
             'odb_cap_nodes', 'odb_rsegs', 'odb_ccsegs', 'signal_wires', 'signal_special_wires',
             'sta_parasitics_annotated', 'sta_driver_pins_checked')
INPUTS = {'prepared', 'source', 'views', 'database', 'mapped_verilog', 'binding_receipt',
          'bindings', 'contract', 'tool_identity', 'openroad_launcher', 'openroad_binary',
          'yosys_launcher', 'yosys_binary', 'readback_producer',
          'reference_sdc', 'common_tcl', 'coverage_tcl', 'physical_python', 'physical_tcl', 'master_tcl',
          'std_liberty', 'macro_liberty', 'tech_lef', 'std_lef', 'macro_lef',
          'rc_view', 'extraction_view', 'reference_producer', 'physical_producer'}
OUTPUTS = ('mapped-readback.json', 'readback.log', 'readback-exit-status.txt',
           'reference-masters.txt', 'physical-masters.txt', 'reference.log', 'reference.v', 'reference.sdc', 'reference-before.sdc',
           'reference-port_roles.tcl', 'reference-exit-status.txt',
           'physical.v', 'physical-before.sdc', 'physical-facts.tsv', 'physical-exit-status.txt',
           'expanded_reference.sdc', 'port_roles.tcl', 'physical.log')


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def record(path):
    path = Path(path).resolve(strict=True)
    require(path.is_file(), f'Not a regular file: {path}')
    return {'path': str(path), 'sha256': digest(path), 'bytes': path.stat().st_size}


def checked(row):
    require(set(row) == {'path', 'sha256', 'bytes'}, 'Malformed file identity')
    require(record(row['path']) == row, f'Stale/missing physical input or output: {row["path"]}')
    return Path(row['path'])


def helpers():
    # Existing neutral helpers own source/view admission and exact pin binding.
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from tools.asic.soc_baseline import bindings, prepare
    return bindings, prepare


def view_paths(prepared):
    platform = Path(prepared['orfs']) / 'flow/platforms/ihp-sg13g2'
    sram = Path(prepared['sram'])
    macro = 'RM_IHPSG13_2P_1024x16_c2_bm_bist'
    return {'std_liberty': platform/'lib/sg13g2_stdcell_typ_1p20V_25C.lib',
            'macro_liberty': sram/'lib'/f'{macro}_typ_1p20V_25C.lib',
            'tech_lef': platform/'lef/sg13g2_tech.lef',
            'std_lef': platform/'lef/sg13g2_stdcell.lef', 'macro_lef': sram/'lef'/f'{macro}.lef',
            'rc_view': platform/'setRC.tcl', 'extraction_view': platform/'rcx_patterns.rules'}


def admit(lock):
    require(set(lock) == {'schema', 'stage', 'project', 'top', 'source_commit',
                          'prepared_admission', 'files'}, 'Unknown/missing physical lock fields')
    require(lock['schema'] == SCHEMA and lock['stage'] in STAGES, 'Unsupported physical stage/schema')
    required_inputs = INPUTS | (RC_INPUTS if lock['stage'] == RC_STAGE else set())
    extras = set(lock['files']) - required_inputs
    require(extras and required_inputs <= set(lock['files'])
            and extras == {f'baseline_evidence_{i}' for i in range(len(extras))},
            'Incomplete/unknown finite physical input set')
    for row in lock['files'].values():
        checked(row)
    bindings, prepare = helpers()
    f = lock['files']
    prepared_path = checked(f['prepared'])
    prepared = json.loads(prepared_path.read_text())
    require(prepared['project'] == lock['project'] and prepared['top'] == lock['top']
            and prepared['source_commit'] == lock['source_commit'], 'Prepared identity differs')
    admission = prepare.verify(prepared_path.parent, root=Path(prepared['root']))
    require(admission == lock['prepared_admission'], 'Independent prepared admission differs')
    for key, path in {'source': prepared_path.with_name('source.json'),
                      'views': prepared_path.with_name('views.json'),
                      'contract': prepared_path.with_name('contract.json'),
                      'reference_sdc': REFERENCE/f'{lock["project"]}.sdc',
                      'common_tcl': REFERENCE/'common.tcl',
                      'coverage_tcl': REFERENCE/'coverage.tcl',
                      'physical_python': Path(__file__),
                      'physical_tcl': Path(__file__).with_suffix('.tcl'),
                      'master_tcl': Path(__file__).with_name('physical-masters.tcl'),
                      **view_paths(prepared),
                      **({'placement_rc_python': Path(__file__).with_name('placement_rc.py'),
                          'placement_rc_tcl': Path(__file__).with_name('placement-rc.tcl')}
                         if lock['stage'] == RC_STAGE else {})}.items():
        require(f[key] == record(path), f'Wrong common producer/reference input: {key}')
    bound = json.loads(checked(f['binding_receipt']).read_text())
    require(bound['status'] == 'bound' and bound['top'] == lock['top'], 'Mapped binding identity differs')
    require(len(bound['inputs']) == 5, 'Unknown binding input set')
    for row in bound['inputs']:
        require(set(row) == {'path', 'sha256'}, 'Malformed binding input identity')
        require(digest(row['path']) == row['sha256'], f'Stale mapped binding input: {row["path"]}')
    # The existing binder CLI records this finite ordered input list. A hash
    # alone does not prove that the selected contract is the prepared profile.
    for index, key in ((1, 'mapped_verilog'), (3, 'std_liberty'), (4, 'macro_liberty')):
        row = bound['inputs'][index]
        require(Path(row['path']).resolve() == Path(f[key]['path'])
                and row['sha256'] == f[key]['sha256'], f'Binding has wrong exact input: {key}')
    contract = json.loads(checked(f['contract']).read_text())
    require(json.loads(Path(bound['inputs'][2]['path']).read_text()) == contract,
            'Binding contract differs from admitted prepared profile')
    require(checked(f['bindings']).read_text() == bindings.binding_tcl(bound), 'Exact binding Tcl differs')
    identity = json.loads(checked(f['tool_identity']).read_text())
    for key in ('openroad_launcher', 'openroad_binary', 'yosys_launcher', 'yosys_binary'):
        row = identity['components'][key]
        require(Path(row['path']).resolve() == Path(f[key]['path'])
                and row['sha256'] == f[key]['sha256'], f'Wrong producer tool identity: {key}')
    return admission


def readback_producer(lock, out):
    # Deliberately no optimization/renaming/bit normalization. Match the
    # existing mapped JSON writer exactly, including removal of src attributes.
    def word(value):
        value = str(value)
        require(re.fullmatch(r'[A-Za-z0-9_./:+-]+', value), 'Unsupported Yosys input/output token')
        return value
    f = lock['files']
    lines = [f'read_liberty -lib {word(f[key]["path"])}' for key in ('std_liberty', 'macro_liberty')]
    lines += [f'read_verilog {word(f["mapped_verilog"]["path"])}',
              f'hierarchy -check -top {word(lock["top"])}',
              'setattr -unset src', 'setattr -mod -unset src',
              f'write_json {word(out / "mapped-readback.json")}',
              f'log -stdout N2A_PHYSICAL_READBACK_COMPLETE {word(lock["project"])}']
    return '\n'.join(lines) + '\n'


def verify_binding(lock, out):
    bindings, _ = helpers()
    f = lock['files']
    script = checked(f['readback_producer'])
    require(script == out/'readback.ys' and script.read_text() == readback_producer(lock, out),
            'Readback script differs from finite admitted invocation')
    require((out/'readback-exit-status.txt').read_text() == '0\n', 'Mapped readback failed/incomplete')
    log = (out/'readback.log').read_text()
    require(log.splitlines()[-1:] == [f'N2A_PHYSICAL_READBACK_COMPLETE {lock["project"]}'],
            'Mapped readback completion absent/nonterminal')
    require(not re.search(r'\b(?:warning|warn|error|fatal)\b', log, re.I), 'Mapped readback diagnostics')
    bound = json.loads(checked(f['binding_receipt']).read_text())
    require(digest(out/'mapped-readback.json') == bound['inputs'][0]['sha256'],
            'Fresh mapped JSON differs from binding image; exact bit identity required')
    contract = json.loads(checked(f['contract']).read_text())
    for source in contract.get('sources', []):
        require(digest(source['path']) == source['sha256'], f'Contract source hash drift: {source["path"]}')
    models = {}
    for key in ('std_liberty', 'macro_liberty'):
        additions = bindings.liberty_models(checked(f[key]).read_text())
        require(not models.keys() & additions.keys(), 'Duplicate cells across Liberty views')
        models.update(additions)
    result = bindings.bind(json.loads((out/'mapped-readback.json').read_text()), contract, models)
    require({key: value for key, value in bound.items()
             if key not in ('inputs', 'netlist_pair_verification')} == result,
            'Supplied binding differs from strict recomputation on admitted mapped readback')
    require(checked(f['bindings']).read_text() == bindings.binding_tcl(result),
            'Binding Tcl differs from strict mapped recomputation')


def clean_sdc(text, top):
    lines = [line.strip() for line in text.splitlines()
             if line.strip() and not line.lstrip().startswith('#')]
    require(lines == [f'current_design {top}'], 'Retained constraints before common reference load')


def require_absent_routing_and_rc(result):
    for key in ('odb_cap_nodes', 'odb_rsegs', 'odb_ccsegs', 'signal_wires', 'signal_special_wires', 'sta_parasitics_annotated'):
        require(result[key] == 0, f'Unsupported routing/parasitic evidence: {key}')


def facts(text, *, project, top, stage=STAGE, rc_before=None, rc_after=None):
    from tools.asic.soc_baseline.evaluate import PROFILES
    rows = {}
    for line in text.splitlines():
        fields = line.split('\t')
        require(len(fields) == 2 and fields[0] not in rows, 'Missing/duplicate/malformed physical fact')
        rows[fields[0]] = fields[1]
    expected = {'top', *INT_FACTS, *('clock.' + c for c in PROFILES[project]['clocks'])}
    require(set(rows) == expected, 'Missing/unknown physical facts')
    require(rows.pop('top') == top, 'Physical database top differs')
    result = {}
    for key in INT_FACTS:
        raw = rows.pop(key)
        require(re.fullmatch(r'0|[1-9][0-9]*', raw), f'Invalid integer physical fact: {key}')
        result[key] = int(raw)
    require(result['sta_driver_pins_checked'] > 0, 'No observed parasitic driver coverage')
    require(result['cells'] > 0 and result['macros'] > 0 and result['standard_cells'] > 0,
            'Missing full-SoC cell/memory evidence')
    require(result['cells'] == result['macros'] + result['standard_cells'], 'Cell-count contradiction')
    require(result['placed_standard_cells'] == result['standard_cells'], 'Not all standard cells placed')
    require(result['fixed_macros'] == result['macros'], 'Not all macros fixed')
    ins, outs, _ = PROFILES[project]['ports']
    require((result['inputs'], result['outputs']) == (ins, outs), 'Physical signal-port inventory differs')
    require(result['placed_signal_io'] == ins + outs, 'Signal IO placement incomplete')
    require_absent_routing_and_rc(result)
    require(stage in STAGES, 'Unsupported physical facts stage')
    mode = 'ideal' if stage == STAGE else 'propagated'
    require(set(rows.values()) == {mode}, 'Missing/contradictory observed ' + mode + ' clocks')
    result['clocks'] = {key[6:]: value for key, value in rows.items()}
    result['clock_mode'] = mode
    result['rc_mode'] = 'absent' if stage == STAGE else 'placement_estimated'
    if stage == RC_STAGE:
        from tools.asic.soc_baseline import placement_rc
        require(isinstance(rc_before, str) and isinstance(rc_after, str), 'Missing native placement-RC observations')
        result['placement_rc'] = placement_rc.pair(rc_before, rc_after, result['sta_driver_pins_checked'])
    else:
        require(rc_before is None and rc_after is None, 'RC evidence cannot qualify the ideal stage')
    return result


def verify_receipt(path, *, project, stage, report, expanded_sdc):
    receipt = json.loads(Path(path).read_text())
    require(set(receipt) == {'schema', 'project', 'stage', 'top', 'lock', 'exit_status',
                             'outputs', 'observed'}, 'Unknown/missing physical receipt fields')
    require(receipt['schema'] == SCHEMA and stage == STAGE == receipt['stage'], 'Unsupported physical stage')
    require(receipt['project'] == project, 'Physical receipt project differs')
    lock_path = checked(receipt['lock'])
    lock = json.loads(lock_path.read_text())
    require(lock['project'] == project and lock['top'] == receipt['top'] and lock['stage'] == stage, 'Physical lock identity differs')
    admit(lock)
    out = Path(path).resolve().parent
    for mode in ('reference', 'physical'):
        script = checked(lock['files'][f'{mode}_producer'])
        require(script == out/f'{mode}.tcl' and script.read_text() == producer(lock, out, mode == 'physical'),
                'Producer script differs from finite admitted invocation')
    require(receipt['exit_status'] == {'readback': 0, 'reference': 0, 'physical': 0}, 'Producer failed/incomplete')
    require(set(receipt['outputs']) == set(OUTPUTS), 'Physical producer output set incomplete')
    outputs = {name: checked(row) for name, row in receipt['outputs'].items()}
    require(all(path == out/name for name, path in outputs.items()), 'Output path differs from producer invocation')
    verify_binding(lock, out)
    require(outputs['physical.log'].read_text() == report, 'Report differs from admitted physical producer')
    require(report.splitlines()[-1:] == [f'N2A_PHYSICAL_REFERENCE_STA_COMPLETE {project}'],
            'Physical producer completion is absent/nonterminal')
    require(outputs['expanded_reference.sdc'].read_text() == expanded_sdc, 'Expanded SDC differs from admitted producer')
    for name in ('reference-exit-status.txt', 'physical-exit-status.txt'):
        require(outputs[name].read_text() == '0\n', 'Nonzero/incomplete producer exit status')
    require(outputs['reference-port_roles.tcl'].read_bytes() == outputs['port_roles.tcl'].read_bytes(),
            'Actual physical port/binding coverage differs from independent reference')
    require(outputs['reference.sdc'].read_bytes() == outputs['expanded_reference.sdc'].read_bytes(),
            'Physical reference differs from independently loaded common reference')
    for name in ('reference-before.sdc', 'physical-before.sdc'):
        clean_sdc(outputs[name].read_text(), lock['top'])
    # The first producer supports only an unchanged signal graph. Exact output
    # from the same pinned writer covers all cells, state and connectivity;
    # buffering/resizing/CTS needs a separately qualified equivalence path.
    require(outputs['reference-masters.txt'].read_bytes() == outputs['physical-masters.txt'].read_bytes()
            and outputs['reference-masters.txt'].stat().st_size > 0,
            'Embedded ODB master pin/geometry differs from independently loaded pinned LEF')
    require(outputs['reference.v'].read_bytes() == outputs['physical.v'].read_bytes(),
            'Physical signal graph differs from reused mapped image')
    text = outputs['reference.log'].read_text()
    require(not re.search(r'\b(?:warning|warn|error|fatal)\b', text, re.I), 'Reference producer diagnostics')
    require(text.splitlines()[-1:] == [f'N2A_PHYSICAL_REFERENCE_COMPLETE {project}'],
            'Independent reference process incomplete')
    observed = facts(outputs['physical-facts.tsv'].read_text(), project=project, top=lock['top'])
    require(receipt['observed'] == observed, 'Receipt contradicts observed database facts')
    return {'status': 'pass', 'stage': STAGE, 'observed': observed,
            'receipt': record(path), 'prepared_admission': lock['prepared_admission'],
            'logical_qualification': 'Separate neutral baseline qualification required',
            'unrun': ['cts', 'signal_route', 'extracted_rc', 'full_power_grid_connectivity',
                      'deck_drc', 'lvs', 'ir_em', 'pad_package', 'signoff']}


def tcl_word(value):
    bindings, _ = helpers()
    return bindings.tcl_word(str(value))


def producer(lock, out, physical):
    f = lock['files']
    p = lambda key: tcl_word(f[key]['path'])
    output = lambda name: tcl_word(out / name)
    lines = ['set_thread_count 1']
    for key in ('std_liberty', 'macro_liberty'):
        lines.append(f'read_liberty {p(key)}')
    if physical:
        lines.append(f'read_db {p("database")}')
    else:
        for key in ('tech_lef', 'std_lef', 'macro_lef'):
            lines.append(f'read_lef {p(key)}')
        lines.extend([f'read_verilog {p("mapped_verilog")}', f'link_design {tcl_word(lock["top"])}'])
    prefix = 'physical' if physical else 'reference'
    lines.extend([f'set ::n2a_master_signature {output(prefix + "-masters.txt")}',
                  f'source {p("master_tcl")}',
                  f'write_sdc -no_timestamp {output(prefix + "-before.sdc")}',
                  # Export no supply ports or supply connections. Any signal
                  # change must remain visible to the exact readback comparison.
                  f'write_verilog {output(prefix + ".v")}',
                  f'source {p("bindings")}', f'source {p("reference_sdc")}',
                  f'set ::n2a_report_dir {tcl_word(out)}'])
    if physical and lock['stage'] == RC_STAGE:
        lines.extend([f'write_sdc -no_timestamp {output("physical-common.sdc")}',
                      f'set ::n2a_placement_rc_output {output("physical-rc-before.tsv")}',
                      f'source {p("placement_rc_tcl")}',
                      f'source {p("rc_view")}',
                      'set_propagated_clock [all_clocks]',
                      'estimate_parasitics -placement',
                      f'set ::n2a_placement_rc_output {output("physical-rc-after.tsv")}',
                      f'source {p("placement_rc_tcl")}'])
    if physical:
        lines.extend([f'set ::n2a_physical_facts {output("physical-facts.tsv")}',
                      f'source {p("physical_tcl")}',
                      f'puts "N2A_TIMING_SCOPE {lock["stage"]}"',
                      f'source {p("coverage_tcl")}',
                      f'puts "N2A_PHYSICAL_REFERENCE_STA_COMPLETE {lock["project"]}"'])
    else:
        lines.extend([f'write_sdc -no_timestamp {output("reference.sdc")}',
                      f'puts "N2A_PHYSICAL_REFERENCE_COMPLETE {lock["project"]}"'])
    if not physical:
        lines[-1:-1] = [f'set stream [open {output("reference-port_roles.tcl")} w]',
                        'puts $stream [list set port_roles $::n2a_ref::roles]',
                        'puts $stream [list set io_budgets $::n2a_ref::io_records]',
                        'puts $stream [list set exact_bound_pins $::n2a_ref::used_bindings]',
                        'close $stream']
    return '\n'.join([*lines, 'exit', ''])


def initialize(args):
    bindings, prepare = helpers()
    out = prepare.fresh_output(args.output, root=ROOT)
    prepared_path = args.prepared / 'prepared.json'
    prepared = json.loads(prepared_path.read_text())
    admission = prepare.verify(args.prepared, root=Path(prepared['root']))
    receipt = json.loads(args.binding_receipt.read_text())
    require(receipt['status'] == 'bound' and receipt['top'] == prepared['top'], 'Unqualified mapped binding receipt')
    for row in receipt['inputs']:
        require(digest(row['path']) == row['sha256'], f'Stale binding input: {row["path"]}')
    mapped = args.mapped_verilog.resolve(strict=True)
    require(any(Path(row['path']).resolve() == mapped and row['sha256'] == digest(mapped)
                for row in receipt['inputs']), 'Binding receipt does not admit reused mapped netlist')
    binding_path = args.binding_receipt.with_name('bindings.tcl')
    require(binding_path.read_text() == bindings.binding_tcl(receipt), 'Binding Tcl differs from exact receipt')
    identity = json.loads(args.tool_identity.read_text())
    for key in ('openroad_launcher', 'openroad_binary', 'yosys_launcher', 'yosys_binary'):
        row = identity['components'][key]
        require(digest(row['path']) == row['sha256'], f'Tool identity drift: {key}')
    require(Path(shutil.which('openroad') or '').resolve() ==
            Path(identity['components']['openroad_launcher']['path']).resolve(), 'Wrong OpenROAD launcher')
    require(Path(shutil.which('yosys') or '').resolve() ==
            Path(identity['components']['yosys_launcher']['path']).resolve(), 'Wrong Yosys launcher')
    files = {'prepared': prepared_path, 'source': args.prepared/'source.json',
             'views': args.prepared/'views.json', 'contract': args.prepared/'contract.json', 'database': args.database,
             'mapped_verilog': mapped, 'binding_receipt': args.binding_receipt,
             'bindings': binding_path, 'tool_identity': args.tool_identity,
             'openroad_launcher': Path(identity['components']['openroad_launcher']['path']),
             'openroad_binary': Path(identity['components']['openroad_binary']['path']),
             'yosys_launcher': Path(identity['components']['yosys_launcher']['path']),
             'yosys_binary': Path(identity['components']['yosys_binary']['path']),
             'reference_sdc': REFERENCE/f'{prepared["project"]}.sdc',
             'common_tcl': REFERENCE/'common.tcl', 'coverage_tcl': REFERENCE/'coverage.tcl',
             'physical_python': Path(__file__), 'physical_tcl': Path(__file__).with_suffix('.tcl'),
                      'master_tcl': Path(__file__).with_name('physical-masters.tcl'),
             **view_paths(prepared)}
    for i, path in enumerate(args.baseline_evidence):
        files[f'baseline_evidence_{i}'] = path
    require(args.baseline_evidence, 'Retain the mapped baseline qualification/composition evidence')
    stage = getattr(args, 'stage', STAGE)
    require(stage in STAGES, 'Unsupported requested physical stage')
    if stage == RC_STAGE:
        files.update(placement_rc_python=Path(__file__).with_name('placement_rc.py'),
                     placement_rc_tcl=Path(__file__).with_name('placement-rc.tcl'))
    lock = {'schema': SCHEMA, 'stage': stage, 'project': prepared['project'], 'top': prepared['top'],
            'source_commit': prepared['source_commit'], 'prepared_admission': admission,
            'files': {key: record(path) for key, path in files.items()}}
    out.mkdir(parents=True)
    for mode in ('reference', 'physical'):
        script = out/f'{mode}.tcl'
        script.write_text(producer(lock, out, mode == 'physical'))
        lock['files'][f'{mode}_producer'] = record(script)
    readback_script = out/'readback.ys'
    readback_script.write_text(readback_producer(lock, out))
    lock['files']['readback_producer'] = record(readback_script)
    lock_path = out/'input-lock.json'
    lock_path.write_text(json.dumps(lock, indent=2, sort_keys=True) + '\n')
    return out, lock, lock_path


def run(args):
    out, lock, lock_path = initialize(args)
    statuses = {}
    for mode in ('readback', 'reference', 'physical'):
        admit(lock)
        if mode == 'readback':
            command = [lock['files']['yosys_launcher']['path'], '-Q', '-T', '-s', str(out/'readback.ys')]
        else:
            command = [lock['files']['openroad_launcher']['path'], '-no_init', '-no_settings',
                       '-exit', str(out/f'{mode}.tcl')]
        with (out/f'{mode}.log').open('x') as stream:
            process = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                                     timeout=args.timeout_seconds, check=False)
        statuses[mode] = process.returncode
        (out/f'{mode}-exit-status.txt').write_text(str(process.returncode) + '\n')
        require(process.returncode == 0, f'{mode} process failed: {process.returncode}; retained {out}')
        text = (out/f'{mode}.log').read_text()
        marker = (f'N2A_PHYSICAL_READBACK_COMPLETE {lock["project"]}' if mode == 'readback' else
                  f'N2A_PHYSICAL_REFERENCE{"_STA" if mode == "physical" else ""}_COMPLETE {lock["project"]}')
        require(text.splitlines()[-1:] == [marker], f'{mode} process incomplete despite exit status zero')
        if mode == 'readback':
            verify_binding(lock, out)
        else:
            clean_sdc((out/f'{mode}-before.sdc').read_text(), lock['top'])
        admit(lock)
    result = {'schema': SCHEMA, 'stage': STAGE, 'project': lock['project'], 'top': lock['top'],
              'lock': record(lock_path), 'exit_status': statuses,
              'outputs': {name: record(out/name) for name in OUTPUTS},
              'observed': facts((out/'physical-facts.tsv').read_text(), project=lock['project'], top=lock['top'])}
    target = out/'physical-stage.json'
    target.write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    verify_receipt(target, project=lock['project'], stage=STAGE,
                   report=(out/'physical.log').read_text(),
                   expanded_sdc=(out/'expanded_reference.sdc').read_text())
    print(json.dumps({'receipt': str(target), 'stage': STAGE,
                      'status': 'producer admitted; timing still requires evaluate.py'}))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepared', required=True, type=Path)
    parser.add_argument('--database', required=True, type=Path)
    parser.add_argument('--mapped-verilog', required=True, type=Path)
    parser.add_argument('--binding-receipt', required=True, type=Path)
    parser.add_argument('--tool-identity', required=True, type=Path)
    parser.add_argument('--baseline-evidence', required=True, type=Path, action='append')
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--timeout-seconds', type=int, default=1800)
    args = parser.parse_args(argv)
    try:
        require(args.timeout_seconds > 0, 'Timeout must be positive')
        run(args)
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f'physical: blocked: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
