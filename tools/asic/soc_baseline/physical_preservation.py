"""Finite bounded graph preservation for the explicit ideal and placement-RC stages.

Schema2 retains its exact-graph gate; schema3 retains its ideal-only stage. Schema4 adds
propagated clocks and native placement PI observations. All bounded paths
recompute the unchanged reviewed preservation
proof and independently checks candidate-used LEF geometry. No skip flag exists.
"""
from __future__ import annotations
import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
import subprocess
try:
    from . import physical as base, preserve_graph
except ImportError:
    import physical as base
    import preserve_graph

SCHEMA = 'n2a-soc-physical-stage/3'
RC_SCHEMA = 'n2a-soc-physical-stage/4'
LOCK_SCHEMA = 'n2a-soc-physical-preservation-lock/1'
PROOF_SHA256 = 'cc2525ab143c31f1c9a56eb784befc386efbbbc3e2a80bedb1c5a9dc78ac31ee'
EXTRA_OUTPUTS = ('candidate/mapped-readback.json', 'candidate/readback.log',
                 'candidate/readback-exit-status.txt', 'candidate/independent-masters.txt',
                 'candidate/lef.log', 'candidate/lef-exit-status.txt',
                 'preservation-inputs.json', 'preservation.json')
OUTPUTS = (*base.OUTPUTS, *EXTRA_OUTPUTS)
require, record, checked = base.require, base.record, base.checked


def stage_schema(stage):
    require(stage in base.STAGES, 'Unsupported preservation stage')
    return SCHEMA if stage == base.STAGE else RC_SCHEMA


def stage_outputs(stage):
    return (*OUTPUTS, *(base.RC_OUTPUTS if stage == base.RC_STAGE else ()))


def observed(common, out):
    stage = common['stage']
    rc = {key: (out/name).read_text() for key, name in
          (('rc_before', 'physical-rc-before.tsv'), ('rc_after', 'physical-rc-after.tsv'))} if stage == base.RC_STAGE else {}
    return base.facts((out/'physical-facts.tsv').read_text(), project=common['project'],
                      top=common['top'], stage=stage, **rc)


def candidate_readback(common, out):
    selected = deepcopy(common)
    selected['files']['mapped_verilog'] = {'path': str(out/'physical.v')}
    return base.readback_producer(selected, out/'candidate')


def candidate_lef(common, out):
    f = common['files']
    p = lambda key: base.tcl_word(f[key]['path'])
    lines = ['set_thread_count 1']
    lines += [f'read_liberty {p(key)}' for key in ('std_liberty', 'macro_liberty')]
    lines += [f'read_lef {p(key)}' for key in ('tech_lef', 'std_lef', 'macro_lef')]
    lines += [f'read_verilog {base.tcl_word(out/"physical.v")}',
              f'link_design {base.tcl_word(common["top"])}',
              f'set ::n2a_master_signature {base.tcl_word(out/"candidate/independent-masters.txt")}',
              f'source {p("master_tcl")}',
              f'puts "N2A_CANDIDATE_LEF_COMPLETE {common["project"]}"', 'exit']
    return '\n'.join(lines) + '\n'


def admit(lock, out):
    require(set(lock) == {'schema', 'common', 'files'} and lock['schema'] == LOCK_SCHEMA,
            'Unknown/missing preservation lock fields')
    common_path = checked(lock['common'])
    require(common_path == out/'input-lock.json', 'Wrong common producer lock path')
    common = json.loads(common_path.read_text())
    base.admit(common)
    expected = {'preservation_python': Path(__file__), 'proof_python': Path(preserve_graph.__file__),
                'candidate_readback': out/'candidate/readback.ys', 'candidate_lef': out/'candidate/lef.tcl'}
    require(set(lock['files']) == set(expected), 'Unknown/missing preservation producer inputs')
    for key, path in expected.items():
        require(checked(lock['files'][key]) == path.resolve() and lock['files'][key] == record(path),
                f'Wrong preservation producer input: {key}')
    require(lock['files']['proof_python']['sha256'] == PROOF_SHA256, 'Unqualified preservation helper bytes')
    require((out/'candidate/readback.ys').read_text() == candidate_readback(common, out),
            'Candidate readback differs from finite ODB-export invocation')
    require((out/'candidate/lef.tcl').read_text() == candidate_lef(common, out),
            'Candidate LEF producer differs from finite pinned-view invocation')
    return common


def proof_inputs(common, out):
    """The producer derives every field; callers cannot select witnesses/views."""
    binding, _ = base.helpers()
    f = common['files']
    def identity(path):
        row = record(path)
        return {key: row[key] for key in ('path', 'sha256')}
    # The macro view is itself derived from the prepared fixed technology profile
    # and independently re-admitted by base.admit, not chosen by this receipt.
    macros = sorted(binding.liberty_models(checked(f['macro_liberty']).read_text()))
    return {'schema': 'n2a-bounded-preservation-input-proposal/1',
            'reference_json': identity(out/'mapped-readback.json'),
            'candidate_json': identity(out/'candidate/mapped-readback.json'),
            'contract': identity(checked(f['contract'])),
            'liberty': [identity(checked(f[key])) for key in ('std_liberty', 'macro_liberty')],
            'macro_masters': macros}


def recompute_proof(common, out):
    binding, _ = base.helpers()
    return preserve_graph.prove_files(proof_inputs(common, out), binding)


def terminal(out, stem, marker):
    require((out/f'{stem}-exit-status.txt').read_text() == '0\n', f'Failed/incomplete producer: {stem}')
    text = (out/f'{stem}.log').read_text()
    require(text.splitlines()[-1:] == [marker], f'Absent/nonterminal producer completion: {stem}')
    require(not re.search(r'\b(?:warning|warn|error|fatal)\b', text, re.I), f'Producer diagnostics: {stem}')


def verify_receipt(path, *, project, stage, report, expanded_sdc):
    """A schema3 receipt is never projected into, or relabelled as, schema2."""
    receipt = json.loads(Path(path).read_text())
    require(set(receipt) == {'schema', 'project', 'stage', 'top', 'lock', 'exit_status', 'outputs', 'observed'},
            'Unknown/missing preservation receipt fields')
    require(stage in base.STAGES and receipt['schema'] == stage_schema(stage) and stage == receipt['stage'],
            'Unsupported preservation schema/physical stage')
    require(receipt['project'] == project, 'Preservation project differs')
    out = Path(path).resolve().parent
    lock_path = checked(receipt['lock'])
    require(lock_path == out/'preservation-lock.json', 'Wrong preservation lock path')
    lock = json.loads(lock_path.read_text())
    common = admit(lock, out)
    require(common['project'] == project and common['top'] == receipt['top'] and common['stage'] == stage, 'Common producer identity differs')
    require(receipt['exit_status'] == {key: 0 for key in ('readback', 'reference', 'physical', 'candidate/readback', 'candidate/lef')},
            'Preservation producer failed/incomplete')
    require(set(receipt['outputs']) == set(stage_outputs(stage)), 'Preservation output set incomplete')
    outputs = {name: checked(row) for name, row in receipt['outputs'].items()}
    require(all(value == out/name for name, value in outputs.items()), 'Output path differs from finite invocation')
    # Reuse the authoritative original JSON/Verilog/contract proof unchanged.
    base.verify_binding(common, out)
    for mode in ('reference', 'physical'):
        script = checked(common['files'][f'{mode}_producer'])
        require(script == out/f'{mode}.tcl' and script.read_text() == base.producer(common, out, mode == 'physical'),
                'Common producer differs from finite invocation')
        require((out/f'{mode}-exit-status.txt').read_text() == '0\n', f'Incomplete {mode} producer')
        base.clean_sdc(outputs[f'{mode}-before.sdc'].read_text(), common['top'])
    terminal(out, 'reference', f'N2A_PHYSICAL_REFERENCE_COMPLETE {project}')
    terminal(out, 'candidate/readback', f'N2A_PHYSICAL_READBACK_COMPLETE {project}')
    terminal(out, 'candidate/lef', f'N2A_CANDIDATE_LEF_COMPLETE {project}')
    require(outputs['physical.log'].read_text() == report and
            report.splitlines()[-1:] == [f'N2A_PHYSICAL_REFERENCE_STA_COMPLETE {project}'],
            'Report differs from complete admitted physical producer')
    require(outputs['expanded_reference.sdc'].read_text() == expanded_sdc,
            'Expanded SDC differs from admitted producer')
    if stage == base.STAGE:
        require(outputs['reference.sdc'].read_bytes() == outputs['expanded_reference.sdc'].read_bytes(),
                'Physical reference differs from independently loaded common reference')
    else:
        from tools.asic.soc_baseline import placement_rc, evaluate
        require(outputs['reference.sdc'].read_bytes() == outputs['physical-common.sdc'].read_bytes(),
                'Pre-propagation common reference differs')
        require(placement_rc.without_propagation(expanded_sdc, evaluate.PROFILES[project]['clocks']) ==
                outputs['reference.sdc'].read_text(), 'Propagation changed common timing constraints')
    require(outputs['reference-port_roles.tcl'].read_bytes() == outputs['port_roles.tcl'].read_bytes(),
            'Physical port/binding roles differ from independent reference')
    facts = observed(common, out)
    require(receipt['observed'] == facts, 'Receipt contradicts actual physical facts')
    require(outputs['candidate/independent-masters.txt'].stat().st_size > 0 and
            outputs['candidate/independent-masters.txt'].read_bytes() == outputs['physical-masters.txt'].read_bytes(),
            'Candidate ODB master geometry differs from independent pinned LEF')
    require(json.loads(outputs['preservation-inputs.json'].read_text()) == proof_inputs(common, out),
            'Preservation input lock differs from authoritative producer inputs')
    proof = recompute_proof(common, out)
    require(json.loads(outputs['preservation.json'].read_text()) == proof,
            'Preservation receipt differs from full recomputation')
    require(proof['candidate_cells'] == facts['cells'] and proof['macros'] == facts['macros'] and
            proof['port_bits'] == facts['inputs'] + facts['outputs'],
            'Preservation graph coverage differs from actual database inventory')
    return {'status': 'pass', 'stage': stage, 'observed': facts, 'receipt': record(path),
            'prepared_admission': common['prepared_admission'], 'graph_admission': 'bounded_preservation',
            'preservation': proof, 'logical_qualification': 'Separate neutral baseline qualification required',
            'unrun': ['cts', 'signal_route', 'extracted_rc', 'full_power_grid_connectivity',
                      'deck_drc', 'lvs', 'ir_em', 'pad_package', 'signoff']}


def initialize(args):
    out, common, common_path = base.initialize(args)
    (out/'candidate').mkdir()
    (out/'candidate/readback.ys').write_text(candidate_readback(common, out))
    (out/'candidate/lef.tcl').write_text(candidate_lef(common, out))
    files = {'preservation_python': Path(__file__), 'proof_python': Path(preserve_graph.__file__),
             'candidate_readback': out/'candidate/readback.ys', 'candidate_lef': out/'candidate/lef.tcl'}
    lock = {'schema': LOCK_SCHEMA, 'common': record(common_path),
            'files': {key: record(value) for key, value in files.items()}}
    path = out/'preservation-lock.json'
    path.write_text(json.dumps(lock, indent=2, sort_keys=True)+'\n')
    return out, lock, path


def run(args):
    out, lock, lock_path = initialize(args)
    common = admit(lock, out)
    f = common['files']
    statuses = {}
    for mode in ('readback', 'reference', 'physical', 'candidate/readback', 'candidate/lef'):
        admit(lock, out)
        if mode.endswith('readback'):
            command = [f['yosys_launcher']['path'], '-Q', '-T', '-s', str(out/f'{mode}.ys')]
            marker = f'N2A_PHYSICAL_READBACK_COMPLETE {common["project"]}'
        else:
            command = [f['openroad_launcher']['path'], '-no_init', '-no_settings', '-exit', str(out/f'{mode}.tcl')]
            marker = (f'N2A_CANDIDATE_LEF_COMPLETE {common["project"]}' if mode == 'candidate/lef' else
                      f'N2A_PHYSICAL_REFERENCE{"_STA" if mode == "physical" else ""}_COMPLETE {common["project"]}')
        with (out/f'{mode}.log').open('x') as stream:
            process = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                                     timeout=args.timeout_seconds, check=False)
        statuses[mode] = process.returncode
        (out/f'{mode}-exit-status.txt').write_text(str(process.returncode)+'\n')
        require(process.returncode == 0, f'{mode} process failed: {process.returncode}; retained {out}')
        require((out/f'{mode}.log').read_text().splitlines()[-1:] == [marker], f'{mode} incomplete despite zero exit')
        if mode == 'readback': base.verify_binding(common, out)
        if mode in ('reference', 'physical'): base.clean_sdc((out/f'{mode}-before.sdc').read_text(), common['top'])
        if mode == 'physical': observed(common, out)
        admit(lock, out)
    (out/'preservation-inputs.json').write_text(json.dumps(proof_inputs(common, out), indent=2)+'\n')
    (out/'preservation.json').write_text(json.dumps(recompute_proof(common, out), indent=2)+'\n')
    receipt = {'schema': stage_schema(common['stage']), 'project': common['project'], 'stage': common['stage'], 'top': common['top'],
               'lock': record(lock_path), 'exit_status': statuses,
               'outputs': {name: record(out/name) for name in stage_outputs(common['stage'])},
               'observed': observed(common, out)}
    target = out/'physical-preservation-stage.json'
    target.write_text(json.dumps(receipt, indent=2, sort_keys=True)+'\n')
    verify_receipt(target, project=common['project'], stage=common['stage'],
                   report=(out/'physical.log').read_text(), expanded_sdc=(out/'expanded_reference.sdc').read_text())
    print(json.dumps({'receipt': str(target), 'stage': common['stage'],
                      'status': 'bounded-preservation producer admitted; timing requires evaluate.py'}))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('prepared', 'database', 'mapped-verilog', 'binding-receipt', 'tool-identity', 'output'):
        parser.add_argument('--'+name, required=True, type=Path)
    parser.add_argument('--baseline-evidence', required=True, type=Path, action='append')
    parser.add_argument('--timeout-seconds', type=int, default=1800)
    parser.add_argument('--stage', choices=base.STAGES, default=base.STAGE)
    args = parser.parse_args(argv)
    try:
        require(args.timeout_seconds > 0, 'Timeout must be positive')
        run(args)
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f'physical_preservation: blocked: {error}\n')


if __name__ == '__main__':
    raise SystemExit(main())
