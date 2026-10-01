#!/usr/bin/env python3
"""Pinned canonical Linux software preparation. See wiki/tools/n2l-linux/SPEC.md.

One canonical recipe (`sw/linux/buildroot`, pinned in `cfg/software.json`) is
selected by the tool itself; there is no profile selector (#102). No network or
large build is implicit. `plan`, `prepare-inputs`, `import-cache` and `build`
are separate actions. Every output belongs to this repo's workdir.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import signal
import stat
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
PROJECT = ROOT / 'src/nand2linux'
CONFIG = PROJECT / 'cfg/platform.json'           # platform facts (upstream pins, tools, load map)
RECIPE_CONFIG = PROJECT / 'cfg/software.json'    # canonical recipe pin and pinned download list
FIRMWARE_PATCHES = PROJECT / 'sw/firmware/patches'
RECIPE = PROJECT / 'sw/linux/buildroot'          # the one canonical Buildroot external tree (generic tree digest)
DEFAULT_OUTPUT = ROOT / 'workdir/nand2linux/software'
RETIRED_PROFILE = ('software profiles were retired by issue #102 (one canonical recipe); '
                   'the tool selects the canonical recipe itself and refuses any selector')


def config():
    """The canonical configuration: platform facts plus the canonical recipe pin and downloads.

    platform.json owns the platform facts (12.5 MHz SoC clock, 200 MHz ns16550 reference, upstream
    pins, tool versions, load map); software.json owns the recipe digest and the download list.
    """
    cfg = json.loads(CONFIG.read_text())
    recipe = json.loads(RECIPE_CONFIG.read_text())
    cfg['buildroot'] |= recipe['buildroot']
    cfg['opensbi'] |= recipe['opensbi']
    cfg['downloads'] = recipe['downloads']
    return cfg


def font_reference(source):
    values = re.findall(r'^\s*0x([0-9a-fA-F]{2}),', source.read_text(), flags=re.M)
    if len(values) != 4096:
        raise ValueError('kernel font source must contain exactly 4096 row bytes')
    return bytes(int(f'{int(value, 16):08b}'[::-1], 2) for value in values)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def tree_hash(path):
    h = hashlib.sha256()
    for f in sorted(p for p in path.rglob('*') if p.is_file()):
        h.update(f.relative_to(path).as_posix().encode() + b'\0' + f.read_bytes() + b'\0')
    return h.hexdigest()


def output_path(value):
    # Do not resolve away an existing symlink before checking its spelling.
    path = Path(os.path.abspath(value))
    if not path.is_relative_to(ROOT / 'workdir'):
        raise ValueError('output must be inside this worktree workdir/')
    check_destination(path, directory=True)
    return path


def check_destination(path, *, directory=False):
    """Read-only check of a concrete destination and every workdir ancestor."""
    boundary = ROOT / 'workdir'
    if not path.is_relative_to(boundary):
        raise ValueError(f'output outside workdir: {path}')
    for node in (path, *path.parents):
        if not node.is_relative_to(boundary):
            break
        if node.is_symlink():
            raise ValueError(f'output symlink: {node}')
        if node.exists():
            want_directory = node != path or directory
            if not (node.is_dir() if want_directory else node.is_file()):
                raise ValueError(f'output has wrong file type: {node}')


def check_scratch_trees(output, roots):
    """Visit every reachable directory once, including confined alias targets.

    A directory back-edge is safe once that directory's entries are checked.
    Unresolvable symlink loops and dangling aliases cannot be checked and fail.
    Resolve before inspection so an escaping target is never traversed.
    """
    pending = list(roots)
    visited = set()
    while pending:
        node = pending.pop()
        try:
            resolved = node.resolve(strict=True)
            if not resolved.is_relative_to(output):
                raise ValueError(f'output tree symlink escapes: {node}')
            mode = resolved.stat().st_mode
            if stat.S_ISDIR(mode):
                if resolved not in visited:
                    visited.add(resolved)
                    pending.extend(resolved.iterdir())
            elif not stat.S_ISREG(mode):
                raise ValueError(f'output has wrong file type: {node}')
        except (OSError, RuntimeError) as error:
            raise ValueError(f'output tree cannot be checked: {node}: {error}') from error


def check_pinned_source(output, kind, cfg):
    """Verify source entries as Git payloads, never as writable destinations.

    Only the fixed kind-source root has this contract. Mutable aliases into it
    still go through check_scratch_trees and receive no source-link exemption.
    """
    source = output / (kind + '-source')
    check_destination(source, directory=True)
    git_dir = source / '.git'
    check_destination(git_dir, directory=True)
    if not git_dir.is_dir():
        raise ValueError('output source requires a private Git directory')
    check_scratch_trees(output, [git_dir])
    pin = cfg[kind]['commit']
    if not re.fullmatch(r'[0-9a-f]{40}', pin):
        raise ValueError('output source requires an exact configured Git commit')
    git = ['git', '--no-replace-objects', '--no-optional-locks', '-C', str(source),
           '-c', 'core.fsmonitor=false']
    if (run(git + ['rev-parse', 'HEAD']).strip() != pin or
            run(git + ['rev-parse', '--show-toplevel']).strip() != str(source) or
            run(git + ['rev-parse', '--absolute-git-dir']).strip() != str(git_dir)):
        raise ValueError('output source repository or configured revision mismatch')
    entries = {}
    directories = {Path('.')}
    for record in run(git + ['ls-tree', '-rz', '--full-tree', pin]).split('\0'):
        if not record:
            continue
        metadata, name = record.split('\t', 1)
        mode, object_type, blob = metadata.split()
        relative = Path(name)
        if (mode not in ('100644', '100755', '120000') or object_type != 'blob' or
                relative.is_absolute() or '..' in relative.parts or '.git' in relative.parts):
            raise ValueError(f'output source unsupported tracked entry: {name}')
        entries[relative] = (mode, blob)
        directories.update(relative.parents)
    seen = set()
    pending = [source]
    while pending:
        directory = pending.pop()
        for node in directory.iterdir():
            if node == git_dir:
                continue
            relative = node.relative_to(source)
            mode = node.lstat().st_mode
            if stat.S_ISDIR(mode):
                if relative not in directories:
                    raise ValueError(f'output source unexpected directory: {relative}')
                pending.append(node)
                continue
            if relative not in entries:
                raise ValueError(f'output source untracked or ignored entry: {relative}')
            expected_mode, expected_blob = entries[relative]
            if stat.S_ISLNK(mode):
                actual_mode = '120000'
                data = os.fsencode(os.readlink(node))
            elif stat.S_ISREG(mode):
                actual_mode = '100755' if mode & 0o111 else '100644'
                data = node.read_bytes()
            else:
                raise ValueError(f'output source special file: {relative}')
            blob = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
            if actual_mode != expected_mode or blob != expected_blob:
                raise ValueError(f'output source tracked mode/blob mismatch: {relative}')
            seen.add(relative)
    if seen != entries.keys():
        raise ValueError('output source missing tracked entries')
    return {'commit': pin, 'entries': len(entries),
            'symlinks': sum(mode == '120000' for mode, _ in entries.values())}


def preflight_output(output, action, kind=None, cfg=None):
    """Validate all action-owned destinations before mkdir, copy or subprocess.

    Existing upstream build trees may have internal symlinks, but cannot route
    a subsequent upstream write outside this output. Concrete outputs reject
    symlinks even when they point inward. Concurrent tree mutation is unsupported.
    """
    output = output_path(output)
    dirs = []
    leaves = []
    if action in ('import-cache', 'build'):
        if kind not in ('opensbi', 'buildroot'):
            raise ValueError('invalid software kind')
        names = (['fw_jump.bin', 'fw_jump.elf', 'build.json'] if kind == 'opensbi'
                 else ['Image', 'vmlinux', 'rootfs.cpio', 'linux.config',
                       'buildroot.config', 'manifest.json', 'n2l-relay', 'n2l-hostd'])
        dirs.append(kind)
        leaves.extend(f'{kind}/{name}' for name in names)
        if kind == 'buildroot':
            leaves.extend('buildroot/'+name for name in
                          ('font_8x16.c', 'font-reference.bin', 'busybox.config'))
    if action == 'build':
        dirs.extend([kind+'-source', kind+'-build', 'downloads'])
        leaves.extend([kind+'-fetch.log', kind+'-build.log'])
        if kind == 'buildroot':
            dirs.extend(['buildroot-external', 'relay-source', 'hostd-source'])
            leaves.append('buildroot-configure.log')
            kernel = cfg['buildroot']['kernel']
            leaves.extend('buildroot-build/'+name for name in (
                '.config', 'images/Image', 'images/rootfs.cpio',
                f'build/linux-{kernel}/.config', f'build/linux-{kernel}/vmlinux'))
        else:
            dirs.append('opensbi-patched')
            leaves.append('opensbi-patch.log')
            leaves.extend('opensbi-build/platform/generic/firmware/fw_jump.'+suffix
                          for suffix in ('bin', 'elf'))
        # An already-populated scratch tree is delegated to the pinned builder.
        # Check existing links before that builder can follow them on a rerun.
        roots = []
        for name in (kind+'-build', 'downloads'):
            tree = output/name
            check_destination(tree, directory=True)
            if tree.exists():
                roots.append(tree)
        check_scratch_trees(output, roots)
    for name in dirs:
        check_destination(output/name, directory=True)
    for name in leaves:
        check_destination(output/name)
    if action in ('import-cache', 'build'):
        # Fail closed before any write: an output that already holds an action-owned artifact,
        # manifest, log or frozen recipe copy is never reused or deleted. Prepared source trees,
        # the download cache and an upstream scratch tree may pre-exist (they are inputs of build).
        owned = list(leaves) + (['buildroot-external', 'relay-source', 'hostd-source'] if action == 'build' and kind == 'buildroot' else (['opensbi-patched'] if action == 'build' and kind == 'opensbi' else []))
        present = [name for name in owned if (output/name).exists() or (output/name).is_symlink()]
        if present:
            raise ValueError(f'output already holds action-owned {present}: outputs are never reused or deleted; use a fresh --output')
    if action == 'build' and (output/(kind+'-source')).exists():
        if cfg is None:
            raise ValueError('output source validation requires configured upstream pin')
        check_pinned_source(output, kind, cfg)
    return output


def run(command, *, timeout=120, cwd=None, log=None):
    # Logs are created exclusively: an existing log is never truncated (fail closed at the write).
    stream = log.open('x') if log else None
    try:
        with subprocess.Popen(command, cwd=cwd, stdout=stream or subprocess.PIPE,
                              stderr=subprocess.STDOUT if stream else subprocess.PIPE,
                              text=True, start_new_session=True) as process:
            try:
                stdout, stderr = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
                raise
            if process.returncode:
                raise RuntimeError(f'command failed ({process.returncode}): {command}; {stderr or log}')
            if stderr:
                raise RuntimeError(f'command emitted diagnostics: {command}\n{stderr}')
            return stdout
    finally:
        if stream: stream.close()


def check_tool(executable, version):
    result = run([executable, '--version'], timeout=10)
    if version not in result.splitlines()[0]:
        raise ValueError(f'{executable}: required version {version}, got {result.splitlines()[0]}')
    return result.splitlines()[0]


def prepare_inputs(output, cfg, upstream_source, download_cache):
    """Copy verified upstream source inputs only; never invoke a compiler."""
    output = output_path(output)
    if output.exists():
        raise ValueError('input preparation requires a fresh output')
    source = Path(upstream_source).resolve(strict=True)
    cache = Path(download_cache).resolve(strict=True)
    pin = cfg['buildroot']['commit']
    if run(['git', '-C', str(source), 'rev-parse', 'HEAD']).strip() != pin:
        raise ValueError('upstream source revision mismatch')
    if run(['git', '--no-optional-locks', '-C', str(source), 'status', '--porcelain']).strip():
        raise ValueError('upstream source contains modifications')
    if tree_hash(RECIPE) != cfg['buildroot']['inputs_sha256']:
        raise ValueError('recipe pin mismatch')
    entries = []
    for relative in cfg['downloads']:
        path = Path(relative)
        if path.is_absolute() or len(path.parts) != 2 or '..' in path.parts:
            raise ValueError('invalid configured download path')
        package = path.parts[0]
        hash_path = 'linux/linux.hash' if package == 'linux' else f'package/{package}/{package}.hash'
        metadata = run(['git', '-C', str(source), 'show', f'{pin}:{hash_path}'])
        expected = []
        for line in metadata.splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[0] in ('sha256', 'sha512') and parts[2] == path.name:
                expected.append((parts[0], parts[1]))
        if not expected:
            raise ValueError(f'no pinned upstream hash for {relative}')
        artifact = cache/path
        if artifact.is_symlink() or not artifact.is_file():
            raise ValueError(f'missing regular upstream input: {relative}')
        data = artifact.read_bytes()
        if any(hashlib.new(algorithm, data).hexdigest() != value for algorithm, value in expected):
            raise ValueError(f'upstream archive hash mismatch: {relative}')
        entries.append({'path':relative, 'bytes':len(data),
                        'sha256':hashlib.sha256(data).hexdigest(), 'upstream_hashes':expected})
    output.mkdir(parents=True, exist_ok=False)
    private_source = output/'buildroot-source'
    run(['git', 'clone', '--local', '--no-hardlinks', '--no-checkout', str(source), str(private_source)],
        timeout=180, log=output/'source-clone.log')
    run(['git', '-C', str(private_source), 'checkout', '--detach', pin],
        timeout=60, log=output/'source-checkout.log')
    run(['git', '-C', str(private_source), 'remote', 'remove', 'origin'])
    for entry in entries:
        destination = output/'downloads'/entry['path']
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cache/entry['path'], destination)
        if sha(destination) != entry['sha256'] or destination.stat().st_size != entry['bytes']:
            raise ValueError(f'input changed during copy: {entry["path"]}')
    record = {'commit':pin, 'recipe_sha256':cfg['buildroot']['inputs_sha256'],
              'downloads':entries, 'network':False, 'compiled_outputs_imported':False}
    (output/'input-manifest.json').write_text(json.dumps(record, indent=2)+'\n')
    return record


def config_values(path):
    values = {}
    for line in path.read_text().splitlines():
        if line.startswith('# ') and line.endswith(' is not set'):
            values[line[2:-11]] = 'n'
        elif line.startswith(('CONFIG_', 'BR2_')) and '=' in line:
            key, value = line.split('=', 1)
            values[key] = value
    return values


def validate_configuration(recipe, resolved, extra=None):
    required = config_values(recipe) | (extra or {})
    actual = config_values(resolved)
    for key, value in required.items():
        if actual.get(key, 'n') != value:
            raise ValueError(f'cache configuration mismatch: {key}')


def validate_cache(kind, source, cfg):
    record = json.loads((source / ('manifest.json' if kind == 'buildroot' else 'build.json')).read_text())
    pin = cfg[kind]
    if record.get('commit') != pin['commit']:
        raise ValueError(f'{kind} commit mismatch')
    if kind == 'buildroot':
        external = RECIPE
        if tree_hash(external) != pin['inputs_sha256'] or record.get('inputs_sha256') != pin['inputs_sha256']:
            raise ValueError('Buildroot configuration identity mismatch')
        if record.get('kernel', {}).get('version') != pin['kernel'] or record.get('busybox') != pin['busybox']:
            raise ValueError('kernel/userspace version mismatch')
        files = {'image':'Image','vmlinux':'vmlinux','rootfs':'rootfs.cpio',
                 'linux_config':'linux.config','buildroot_config':'buildroot.config'}
        files |= {'font_source':'font_8x16.c', 'font_reference':'font-reference.bin',
                  'busybox_config':'busybox.config', 'relay':'n2l-relay', 'hostd':'n2l-hostd'}
    else:
        if (tree_hash(FIRMWARE_PATCHES) != pin['inputs_sha256'] or
                record.get('patches') != firmware_patch_identity() or
                not re.fullmatch(r'[0-9a-f]{64}', record.get('patched_source_sha256', ''))):
            raise ValueError('OpenSBI patch identity mismatch')
        wanted = {k:f'0x{cfg[v]:08x}' for k,v in [('FW_TEXT_START','firmware'),('FW_JUMP_ADDR','kernel'),('FW_JUMP_FDT_ADDR','dtb')]}
        if record.get('flags') != wanted:
            raise ValueError('OpenSBI link/load address mismatch')
        required = {'PLATFORM_RISCV_XLEN=32','PLATFORM_RISCV_ISA=rv32ima_zicsr_zifencei',
                    'PLATFORM_RISCV_ABI=ilp32','FW_PIC=n','FW_JUMP=y'}
        if not required <= set(record.get('make_variables', [])):
            raise ValueError('OpenSBI ISA/build flags mismatch')
        files = {'bin':'fw_jump.bin','elf':'fw_jump.elf'}
    for key,name in files.items():
        f=source/name; entry=record['artifacts'][key]
        if f.is_symlink() or sha(f) != entry['sha256'] or f.stat().st_size != entry['bytes']:
            raise ValueError(f'cache artifact mismatch: {name}')
    if kind == 'buildroot':
        validate_configuration(external/'configs/nand2linux_defconfig', source/'buildroot.config', {
            'BR2_LINUX_KERNEL_VERSION': json.dumps(pin['kernel']),
            'BR2_GCC_VERSION': '"13.4.0"', 'BR2_BINUTILS_VERSION': '"2.43.1"',
        })
        validate_configuration(external/'linux.config', source/'linux.config', {
            'CONFIG_MMU': 'y', 'CONFIG_RISCV_SBI': 'y',
            'CONFIG_RISCV_TIMER': 'y', 'CONFIG_SIFIVE_PLIC': 'y',
        })
        validate_configuration(external/'busybox.fragment', source/'busybox.config')
        if font_reference(source/'font_8x16.c') != (source/'font-reference.bin').read_bytes():
            raise ValueError('actual kernel font reference mismatch')
    return record, files


def import_cache(kind, source, output, cfg):
    output = preflight_output(output, 'import-cache', kind, cfg)
    source = Path(source).resolve()
    record, files = validate_cache(kind, source, cfg)
    destination = output/kind
    destination.mkdir(parents=True, exist_ok=True)
    # Source manifest paths are historical metadata, never executable inputs.
    for name in files.values():
        if source/name != destination/name:
            shutil.copyfile(source/name, destination/name)
    (destination/('manifest.json' if kind=='buildroot' else 'build.json')).write_text(json.dumps(record,indent=2)+'\n')
    return {'kind':kind,'commit':cfg[kind]['commit'],'artifacts':{name:sha(destination/name) for name in files.values()}}


def stage_relay_sources(output):
    """Copy the console relay's exact repository sources and generated headers for the
    n2l-relay Buildroot package (issue #160). The package compiles them with the console's
    fixed argv, so the shipped /usr/bin/n2l-relay equals the host-side relay build byte for
    byte. Returns the hash record written to relay-source/relay-sources.json."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from src.nand2linux.tools import n2l_console_relay as relay
    staged = output/'relay-source'
    if staged.exists() or staged.is_symlink():
        raise ValueError('preserve prior staged relay sources; use a fresh output')
    record = {'sources': {}, 'generated': {}, 'flags': list(relay.FLAGS)}
    for relative in relay.SOURCES + relay.HEADERS:
        source = ROOT/relative
        if source.is_symlink() or not source.is_file():
            raise ValueError(f'relay source is not a regular file: {relative}')
        destination = staged/relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        record['sources'][relative] = sha(destination)
    (staged/'headers').mkdir()
    for name, text in relay.generated_headers().items():
        (staged/'headers'/name).write_text(text)
        record['generated'][name] = hashlib.sha256(text.encode()).hexdigest()
    (staged/'relay-sources.json').write_text(json.dumps(record, indent=2)+'\n')
    return record


def stage_hostd_sources(output):
    """Copy the host drop daemon's exact repository sources for the n2l-hostd Buildroot
    package (issue #162; list and argv in n2l_hostd_build.py). Returns the hash record
    written to hostd-source/hostd-sources.json."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from src.nand2linux.tools import n2l_hostd_build as hostd
    staged = output/'hostd-source'
    if staged.exists() or staged.is_symlink():
        raise ValueError('preserve prior staged hostd sources; use a fresh output')
    record = {'sources': {}, 'flags': list(hostd.FLAGS)}
    for relative in hostd.SOURCES + hostd.HEADERS:
        source = ROOT/relative
        if source.is_symlink() or not source.is_file():
            raise ValueError(f'hostd source is not a regular file: {relative}')
        destination = staged/relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        record['sources'][relative] = sha(destination)
    (staged/'headers').mkdir()
    record['generated'] = {}
    for name, text in hostd.generated_headers().items():
        (staged/'headers'/name).write_text(text)
        record['generated'][name] = hashlib.sha256(text.encode()).hexdigest()
    (staged/'hostd-sources.json').write_text(json.dumps(record, indent=2)+'\n')
    return record


def firmware_patch_identity():
    paths = sorted(FIRMWARE_PATCHES.glob('*.patch'))
    if not paths or any(p.is_symlink() or not p.is_file() for p in paths):
        raise ValueError('firmware patches must be regular files')
    return {p.name: sha(p) for p in paths}


def stage_firmware(output, source, cfg):
    """Keep the pinned Git tree pristine; compile a fresh patched copy."""
    if tree_hash(FIRMWARE_PATCHES) != cfg['opensbi']['inputs_sha256']:
        raise ValueError('OpenSBI patch pin changed')
    identity = firmware_patch_identity()
    staged = output/'opensbi-patched'
    if staged.exists() or staged.is_symlink():
        raise ValueError('preserve prior patched firmware source; use a fresh output')
    shutil.copytree(source, staged, ignore=shutil.ignore_patterns('.git'))
    # One ordered patch series; patch rejects offsets/fuzz via --fuzz=0 and the
    # pristine source hash checks above establish exact expected input bytes.
    logs = []
    for name in identity:
        logs.append(run(['patch', '--batch', '--fuzz=0', '-p1', '-i',
                         str(FIRMWARE_PATCHES/name)], cwd=staged))
    with (output/'opensbi-patch.log').open('x') as stream:
        stream.write(''.join(logs))
    if identity != firmware_patch_identity():
        raise ValueError('firmware patch changed during staging')
    return staged, identity


def build(kind, output, cfg, jobs, seconds, gcc, offline=False):
    if not 1 <= jobs <= 2:
        raise ValueError('build jobs must be 1 or 2')
    output = preflight_output(output, 'build', kind, cfg)
    output.mkdir(parents=True, exist_ok=True)
    pin=cfg[kind]; source=output/(kind+'-source'); target=output/(kind+'-build')
    if not source.exists():
        if offline:
            raise ValueError('offline build requires prepared pinned source inputs')
        run(['git','clone','--depth','1','--branch',pin['tag'],pin['url'],str(source)],
            timeout=180,log=output/(kind+'-fetch.log'))
    if run(['git','-C',str(source),'rev-parse','HEAD']).strip()!=pin['commit']:
        raise ValueError('upstream source revision mismatch')
    if run(['git','-C',str(source),'status','--porcelain']).strip():
        raise ValueError('upstream source contains modifications')
    check_pinned_source(output, kind, cfg)
    if kind=='buildroot':
        external = RECIPE
        if tree_hash(external)!=pin['inputs_sha256']:
            raise ValueError('Buildroot input pin changed')
        if not offline:
            raise ValueError('the build requires explicit offline source preparation')
        if any(not part or any(c.isspace() for c in part) or part.startswith('/mnt/')
               for part in os.environ.get('PATH', '').split(os.pathsep)):
            raise ValueError('the build requires an explicit Linux-only PATH without whitespace')
        if not shutil.which('cpio'):
            raise ValueError('cpio must be available on the explicit build PATH')
        for name in ('buildroot-configure.log', 'buildroot-build.log'):
            if (output/name).exists():
                raise ValueError('preserve prior run logs; use a fresh output')
        frozen = output/'buildroot-external'
        if frozen.exists():
            raise ValueError('frozen external recipe already exists')
        for path in external.rglob('*'):
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise ValueError(f'unsupported recipe path: {path}')
        shutil.copytree(external, frozen)
        if tree_hash(frozen) != pin['inputs_sha256']:
            raise ValueError('frozen recipe identity mismatch')
        external = frozen
        relay_record = stage_relay_sources(output)
        hostd_record = stage_hostd_sources(output)
        common=['make','-C',str(source),f'O={target}',f'BR2_EXTERNAL={external}',
                f'BR2_DL_DIR={output / "downloads"}',f'BR2_JLEVEL={jobs}',
                f'N2L_RELAY_SOURCE={output / "relay-source"}',
                f'N2L_HOSTD_SOURCE={output / "hostd-source"}']
        if offline:
            common += ['BR2_PRIMARY_SITE_ONLY=y', 'BR2_PRIMARY_SITE=file:///nonexistent',
                       'BR2_WGET=/bin/false', 'BR2_GIT=/bin/false', 'BR2_SVN=/bin/false',
                       'BR2_HG=/bin/false', 'BR2_BZR=/bin/false', 'BR2_CVS=/bin/false']
        run(common+['nand2linux_defconfig'],log=output/'buildroot-configure.log')
        run(common,timeout=seconds,log=output/'buildroot-build.log')
        dest=output/kind;dest.mkdir(exist_ok=True)
        paths={'image':('images/Image','Image'),'vmlinux':(f'build/linux-{pin["kernel"]}/vmlinux','vmlinux'),
               'rootfs':('images/rootfs.cpio','rootfs.cpio'),'linux_config':(f'build/linux-{pin["kernel"]}/.config','linux.config'),
               'buildroot_config':('.config','buildroot.config'),
               'relay':('target/usr/bin/n2l-relay','n2l-relay'),
               'hostd':('target/usr/bin/n2l-hostd','n2l-hostd')}
        font_src = target/f'build/linux-{pin["kernel"]}/lib/fonts/font_8x16.c'
        (dest/'font-reference.bin').write_bytes(font_reference(font_src))
        paths |= {'font_source':(f'build/linux-{pin["kernel"]}/lib/fonts/font_8x16.c', 'font_8x16.c'),
                  'busybox_config':(f'build/busybox-{pin["busybox"]}/.config', 'busybox.config')}
        record={'commit':pin['commit'],
                'inputs_sha256':tree_hash(external),
                'kernel':{'version':pin['kernel']},'busybox':pin['busybox'],'artifacts':{},
                'relay_sources':relay_record, 'hostd_sources':hostd_record}
        record['artifacts']['font_reference'] = {'bytes':4096, 'sha256':sha(dest/'font-reference.bin')}
        filename='manifest.json'
    else:
        source, patches = stage_firmware(output, source, cfg)
        check_tool(gcc,cfg['tools']['gcc'])
        prefix=str(Path(shutil.which(gcc)).resolve())[:-3]
        flags={k:f'0x{cfg[v]:08x}' for k,v in [('FW_TEXT_START','firmware'),('FW_JUMP_ADDR','kernel'),('FW_JUMP_FDT_ADDR','dtb')]}
        variables=['PLATFORM=generic','PLATFORM_RISCV_XLEN=32','PLATFORM_RISCV_ISA=rv32ima_zicsr_zifencei',
                   'PLATFORM_RISCV_ABI=ilp32','FW_PIC=n','FW_JUMP=y','FW_PAYLOAD=n','FW_DYNAMIC=n']
        variables += [f'{k}={v}' for k,v in flags.items()] + [f'CROSS_COMPILE={prefix}']
        run(['make','-C',str(source),f'-j{jobs}',f'O={target}']+variables,timeout=seconds,log=output/'opensbi-build.log')
        dest=output/kind;dest.mkdir(exist_ok=True)
        paths={k:(f'platform/generic/firmware/fw_jump.{k}',f'fw_jump.{k}') for k in ('bin','elf')}
        record={'commit':pin['commit'],'flags':flags,'make_variables':variables,
                'patches':patches, 'patched_source_sha256':tree_hash(source), 'artifacts':{}}
        filename='build.json'
    for key,(relative,name) in paths.items():
        shutil.copyfile(target/relative,dest/name)
        record['artifacts'][key]={'bytes':(dest/name).stat().st_size,'sha256':sha(dest/name)}
    record.update(license=pin['license'],repo=pin['url'],tag=pin['tag'],jobs=jobs)
    (dest/filename).write_text(json.dumps(record,indent=2)+'\n')
    validate_cache(kind,dest,cfg)
    return record


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['plan','prepare-inputs','import-cache','build'])
    p.add_argument('--kind',choices=['opensbi','buildroot'])
    # Retired selector (#102): any value is refused explicitly, never remapped onto the canonical recipe.
    p.add_argument('--profile', help=argparse.SUPPRESS)
    p.add_argument('--offline', action='store_true')
    p.add_argument('--upstream-source', type=Path)
    p.add_argument('--download-cache', type=Path)
    p.add_argument('--source',type=Path)
    p.add_argument('--output',type=Path,default=DEFAULT_OUTPUT)
    p.add_argument('--jobs',type=int,default=2)
    p.add_argument('--timeout-seconds',type=int,default=7200)
    p.add_argument('--gcc',default='riscv64-unknown-elf-gcc')
    p.add_argument('--dtc',default='dtc')
    a=p.parse_args()
    try:
        if a.profile is not None:
            raise ValueError(f'--profile {a.profile}: {RETIRED_PROFILE}')
        cfg=config()
        # The default output is repo-derived and under workdir/; existing or unsafe destinations are
        # still refused by the unchanged action preflights (fresh-only preparation, no log or frozen-copy reuse).
        if a.action=='plan': result={'pins':cfg,'output':str(a.output),'jobs':a.jobs,'timeout_seconds':a.timeout_seconds,'network':'disabled' if a.offline else 'only explicit build action','external_inputs_sha256':tree_hash(RECIPE)}
        else:
            output=output_path(a.output)
            if a.action in ('build','import-cache') and not a.kind: raise ValueError('--kind required')
            if a.action=='prepare-inputs':
                if not a.upstream_source or not a.download_cache:
                    raise ValueError('--upstream-source and --download-cache required')
                result=prepare_inputs(output,cfg,a.upstream_source,a.download_cache)
            elif a.action=='import-cache':
                if not a.source: raise ValueError('--source required')
                result=import_cache(a.kind,a.source,output,cfg)
            else:result=build(a.kind,output,cfg,a.jobs,a.timeout_seconds,a.gcc,a.offline)
        print(json.dumps(result,indent=2));return 0
    except (OSError,ValueError,KeyError,RuntimeError,subprocess.SubprocessError) as e:
        print(f'error: {e}',file=sys.stderr);return 1


if __name__=='__main__':
    raise SystemExit(main())
