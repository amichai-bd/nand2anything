"""Offline adapters for the original reviewed 616 and 617 retention formats.

No compiler, programmer or project tool is executed. Git is read only during
import to compare measured source bytes. Published records carry the originals
and can be checked after the author worktree has been removed.
"""
import argparse
import ast
import json
from pathlib import Path
import time

from catalog import COMMIT, canonical, digest, read_file
from external_import import source_bytes
from registry import load
from sof_library import Library, make_record, relative, utc


def layout(kind, project, board):
    original = board.replace('-', '_')
    if kind == 'retained-617' and project == 'n2d':
        prefix = f'transfer-{original}'
        return prefix, f'{prefix}/{original}.summary.json', f'{prefix}/n2d_{original}.sof'
    if kind == 'retained-616' and project in ('n2d', 'n2m'):
        group = 'combined-doom' if project == 'n2d' else 'original-mario'
        driver = 'combined-fit-driver' if project == 'n2d' else 'mario-fit-driver'
        prefix = f'{group}/{project}_{original}'
        return prefix, f'provenance/{driver}/{original}.summary.json', f'{prefix}/output_files/{project}_{original}.sof'
    raise ValueError('unsupported retained format/project')


def original(proofs, name):
    return proofs['original/' + relative(name)]


def proof_hash(manifest, name):
    value = manifest['files'][name]
    return value['sha256'] if isinstance(value, dict) else value



def measured_config_paths(project, board):
    if project == 'n2d':
        return 'src/nand2doom/tools/quartus.py', 'src/nand2doom/cfg/n2d_quartus.json'
    config = 'n2m_de2_115_quartus.json' if board == 'de2-115' else 'n2m_quartus.json'
    return 'src/nand2mario/tools/n2m_quartus.py', 'src/nand2mario/cfg/' + config


def verify_config(project, board, inputs, proofs):
    launcher, name = measured_config_paths(project, board)
    config = json.loads(proofs['source/' + name])
    if project == 'n2d':
        # Read literal declarative defaults from the measured launcher without
        # importing/executing project code or substituting current-main policy.
        declarations = ast.parse(proofs['source/' + launcher])
        defaults = next(ast.literal_eval(node.value) for node in declarations.body
                        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'BOARD_DEFAULTS'
                                                               for t in node.targets))
        boards = config.pop('boards', {})
        original_board = board.replace('-', '_')
        if original_board != 'de10_lite':
            overrides = dict(boards[original_board])
            replacements = overrides.pop('source_replacements', {})
            config = dict(config, **overrides, sources=[replacements.get(n,n) for n in config['sources']])
        config['board'] = original_board
        for key,value in defaults.items():
            config.setdefault(key,value)
    if canonical(config) != canonical(inputs['config']):
        raise ValueError('retained effective board configuration differs from measured source')

def verify(record, image, proofs, registry):
    provenance = record['provenance']
    kind, project, board = provenance['kind'], record['project'], record['board']
    prefix, summary_name, sof_name = layout(kind, project, board)
    raw_manifest = proofs['retention-manifest.json']
    if digest(raw_manifest) != provenance['retention_sha256']:
        raise ValueError('retention manifest digest mismatch')
    manifest = json.loads(raw_manifest)
    if digest(image) != proof_hash(manifest, sof_name):
        raise ValueError('retained SOF hash mismatch')
    for name, data in proofs.items():
        if name.startswith('original/') and digest(data) != proof_hash(manifest, name[len('original/'):]):
            raise ValueError(f'retained proof mismatch: {name}')
    inputs = json.loads(original(proofs, prefix + '/inputs.json'))
    evidence = json.loads(original(proofs, prefix + '/evidence.json'))
    summary = json.loads(original(proofs, summary_name))
    source = record['source']
    try:
        verify_config(project, board, inputs, proofs)
    except (SyntaxError, StopIteration) as exc:
        raise ValueError('measured configuration/default proof missing') from exc
    config = inputs['config']
    if (config.get('project') != project + '_' + board.replace('-', '_')
            or config.get('device') != registry.board(board).device or config.get('clock_hz') != 25000000
            or config.get('board', board.replace('-', '_')) != board.replace('-', '_')):
        raise ValueError('retained board/device/clock mismatch')
    if (summary.get('source') != source or type(summary.get('returncode')) is not int
            or summary['returncode'] != 0 or summary.get('board', summary.get('name')) != board.replace('-', '_')):
        raise ValueError('retained measured source/success/board mismatch')
    command = ['python3', '-B', *registry.projects[project]['boards'][board]['synthesis']['argv']]
    if summary.get('command') != command:
        raise ValueError('retained command differs from registered flow')
    if project == 'n2m':
        source_record = json.loads(original(proofs, prefix + '/source.json'))
        if source_record.get('source_sha') != source:
            raise ValueError('Mario measured source mismatch')
        tool = source_record.get('quartus_version')
    else:
        tool = summary.get('quartus_version')
    if not isinstance(tool, str) or 'Version ' not in tool or provenance.get('tool') != tool:
        raise ValueError('original Quartus version proof missing')
    if kind == 'retained-617' and manifest.get('source') != source:
        raise ValueError('original retention source mismatch')
    hashes = inputs['sha256']
    required = set(config['sources'] + config['headers'] + [config['settings'], config['constraints']])
    if not required or set(hashes) != required:
        raise ValueError('retained source/input closure incomplete')
    for name, sha in hashes.items():
        data = proofs['source/' + relative(name)]
        if digest(data) != sha:
            raise ValueError('retained source/input hash mismatch: ' + name)
        if kind == 'retained-616' and original(proofs, prefix + '/' + name) != data:
            raise ValueError('retained staged input differs from measured source: ' + name)
    if kind == 'retained-616':
        # Retained measured launcher/config, not current-main replacements.
        stem = 'nand2doom' if project == 'n2d' else 'nand2mario'
        launcher = 'quartus.py' if project == 'n2d' else 'n2m_quartus.py'
        group = 'combined-doom' if project == 'n2d' else 'original-mario'
        for name in (f'src/{stem}/tools/{launcher}', f'src/{stem}/cfg/{project}_quartus.json'):
            retained = original(proofs, f'provenance/measured-tools/{group}/{name}')
            if retained != proofs['source/' + name]:
                raise ValueError('measured launcher/config proof mismatch')
    if (not evidence.get('timing') or not evidence.get('resources') or not evidence.get('reviewed_warnings')
            or not evidence.get('sdram_timing', {}).get('worst_margin_ns')):
        raise ValueError('retained timing/resource/warning proof missing')
    if project == 'n2d' and evidence.get('warning_summary', {}).get('stage') != 'full_compile':
        raise ValueError('Doom full compile warning gate missing')
    if project == 'n2m' and (evidence.get('schema') != 'n2m-fit-evidence/1'
                           or evidence.get('device') != record['device'] or evidence.get('ignored_constraints') != 0
                           or not evidence.get('unconstrained') or any(evidence['unconstrained'].values())):
        raise ValueError('Mario full fit constraints gate failed')
    margins = [evidence.get('minimum_slack_ns'), *[r.get('slack_ns') for r in evidence['timing']],
               *evidence['sdram_timing']['worst_margin_ns'].values()]
    if any(type(n) not in (int, float) or not 0 <= n < float('inf') for n in margins):
        raise ValueError('retained timing gate failed')
    date = None
    reports = []
    for name in manifest['files']:
        if name.startswith(prefix + '/') and Path(name).suffix in ('.rpt', '.summary', '.tsv'):
            reports.append(name)
            data = original(proofs, name)
            if name.endswith('.flow.rpt'):
                lines = data.decode(errors='replace').splitlines()
                if len(lines) > 1:
                    date = lines[1].strip()
    if kind == 'retained-616' and not reports:
        raise ValueError('retained raw reports missing')
    if record.get('built_at') is not None or record.get('build_date_text') != date:
        raise ValueError('historical timezone-unknown build date must preserve original report text')
    if provenance.get('limitations') != ['Historical Quartus executable hash not established; original version and command evidence retained.']:
        raise ValueError('historical tool identity limitation must be explicit')


def capture(retained, manifest_sha256, kind, project, board, registry, source_reader=None, clock=time.time):
    retained = Path(retained)
    source_reader = source_reader or source_bytes
    raw = read_file(retained / 'retention-manifest.json')
    if digest(raw) != manifest_sha256:
        raise ValueError('supplied retention manifest SHA-256 mismatch')
    manifest = json.loads(raw)
    prefix, summary_name, sof_name = layout(kind, project, board)
    proofs = {'retention-manifest.json': raw}

    def take(name):
        data = read_file(retained / relative(name))
        if digest(data) != proof_hash(manifest, name):
            raise ValueError('missing/mismatched retained proof: ' + name)
        proofs['original/' + name] = data
        return data

    image = read_file(retained / sof_name)
    summary = json.loads(take(summary_name))
    source = summary['source']
    if not COMMIT.fullmatch(source):
        raise ValueError('full original source identity required')
    inputs = json.loads(take(prefix + '/inputs.json'))
    take(prefix + '/evidence.json')
    tool = summary.get('quartus_version')
    if project == 'n2m':
        tool = json.loads(take(prefix + '/source.json'))['quartus_version']
    for name, sha in inputs['sha256'].items():
        data = source_reader(source, name)
        if digest(data) != sha:
            raise ValueError('measured source does not match retained input: ' + name)
        proofs['source/' + relative(name)] = data
        if kind == 'retained-616' and take(prefix + '/' + name) != data:
            raise ValueError('retained staged input differs from measured source: ' + name)
    if kind == 'retained-616':
        stem = 'nand2doom' if project == 'n2d' else 'nand2mario'
        launcher = 'quartus.py' if project == 'n2d' else 'n2m_quartus.py'
        group = 'combined-doom' if project == 'n2d' else 'original-mario'
        for name in (f'src/{stem}/tools/{launcher}', f'src/{stem}/cfg/{project}_quartus.json'):
            data = take(f'provenance/measured-tools/{group}/{name}')
            if data != source_reader(source, name):
                raise ValueError('measured tool/config snapshot differs from original source')
            proofs['source/' + name] = data
    for name in measured_config_paths(project, board):
        proofs['source/' + name] = source_reader(source, name)
    date = None
    for name in manifest['files']:
        if name.startswith(prefix + '/') and Path(name).suffix in ('.rpt', '.summary', '.tsv'):
            data = take(name)
            if name.endswith('.flow.rpt'):
                lines = data.decode(errors='replace').splitlines()
                if len(lines) > 1:
                    date = lines[1].strip()
    provenance = dict(kind=kind, retention_sha256=manifest_sha256, tool=tool,
                      limitations=['Historical Quartus executable hash not established; original version and command evidence retained.'])
    record = make_record(project, board, registry.board(board).device, source, image, proofs,
                         provenance, build_date_text=date, imported_at=utc(clock()))
    verify(record, image, proofs, registry)
    return record, image, proofs


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--retained', type=Path, required=True)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--format', choices=('retained-616', 'retained-617'), required=True)
    parser.add_argument('--project', choices=('n2d', 'n2m'), required=True)
    parser.add_argument('--board', choices=('de2-115', 'de10-lite'), required=True)
    parser.add_argument('--sof-library', type=Path)
    args = parser.parse_args()
    try:
        registry = load()
        content = capture(args.retained, args.manifest_sha256, args.format, args.project, args.board, registry)
        print(Library(args.sof_library).publish(*content, registry))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(1, f'import refused: {exc}\n')


if __name__ == '__main__':
    main()
