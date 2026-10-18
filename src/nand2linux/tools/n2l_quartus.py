"""Stage an immutable Quartus project, or explicitly build and gate a DE2-115 image.

One board profile exists: the single nand2linux implementation (CPU with MMU,
TLB, caches and SDRAM controller) on the DE2-115, the only nand2linux board,
staged from the checked-in QSF under fpga bound by cfg/de2_115.json. It selects the Intel
backend of the common ROM exclusively and stages the boot image as an exact
Intel .mif (word for word from the producer's hex, never padded) selected
through a top-level parameter. verify_snapshot compares a staged directory with
its recorded manifest under a caller-supplied manifest hash.

Only that profile is accepted. Any other --profile selector, including
"retained", is rejected explicitly (see RETIRED_PROFILE) rather than mapped onto
the single profile, and verify_snapshot refuses a snapshot manifest recording
another profile with the same message. The implementation's Quartus warning
inventory is checked by cached_full_warnings.py against its exact per-fit
native inventories.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'src/nand2linux/tools'))
sys.path.insert(0, str(ROOT/'tools/build'))
from linux_software import output_path, check_destination
import rom_image

CACHED_STAGING = ROOT/'src/nand2linux/cfg/de2_115.json'
# The one board (wiki/project/architecture.md): its checked-in QSF bound by
# its staging owner. --board names it explicitly and accepts nothing else.
BOARD_STAGING = {'de2_115': None}   # CACHED_STAGING, read at call time
PROFILE = 'cached'   # the manifest/contract identity of the single implementation
RETIRED_PROFILE = ('the "retained" board profile is not supported; '
                   'n2l_quartus stages exactly one profile and does not map other inputs onto it')
ROM_PORTABLE = 'src/common/rtl/n2a_rom_portable.sv'
ROM_INTEL = 'src/common/rtl/n2a_rom_intel.sv'
MANIFEST = 'inputs.json'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _repo_file(name, label='source'):
    """A repository-relative regular file: no absolute path, `..`, escape or symlink component."""
    if not isinstance(name, str) or not re.fullmatch(r'[\w./-]+', name) or '..' in Path(name).parts or Path(name).is_absolute():
        raise ValueError(f'invalid {label} path: {name}')
    node = ROOT
    for part in Path(name).parts:
        node = node/part
        if node.is_symlink():
            raise ValueError(f'{label} symlink component: {name}')
    path = ROOT/name
    if not path.resolve().is_relative_to(ROOT) or not path.is_file():
        raise ValueError(f'missing/nonlocal {label}: {name}')
    return path


def header_closure(sources):
    """Transitive `include closure of the given repository-relative HDL sources.

    Includes are repository-root relative (the QSF SEARCH_PATH is the root), so
    every reached header is a repository file; a missing, escaping or symlinked
    include fails. Returns the ordered list of headers not already in sources."""
    seen, order, pending = set(sources), [], list(sources)
    while pending:
        name = pending.pop(0)
        text = _repo_file(name, 'HDL source').read_text()
        for include in re.findall(r'`include\s+"([^"]+)"', re.sub(r'//[^\n]*', '', text)):
            if include not in seen:
                _repo_file(include, 'HDL include')
                seen.add(include)
                order.append(include)
                pending.append(include)
    return order


def _strip(text):
    return re.sub(r'//[^\n]*|/\*.*?\*/', '', text, flags=re.S)


def _modules(texts):
    """module name -> comment-stripped source text, over the staged sources."""
    modules = {}
    for text in texts.values():
        stripped = _strip(text)
        for match in re.finditer(r'\bmodule\s+(\w+)(.*?)\bendmodule\b', stripped, re.S):
            modules[match[1]] = 'module ' + match[1] + match[2]
    return modules


def _direct_scope(scope):
    """`scope` with the bodies of its labelled generate blocks removed, so an
    instance declared inside `begin : label ... end` is reachable only through
    that label in the path (never by omitting it)."""
    while True:
        start = re.search(r'\bbegin\s*:\s*\w+\b', scope)
        if not start:
            return scope
        body = _labelled_block(scope, start[0].split(':')[1].strip())
        scope = scope[:start.start()] + scope[start.end() + len(body):]
        # the block's own `end` token is left behind and matches nothing


def _instantiation(module_text, instance):
    """(child module name, parameter override text) of the instance named
    `instance` declared directly in `module_text` (labelled generate bodies
    excluded), or None. Matches `Child #( ... ) instance (` and
    `Child instance (`; generate labels are not instances."""
    match = re.search(rf'\b(\w+)\s*(#\((?:[^()]|\([^()]*\))*\))?\s*{re.escape(instance)}\s*\(', _direct_scope(module_text))
    if not match or match[1] in ('begin', 'end', 'if', 'else', 'for', 'generate'):
        return None
    return match[1], (match[2] or '')


def _labelled_block(scope, label):
    """The text of the generate block `begin : label ... end` bounded by its
    matching `end` (nested begin/end counted), or None when the label is absent.
    A suffix of the module is never used as a block."""
    start = re.search(rf'\bbegin\s*:\s*{re.escape(label)}\b', scope)
    if not start:
        return None
    depth = 1
    for token in re.finditer(r'\b(begin|end)\b', scope[start.end():]):
        depth += 1 if token[1] == 'begin' else -1
        if depth == 0:
            return scope[start.end():start.end() + token.start()]
    raise ValueError(f'ROM chain: generate block {label} has no matching end')


def check_instance_chain(path, top_module, top_parameter, modules):
    """Exact parent-child chain from the profile top to the common ROM, with
    the image-name parameter forwarded at every level.

    `path` is dot-separated instance names, possibly with generate labels
    (`gen_x`), starting inside `top_module`. At each instance the parent must
    declare the current parameter and pass it to exactly one child parameter
    (`.CHILD_PARAM(CURRENT_PARAM)`), which becomes the current parameter in
    the child module; a generate label must exist in the current module and
    the next instance must be declared inside that labelled block. The last
    segment must instantiate `n2a_rom` with `.INIT_FILE(CURRENT_PARAM)`.
    Returns the n2a_rom parameter override text. A bag-of-names match is not
    accepted: wrong parent, reordered segments, a literal instead of a
    forwarded parameter, or a missing final consumer all fail."""
    if top_module not in modules:
        raise ValueError(f'top module {top_module} is not among the staged sources')
    module, text, parameter = top_module, modules[top_module], top_parameter
    if not re.search(rf'\bparameter\s+(?:\w+\s+)?{re.escape(parameter)}\s*=', text.split(');', 1)[0]):
        raise ValueError(f'{module} does not declare parameter {parameter}')
    scope = text
    segments = path.split('.')
    for index, segment in enumerate(segments):
        found = _instantiation(scope, segment)
        if not found:
            block = _labelled_block(scope, segment)
            if block is not None:
                scope = block  # the next segment must be declared inside this block only
                continue
        if not found:
            raise ValueError(f'ROM chain: instance {segment} not found in {module} (after {".".join(segments[:index]) or "top"})')
        child, overrides = found
        forwarded = [(k, v) for k, v in re.findall(r'\.(\w+)\s*\(\s*([^()\s]+)\s*\)', overrides) if v == parameter]
        if child == 'n2a_rom':
            if index != len(segments) - 1:
                raise ValueError('ROM chain: n2a_rom reached before the last path segment')
            if ('INIT_FILE', parameter) not in forwarded:
                raise ValueError(f'ROM chain: {module}.{segment} does not pass .INIT_FILE({parameter})')
            return module, segment, overrides
        if len(forwarded) != 1:
            raise ValueError(f'ROM chain: {module}.{segment} must forward {parameter} to exactly one child parameter, found {forwarded}')
        parameter = forwarded[0][0]
        if child not in modules:
            raise ValueError(f'ROM chain: module {child} of instance {segment} is not among the staged sources')
        module, text = child, modules[child]
        if not re.search(rf'\bparameter\s+(?:\w+\s+)?{re.escape(parameter)}\s*=', text.split(');', 1)[0]):
            raise ValueError(f'ROM chain: {module} does not declare forwarded parameter {parameter}')
        scope = text
    raise ValueError('ROM chain: path does not end at an n2a_rom instance')


def _rom_sites(texts):
    """Every n2a_rom instantiation site in the staged sources: (file, instance name)."""
    sites = set()
    for name, text in texts.items():
        if name in (ROM_PORTABLE, ROM_INTEL):
            continue
        for instance in re.findall(r'\bn2a_rom\s*#\((?:[^()]|\([^()]*\))*\)\s*(\w+)\s*\(', _strip(text)):
            sites.add((name, instance))
    return sites


def _rom_selection(sources, rom_images, texts):
    """The Intel ROM file is listed exactly when ROM consumers are staged, the
    portable file never is, and the number of rom_images entries equals the
    number of n2a_rom instantiation sites in the closure (each entry's chain
    must then end at a distinct site, checked by _rom_records)."""
    sites = _rom_sites(texts)
    if ROM_PORTABLE in sources:
        raise ValueError('portable ROM backend in a synthesis source list')
    if bool(rom_images) != (ROM_INTEL in sources):
        raise ValueError('rom_images and n2a_rom_intel.sv must be present together or absent together')
    if len(sites) != len(rom_images):
        raise ValueError(f'{len(sites)} n2a_rom consumer site(s) {sorted(sites)} but {len(rom_images)} rom_images entr(y/ies)')
    return sites


def _rom_records(rom_images, hex_bytes_by_name, geometry_of_consumer, top_module, texts):
    """Validate and convert every rom_images entry; returns {instance: (record, mif_text)}.
    `geometry_of_consumer(instance, consumer_module, n2a_rom_overrides, consumer_text)`
    resolves the geometry the consumer actually parameterizes (profile-specific)."""
    records = {}
    modules = _modules(texts)
    module_files = {name: [n for n, t in texts.items() if re.search(rf'^\s*module\s+{name}\b', _strip(t), re.M)][0]
                    for name in modules}
    ended_at = set()
    for instance, spec in rom_images.items():
        for key in ('parameter', 'hex', 'mif', 'data_width', 'depth'):
            if key not in spec:
                raise ValueError(f'rom_images[{instance}] lacks {key}')
        if not re.fullmatch(r'\w+', spec['parameter']) or not re.fullmatch(r'[\w.-]+\.mif', spec['mif']):
            raise ValueError(f'rom_images[{instance}] has an invalid parameter or mif name')
        module, site_instance, overrides = check_instance_chain(instance, top_module, spec['parameter'], modules)
        site = (module_files[module], site_instance)
        if site in ended_at:
            raise ValueError(f'rom_images entries {instance} and another end at the same consumer site {site}')
        ended_at.add(site)
        width, depth = geometry_of_consumer(instance, module, overrides, modules[module])
        if (spec['data_width'], spec['depth']) != (width, depth):
            raise ValueError(f'rom_images[{instance}] geometry {spec["data_width"]}x{spec["depth"]} differs from consumer {width}x{depth}')
        if spec['hex'] not in hex_bytes_by_name:
            raise ValueError(f'rom_images[{instance}] image {spec["hex"]} is not a validated boot output')
        hex_text = hex_bytes_by_name[spec['hex']].decode('ascii')
        mif_text, record = rom_image.convert_hex_to_mif(hex_text, width, depth)
        record.update({'parameter': spec['parameter'], 'hex': spec['hex'], 'mif': spec['mif'],
                       'qsf_parameter_line': f'set_parameter -name {spec["parameter"]} "{spec["mif"]}"'})
        records[instance] = (record, mif_text)
    if ended_at != _rom_sites(texts):
        raise ValueError(f'rom_images chains end at {sorted(ended_at)} but the closure has consumer sites {sorted(_rom_sites(texts))}')
    return records


# ------------------------------------------------- overrides and audit script

def _overrides_map(overrides):
    """`.NAME(expr)` pairs of one instantiation's parameter override text."""
    pairs = re.findall(r'\.(\w+)\s*\(\s*((?:[^()]|\([^()]*\))*?)\s*\)', overrides)
    names = [name for name, _ in pairs]
    if len(set(names)) != len(names):
        raise ValueError(f'ROM site repeats a parameter override: {names}')
    return dict(pairs)


# ------------------------------------------------------------------ cached

def _lexical_repo_path(qsf_dir_relative, value):
    """Repository-relative path of a QSF file reference, normalized lexically
    (so an intentional `../../` inside the repository is allowed) WITHOUT
    following symbolic links; `_repo_file` then rejects any symlink component.
    A reference that leaves the repository lexically is refused."""
    if Path(value).is_absolute():
        raise ValueError(f'absolute QSF file reference: {value}')
    parts = list(Path(qsf_dir_relative).parts)
    for part in Path(value).parts:
        if part == '..':
            if not parts:
                raise ValueError(f'QSF file reference escapes the repository: {value}')
            parts.pop()
        elif part not in ('.', ''):
            parts.append(part)
    return Path(*parts).as_posix()


def _qsf_rows(qsf_text, qsf_dir):
    """(SYSTEMVERILOG_FILE sources, SDC files, sourced settings, set_parameter
    names) as lexical repository-relative paths (symlinks are not followed)."""
    qsf_dir_relative = Path(qsf_dir).relative_to(ROOT).as_posix() if Path(qsf_dir).is_absolute() else Path(qsf_dir).as_posix()
    sources, sdcs, settings, parameters = [], [], [], []
    for line in qsf_text.splitlines():
        words = shlex.split(line, comments=True)
        if not words:
            continue
        if words[:3] == ['set_global_assignment', '-name', 'SYSTEMVERILOG_FILE']:
            sources.append(_lexical_repo_path(qsf_dir_relative, words[3]))
        elif words[:3] == ['set_global_assignment', '-name', 'SDC_FILE']:
            sdcs.append(_lexical_repo_path(qsf_dir_relative, words[3]))
        elif words[0] == 'source' and len(words) == 2:
            settings.append(_lexical_repo_path(qsf_dir_relative, words[1]))
        elif words[:2] == ['set_parameter', '-name'] and len(words) >= 3:
            parameters.append(words[2])
    return sources, sdcs, settings, parameters


def _package_int(text, name):
    match = re.search(rf'parameter\s+int\s+{name}\s*=\s*([0-9a-fA-Fxh\'_]+)\s*;', text)
    if not match:
        raise ValueError(f'cached package constant {name} not found')
    literal = match[1].split("'h")[-1].replace('_', '')
    return int(literal, 16) if "'h" in match[1] else int(match[1], 0)


def _cached_geometry(texts):
    """Cached boot ROM: the geometry the consumer actually parameterizes.
    Supported forms are exactly the two profiles' current source, nothing more:
    site `.DATA_WIDTH(n2l_pkg::CACHE_LINE_W)` and `.DEPTH(DEPTH)`;
    consumer `parameter int SIZE_BYTES = n2l_pkg::N2L_BOOTROM_SIZE_BYTES`
    and `localparam int DEPTH = SIZE_BYTES / n2l_pkg::CACHE_LINE_BYTES`;
    package `CACHE_LINE_W = CACHE_LINE_BYTES * 8` with literal
    `CACHE_LINE_BYTES` and `N2L_BOOTROM_SIZE_BYTES`; and no SIZE_BYTES override
    at any n2l_boot_rom instantiation. Anything else fails closed."""
    package = [t for n, t in texts.items() if n.endswith('/n2l_pkg.sv')]
    if len(package) != 1:
        raise ValueError('cached closure must stage exactly one n2l_pkg.sv')
    pkg = _strip(package[0])
    if not re.search(r'parameter\s+int\s+CACHE_LINE_W\s*=\s*CACHE_LINE_BYTES\s*\*\s*8\s*;', pkg):
        raise ValueError('cached package CACHE_LINE_W is not CACHE_LINE_BYTES * 8')
    line_bytes = _package_int(pkg, 'CACHE_LINE_BYTES')
    rom_bytes = _package_int(pkg, 'N2L_BOOTROM_SIZE_BYTES')
    if line_bytes <= 0 or rom_bytes % line_bytes:
        raise ValueError('cached ROM size is not a whole number of lines')
    for name, text in texts.items():
        for overrides in re.findall(r'\bn2l_boot_rom\s*(#\((?:[^()]|\([^()]*\))*\))\s*\w+\s*\(', _strip(text)):
            if 'SIZE_BYTES' in _overrides_map(overrides):
                raise ValueError(f'{name} overrides n2l_boot_rom SIZE_BYTES; the package size is the contract')

    def geometry(_instance, module, overrides, module_text):
        if module != 'n2l_boot_rom':
            raise ValueError(f'cached ROM consumer must be n2l_boot_rom, found {module}')
        values = _overrides_map(overrides)
        allowed = {'DATA_WIDTH', 'DEPTH', 'INIT_FILE', 'INIT_PLUSARG_FORMAT'}
        if set(values) - allowed or not {'DATA_WIDTH', 'DEPTH'} <= set(values):
            raise ValueError(f'cached ROM site overrides {sorted(values)}; need DATA_WIDTH and DEPTH only')
        if re.sub(r'\s+', '', values['DATA_WIDTH']) != 'n2l_pkg::CACHE_LINE_W':
            raise ValueError(f'cached ROM site DATA_WIDTH must be n2l_pkg::CACHE_LINE_W, found {values["DATA_WIDTH"]!r}')
        if values['DEPTH'].strip() != 'DEPTH':
            raise ValueError(f'cached ROM site DEPTH must be the consumer localparam DEPTH, found {values["DEPTH"]!r}')
        header = module_text.split(');', 1)[0]
        if not re.search(r'parameter\s+int\s+SIZE_BYTES\s*=\s*n2l_pkg::N2L_BOOTROM_SIZE_BYTES\s*[,)]', header):
            raise ValueError('cached ROM consumer SIZE_BYTES default is not the package boot ROM size')
        if not re.search(r'localparam\s+int\s+DEPTH\s*=\s*SIZE_BYTES\s*/\s*n2l_pkg::CACHE_LINE_BYTES\s*;', module_text):
            raise ValueError('cached ROM consumer DEPTH is not SIZE_BYTES / n2l_pkg::CACHE_LINE_BYTES')
        return line_bytes * 8, rom_bytes // line_bytes
    return geometry


def stale_boot_inputs(manifest_inputs, root=ROOT):
    """The declared boot inputs whose current bytes differ from the digest a boot manifest recorded:
    a list of `{'name', 'recorded', 'current'}` in manifest order (`current` is None for a missing
    or symlinked file). Empty when the boot directory is fresh against `root`. Pure comparison: the
    console names these inputs in its Synthesize dialog before rebuilding; validate_cached fails
    closed on them."""
    changed = []
    for name, expected in manifest_inputs.items():
        path = Path(root) / name
        current = digest(path.read_bytes()) if path.is_file() and not path.is_symlink() else None
        if current != expected:
            changed.append({'name': name, 'recorded': expected, 'current': current})
    return changed


def stale_boot_text(changed):
    """One line naming the stale inputs with their recorded → current digest prefixes."""
    return ', '.join(f"{Path(c['name']).name} ({c['recorded'][:12]} → {(c['current'] or 'missing')[:12]})" for c in changed)


def validate_cached(boot, staging=None):
    """Cached profile: the checked-in QSF is the source/constraint authority; the
    staging owner binds its project, top, ROM image geometry and the producer
    manifest of a fresh current-source cached boot build. `staging` selects a
    board's owner (default: the DE2-115 owner)."""
    from n2l_boot import pinned_layout, render_linker, pack_rom, MAP, PROJECT
    staging = staging or CACHED_STAGING
    owner = json.loads(staging.read_text())
    for key in ('project', 'qsf', 'top', 'rom_images', 'boot_manifest'):
        if key not in owner:
            raise ValueError(f'cached staging owner lacks {key}')
    if not re.fullmatch(r'[A-Za-z0-9_]+', owner['project']) or not re.fullmatch(r'\w+', owner['top']):
        raise ValueError('invalid cached project/top')
    qsf_path = _repo_file(owner['qsf'], 'QSF')
    qsf_text = qsf_path.read_text()
    sources, sdcs, settings, parameters = _qsf_rows(qsf_text, qsf_path.parent)
    if len(sdcs) != 1 or len(settings) > 1:
        raise ValueError('cached QSF must name exactly one SDC and at most one sourced settings file')
    # Refuse escaping/missing/symlinked references before interpreting names.
    files = {}
    for name in sources + sdcs + settings + [owner['qsf']]:
        files[name] = _repo_file(name).read_bytes()
    top_entries = [s for s in sources if Path(s).name == f'{owner["top"]}.sv']
    if len(top_entries) != 1:
        raise ValueError('cached top source must appear exactly once in the QSF')
    if f'set_global_assignment -name TOP_LEVEL_ENTITY {owner["top"]}' not in qsf_text:
        raise ValueError('cached QSF top-level entity differs from the staging owner')
    for header in header_closure(sources):
        files[header] = _repo_file(header, 'HDL include').read_bytes()
    texts = {name: files[name].decode() for name in sources}
    for instance, spec in owner['rom_images'].items():
        if spec.get('parameter') in parameters:
            raise ValueError(f'cached QSF already assigns parameter {spec["parameter"]}')
    _rom_selection(sources, owner['rom_images'], texts)
    # Fresh current-source cached boot manifest: exact declared producer inputs,
    # every output hash, packing tied to the producer and the pinned map.
    manifest = json.loads((boot/'manifest.json').read_text())
    declared = owner['boot_manifest']
    if manifest.get('protocol') != 'N2L1':
        raise ValueError('cached boot manifest must be the N2L1 producer contract')
    if set(manifest.get('inputs', {})) != set(declared['inputs']):
        raise ValueError(f'cached boot inputs differ from the declared producer inputs: '
                         f'missing={sorted(set(declared["inputs"])-set(manifest.get("inputs", {})))} '
                         f'extra={sorted(set(manifest.get("inputs", {}))-set(declared["inputs"]))}')
    for name in manifest['inputs']:
        _repo_file(name, 'boot input')                   # every declared input is a repository file first
    stale = stale_boot_inputs(manifest['inputs'])
    if stale:
        raise ValueError('stale cached boot input: ' + stale_boot_text(stale))
    regions = pinned_layout()
    if manifest.get('linker_sha256') != digest(render_linker(regions).encode()):
        raise ValueError('cached boot manifest linker differs from the pinned map rendering')
    if manifest.get('map_sha256') != digest(MAP.read_bytes()):
        raise ValueError('cached boot manifest map identity differs from the pinned map')
    if set(manifest.get('outputs', {})) != set(declared['outputs']):
        raise ValueError('cached boot manifest outputs differ from the declared producer outputs')
    for name, expected in manifest['outputs'].items():
        data = (boot/name).read_bytes()
        if digest(data) != expected:
            raise ValueError(f'cached boot output hash mismatch: {name}')
        files[f'boot/{name}'] = data
    hex_name = [spec['hex'] for spec in owner['rom_images'].values()]
    if hex_name and files[f'boot/{hex_name[0]}'].decode('ascii') != pack_rom(files['boot/boot_loader.bin']):
        raise ValueError('cached boot hex is not the producer packing of boot_loader.bin')
    files['boot/manifest.json'] = (boot/'manifest.json').read_bytes()
    files['cached-staging.json'] = staging.read_bytes()
    owner['_rom'] = _rom_records(owner['rom_images'], {name: files[f'boot/{name}'] for name in manifest['outputs']},
                                 _cached_geometry(texts), owner['top'], texts)
    owner['_files'] = files
    owner['_qsf_text'] = qsf_text
    return owner


def stage_cached(output, owner, quartus_root=None):
    output = output_path(output)
    if output.exists():
        raise ValueError('stage output must be a fresh directory')
    files = dict(owner['_files'])
    qsf_dir = Path(owner['qsf']).parent.as_posix()
    qsf_text = owner['_qsf_text']
    vendor = {}
    if '@QUARTUS_MEGAFUNCTIONS@' in qsf_text:
        root = quartus_root or os.environ.get('QUARTUS_ROOTDIR')
        if not root:
            raise ValueError('JTAG staging requires --quartus-root (or QUARTUS_ROOTDIR) containing libraries/megafunctions/sld_hub.vhd')
        library = Path(root) / 'libraries/megafunctions/sld_hub.vhd'
        if library.is_symlink() or not library.is_file():
            raise ValueError('Quartus root lacks the regular vendor sld_hub.vhd file')
        expected = ['set_global_assignment -name SEARCH_PATH "@QUARTUS_MEGAFUNCTIONS@"',
                    'set_global_assignment -name VHDL_FILE "@QUARTUS_MEGAFUNCTIONS@/sld_hub.vhd" -library altera_sld']
        actual = [line for line in qsf_text.splitlines() if '@QUARTUS_MEGAFUNCTIONS@' in line and not line.lstrip().startswith('#')]
        if [shlex.split(line) for line in actual] != [shlex.split(line) for line in expected]:
            raise ValueError('unexpected Quartus library placeholder: only the explicit SLD search path and VHDL library are supported')
        relative = f'{qsf_dir}/vendor/megafunctions/sld_hub.vhd'
        files[relative] = library.read_bytes()
        vendor = {'altera_sld': {'source': str(library.resolve()), 'staged': relative,
                               'sha256': digest(files[relative]), 'qsf_original_sha256': digest(files[owner['qsf']])}}
        qsf_text = qsf_text.replace('@QUARTUS_MEGAFUNCTIONS@', 'vendor/megafunctions')
    trailer = ['', '# generated by n2l_quartus.py: canonical exact ROM image selection']
    rom_records = {}
    for instance, (record, mif_text) in owner['_rom'].items():
        files[f'{qsf_dir}/{record["mif"]}'] = mif_text.encode('ascii')
        trailer.append(record['qsf_parameter_line'])
        rom_records[instance] = record
    files[owner['qsf']] = (qsf_text.rstrip('\n') + '\n' + '\n'.join(trailer) + '\n').encode()
    files[f'{qsf_dir}/{owner["project"]}.qpf'] = f'PROJECT_REVISION = "{owner["project"]}"\n'.encode()
    return _write_snapshot(output, files, {'profile': PROFILE, 'project': owner['project'],
                                            'qsf': owner['qsf'], 'rom_images': rom_records,
                                            'vendor_libraries': vendor})


# --------------------------------------------------------- snapshot record

def _write_snapshot(output, files, record):
    for name in files:
        if Path(name).is_absolute() or '..' in Path(name).parts:
            raise ValueError(f'unsafe snapshot path: {name}')
        check_destination(output/name)
    hashes = {name: digest(data) for name, data in files.items()}
    manifest = dict(record, files=hashes)
    manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True)+'\n').encode()
    check_destination(output/MANIFEST)
    for name, data in files.items():
        path = output/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (output/MANIFEST).write_bytes(manifest_bytes)
    return {'files': hashes, 'manifest_sha256': digest(manifest_bytes)}


def verify_snapshot(output, expected_manifest_sha256):
    """Compare a staged snapshot with its RECORDED manifest, authenticated by the
    caller-supplied manifest hash (the launcher pins it independently). Never
    rewrites anything. Every recorded file must exist with its recorded hash,
    no unrecorded file may exist, the QSF must carry exactly the recorded ROM
    parameter assignments, and each staged MIF must still equal its hex word
    for word. Raises ValueError listing every problem."""
    output = Path(os.path.abspath(output))
    if not re.fullmatch(r'[0-9a-f]{64}', expected_manifest_sha256 or ''):
        raise ValueError('expected manifest sha256 is required')
    # The snapshot root, every workdir ancestor and the manifest are checked
    # for symbolic links before anything is read through them.
    check_destination(output, directory=True)
    if not output.is_dir():
        raise ValueError('snapshot directory missing')
    manifest_path = output/MANIFEST
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ValueError('snapshot manifest missing or a symbolic link')
    manifest_bytes = manifest_path.read_bytes()
    if digest(manifest_bytes) != expected_manifest_sha256:
        raise ValueError('snapshot manifest does not match the pinned manifest hash')
    manifest = json.loads(manifest_bytes)
    if manifest.get('profile') != PROFILE:
        raise ValueError(f'snapshot manifest records profile {manifest.get("profile")!r}: {RETIRED_PROFILE}; '
                         f'recorded manifest sha256 {expected_manifest_sha256} is preserved, not verified')
    problems = []
    for name, expected in manifest['files'].items():
        path = output/name
        components = [output/Path(*Path(name).parts[:i+1]) for i in range(len(Path(name).parts))]
        if any(c.is_symlink() for c in components):
            problems.append(f'symlink: {name}')
        elif not path.is_file():
            problems.append(f'missing: {name}')
        elif digest(path.read_bytes()) != expected:
            problems.append(f'modified: {name}')
    present = {p.relative_to(output).as_posix() for p in output.rglob('*') if p.is_file() or p.is_symlink()}
    for directory in (p for p in output.rglob('*') if p.is_dir() and p.is_symlink()):
        problems.append(f'symlink directory: {directory.relative_to(output).as_posix()}')
    for name in sorted(present - set(manifest['files']) - {MANIFEST}):
        problems.append(f'unrecorded: {name}')
    qsf_name = manifest['qsf']
    if (output/qsf_name).is_file():
        qsf_lines = (output/qsf_name).read_text().splitlines()
        for instance, record in manifest['rom_images'].items():
            if qsf_lines.count(record['qsf_parameter_line']) != 1:
                problems.append(f'qsf parameter assignment for {instance} is not exactly once')
            others = [l for l in qsf_lines if l.startswith(f'set_parameter -name {record["parameter"]} ') and l != record['qsf_parameter_line']]
            if others:
                problems.append(f'conflicting parameter assignment for {record["parameter"]}')
            mif_name = f'{Path(qsf_name).parent.as_posix()}/{record["mif"]}'
            hex_name = f'boot/{record["hex"]}'
            if (output/mif_name).is_file() and (output/hex_name).is_file():
                try:
                    mif = rom_image.parse_mif_text((output/mif_name).read_text())
                    hexed = rom_image.parse_hex_text((output/hex_name).read_text(), record['data_width'], record['depth'])
                    if mif != hexed:
                        problems.append(f'mif differs from hex for {instance}')
                except rom_image.RomImageError as error:
                    problems.append(f'unreadable image for {instance}: {error}')
    if problems:
        raise ValueError('snapshot verification failed:\n' + '\n'.join(problems))
    return {'verified_files': len(manifest['files']), 'profile': manifest['profile'],
            'manifest_sha256': expected_manifest_sha256,
            'scope': 'pre-native snapshot identity only; vendor output directories are not covered'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--plan', action='store_true')
    action.add_argument('--stage', action='store_true')
    action.add_argument('--check-build', type=Path, help='offline qualification of a preserved exact build')
    action.add_argument('--build', action='store_true', help='fresh boot, stage, full compile and fail-closed audit')
    action.add_argument('--verify', type=Path, help='staged snapshot directory to compare with its recorded manifest')
    # `--profile cached` is accepted for the recorded evidence commands (native02); it names the
    # only profile. Any other value is an unsupported selector and is refused, never remapped.
    parser.add_argument('--profile', default=PROFILE, help=argparse.SUPPRESS)
    parser.add_argument('--boot', type=Path)
    parser.add_argument('--board', choices=sorted(BOARD_STAGING), default='de2_115',
                        help='board whose QSF and staging owner to stage (the only board, de2_115)')
    parser.add_argument('--quartus-root', type=Path, help='installed Quartus root; stages the explicit JTAG vendor library with its hash')
    parser.add_argument('--expected-manifest-sha256', help='required with --verify: the manifest hash pinned at stage time')
    parser.add_argument('--output', default='workdir/nand2linux/quartus')
    parser.add_argument('--expected-source-commit', help='require this clean exact source commit')
    parser.add_argument('--expected-build-sha256', help='required original compile.json pin for --check-build')
    parser.add_argument('--source-checkout', type=Path, help='--build source checkout; defaults to this checkout')
    parser.add_argument('--acceptance', type=Path, help='reviewed exact source/tool warning acceptance contract')
    parser.add_argument('--timeout-seconds', type=float, default=5400, help='full compile scheduling bound')
    for name in ('gcc', 'objcopy', 'dtc'):
        parser.add_argument('--' + name, type=Path, help='fresh boot producer tool override')
    args = parser.parse_args(argv)
    try:
        if args.profile != PROFILE:
            raise ValueError(f'--profile {args.profile}: {RETIRED_PROFILE}')
        if args.check_build:
            from n2l_quartus_build import check_build
            return check_build(args)
        if args.build:
            from n2l_quartus_build import build
            return build(args)
        if args.verify:
            print(json.dumps(verify_snapshot(args.verify, args.expected_manifest_sha256), indent=2))
            return 0
        if args.boot is None:
            raise ValueError('--boot is required for plan/stage')
        output = output_path(args.output)
        owner = validate_cached(args.boot, BOARD_STAGING[args.board])
        result = {'profile': PROFILE, 'output': str(output), 'qsf': owner['qsf'],
                  'input_sha256': {name: digest(data) for name, data in owner['_files'].items()},
                  'rom_images': {instance: {k: v for k, v in record.items()} for instance, (record, _) in owner['_rom'].items()},
                  'scheduled_commands': [['quartus_map', owner['project'], '--analysis_and_elaboration'],
                                         ['quartus_sh', '--flow', 'compile', owner['project']]]}
        if args.stage:
            result['staged'] = stage_cached(output, owner, args.quartus_root)
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, KeyError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
