"""Audited n2l performance dependencies, not a general build-cache framework.

The list is owned by perf/HAS.md. A changed owner invalidates old evidence;
new runtime dependencies must be added here in the same change. Receipt data
never chooses which source paths the validator examines.
"""
from __future__ import annotations

import ast
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = 'n2l-perf-measurement/2'
REGISTRY = 'src/nand2linux/cfg/targets.json'
# Explicit non-HDL runtime closure (including child processes and encoders).
RUNTIME = (
    'src/nand2linux/tools/n2l_perf.py',
    'src/nand2linux/tools/n2l_perf_identity.py',
    'src/nand2linux/tools/n2l_perf_job.py',
    'src/nand2linux/tools/n2l_perf_report.py',
    'src/nand2linux/tools/n2l_perf_history.py',
    'src/nand2linux/tools/n2l_perf_trace.py',
    # Supported counter-consumer callers and their explicitly selected DV jobs.
    # Their entrypoints must be admitted, not masked as an external __main__.
    'src/nand2linux/tools/n2l_donut_check.py',
    'src/nand2linux/tools/n2l_counter_integration.py',
    'src/nand2linux/dv/pmon/test_donut_linux.py',
    'src/nand2linux/dv/pmon/test_counter_integration.py',
    'src/nand2linux/dv/pmon/counter_access.c',
    'src/nand2linux/dv/performance/test_perf_linux.py',
    'src/nand2linux/dv/performance/perf_snapshot.py',
    'src/nand2linux/dv/platform/linux_driver.py',
    'src/nand2linux/dv/platform/shell_image.py',
    'src/nand2linux/dv/platform/shell_oracle.py',
    'src/nand2doom/dv/core/rv32im_model.py',
    'src/nand2doom/dv/core/rv32i_smoke_model.py',
    'tools/build/build.py', 'tools/build/cocotb_driver.py',
    'tools/build/run_history.py', 'tools/build/requirements-dv.txt',
    'cfg/host.json', 'src/nand2linux/cfg/perf.json',
    'src/nand2linux/cfg/shell_image.json', REGISTRY,
)
INCLUDE = re.compile(r'^\s*`include\s+"([^"\n]+)"\s*(?://.*)?$', re.MULTILINE)
ENVIRONMENT = ('CC', 'CXX', 'CFLAGS', 'CXXFLAGS', 'CPPFLAGS', 'LDFLAGS',
               'MAKEFLAGS', 'VERILATOR_ROOT', 'PYTHONPATH', 'LD_LIBRARY_PATH',
               'CPATH', 'LIBRARY_PATH', 'CCACHE_DISABLE', 'SCCACHE_DISABLE')
WORK_KEYS = ('image', 'workload', 'tier', 'windows', 'phase_table', 'seed', 'profile')
EXTERNAL_ROOTS = {'cocotb', 'cocotb_tools', 'find_libpython', 'jsonschema',
                  'referencing', 'attrs', 'attr', 'jsonschema_specifications', 'rpds', 'packaging'}
# The builder is imported after the CLI prepends this audited directory.
LOCAL_IMPORT_ROOTS = ('tools/build',)
UNSUPPORTED_ENV = {'LIBPYTHON_LOC', 'SIM_CMD_PREFIX', 'SIM_CMD_SUFFIX', 'WAVES', 'GUI',
                   'PYTHONHOME', 'PYTHONSTARTUP', 'LD_PRELOAD', 'COVERAGE', 'COVERAGE_RCFILE', 'GLIBC_TUNABLES'}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def file_digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _path(name):
    if (not isinstance(name, str) or not name or PurePosixPath(name).is_absolute()
            or any(p in ('', '.', '..') for p in name.split('/')) or '\\' in name):
        raise ValueError(f'unsupported dependency path: {name!r}')
    return name


def source_identity(profile, *, revision=None, root=ROOT):
    """Reconstruct mandatory source closure from authoritative source/config."""
    root = Path(root)
    listing = subprocess.run(['git', 'ls-tree', '-r', '-z', revision or 'HEAD'], cwd=root,
                             capture_output=True, check=True).stdout
    tracked = {}
    for entry in listing.split(b'\0'):
        if entry:
            metadata, path = entry.split(b'\t', 1)
            tracked[path.decode()] = metadata.decode().split()[0]
    def read(name):
        _path(name)
        if revision is not None:
            if tracked.get(name) not in ('100644', '100755'):
                raise ValueError(f'missing or non-regular measured dependency: {name}')
            result = subprocess.run(['git', 'show', f'{revision}:{name}'], cwd=root,
                                    capture_output=True, check=False)
            if result.returncode:
                raise ValueError(f'missing measured dependency: {name}')
            return result.stdout
        path = root / name
        if (not path.is_file() or any(p.is_symlink() for p in (path, *path.parents))
                or not path.resolve().is_relative_to(root.resolve())):
            raise ValueError(f'missing dependency: {name}')
        return path.read_bytes()
    config = json.loads(read('src/nand2linux/cfg/perf.json'))
    target = config['profiles'][profile]['target']
    registry = json.loads(read(REGISTRY))
    spec = registry['targets'][target]
    if registry.get('schema_version') != 2 or spec.get('kind') != 'cocotb':
        raise ValueError('unsupported performance target registry')
    if spec.get('runtime_inputs'):
        raise ValueError('unsupported performance runtime_inputs')
    pending = set(RUNTIME) | set(spec['sources'])
    if spec.get('test_module'):
        pending.add(_path(spec['test_module'].replace('.', '/') + '.py'))
    # Software changes invalidate the pinned-image evidence until remeasured.
    pending.update(p for p in tracked if p.startswith('src/nand2linux/sw/'))
    def exists(name):
        return name in tracked if revision is not None else (root / name).is_file()

    def module_paths(module, here=''):
        stem = module.replace('.', '/')
        found = set()
        for prefix in ('', here + '/' if here else '', *(p + '/' for p in LOCAL_IMPORT_ROOTS)):
            found.update(p for p in (prefix + stem + '.py', prefix + stem + '/__init__.py')
                         if exists(p))
        return found

    def admitted_import(module, found, owner):
        if (not found and module.split('.')[0] not in sys.stdlib_module_names
                and module.split('.')[0] not in EXTERNAL_ROOTS):
            raise ValueError(f'unqualified external Python dependency in {owner}: {module}')
        return found

    contents = {}
    while pending:
        name = pending.pop()
        if name in contents:
            continue
        raw = read(name)
        contents[name] = hashlib.sha256(raw).hexdigest()
        # Importable initializers can themselves import more local dependencies.
        for parent in PurePosixPath(name).parents:
            initializer = str(parent / '__init__.py')
            if str(parent) != '.' and exists(initializer):
                pending.add(initializer)
        if name.endswith(('.sv', '.v', '.vh', '.svh')):
            text = re.sub(r'/\*.*?\*/|//[^\n]*', '', raw.decode(), flags=re.DOTALL)
            includes = INCLUDE.findall(text)
            if len(includes) != len(re.findall(r'`include\b', text)):
                raise ValueError(f'unsupported nonliteral include: {name}')
            pending.update(_path(p) for p in includes)
        if name.endswith('.py'):
            here = str(PurePosixPath(name).parent)
            try:
                tree = ast.parse(raw, filename=name)
            except SyntaxError as error:
                raise ValueError(f'invalid Python dependency: {name}') from error
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        pending.update(admitted_import(alias.name, module_paths(alias.name, here), name))
                elif isinstance(node, ast.ImportFrom):
                    base = PurePosixPath(here)
                    for _ in range(max(node.level - 1, 0)):
                        base = base.parent
                    module = node.module or ''
                    if node.level:
                        stem = str(base / module.replace('.', '/')).rstrip('/')
                        candidates = [stem + '.py', stem + '/__init__.py']
                        candidates += [stem + '/' + a.name + suffix for a in node.names
                                       for suffix in ('.py', '/__init__.py')]
                        found = {p for p in candidates if exists(p)}
                        if not found:
                            raise ValueError(f'unresolved relative dependency in {name}: {module}')
                        pending.update(found)
                    else:
                        found = module_paths(module, here)
                        for alias in node.names:
                            found.update(module_paths(module + '.' + alias.name, here))
                        pending.update(admitted_import(module, found, name))
                elif isinstance(node, ast.Call):
                    function = node.func
                    called = function.id if isinstance(function, ast.Name) else (
                        function.attr if isinstance(function, ast.Attribute) else '')
                    if called in ('__import__', 'import_module', 'spec_from_file_location', 'exec', 'eval'):
                        raise ValueError(f'unsupported dynamic Python dependency in {name}: {called}')
    return {'target': target, 'sha256': digest(contents), 'files': contents}


def distribution_identity(*, source_files=(), distributions=None, modules=None, stdlib=None):
    """Bind installed dependency closure and reject undeclared loaded paths."""
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name
    import sysconfig
    distributions = list(importlib.metadata.distributions() if distributions is None else distributions)
    modules = dict(sys.modules if modules is None else modules)
    stdlib = Path(stdlib or sysconfig.get_path('stdlib')).resolve()
    source_paths = {(ROOT / name).resolve() for name in source_files}
    by_name = {}
    for distribution in distributions:
        name = canonicalize_name(distribution.metadata['Name'])
        by_name.setdefault(name, []).append(distribution)
    inventories = {}
    def inventory(distribution):
        key = id(distribution)
        if key not in inventories:
            if not distribution.files:
                raise ValueError('installed distribution has no file inventory')
            inventories[key] = {Path(distribution.locate_file(p)).resolve(): str(p)
                                for p in distribution.files}
        return inventories[key]
    selected = {}
    # Bind every already-loaded external module, including eagerly loaded
    # optional JSON-schema format handlers, to actual distribution bytes.
    for name, module in modules.items():
        filename = getattr(module, '__file__', None)
        if not filename or filename.startswith('<'):
            continue
        path = Path(filename).resolve()
        if path in source_paths:
            continue
        if path.is_relative_to(stdlib) and not {'site-packages', 'dist-packages'}.intersection(path.parts):
            continue
        matches = [d for d in distributions if path in inventory(d)]
        if len(matches) != 1:
            raise ValueError(f'unqualified loaded Python module path: {name}: {path}')
        distribution = matches[0]
        key = canonicalize_name(distribution.metadata['Name'])
        if key in selected and selected[key] is not distribution:
            raise ValueError(f'mixed installed distributions: {key}')
        selected[key] = distribution
    pending = {'cocotb', 'find-libpython', 'jsonschema', 'packaging'} | set(selected)
    result = {}
    while pending:
        name = pending.pop()
        if name in result:
            continue
        distribution = selected.get(name)
        if distribution is None:
            candidates = by_name.get(name, [])
            if not candidates:
                raise ValueError(f'missing runtime distribution: {name}')
            # importlib metadata order is the interpreter's installed search order.
            distribution = candidates[0]
            selected[name] = distribution
        files = {}
        for path, relative in inventory(distribution).items():
            if not path.is_file():
                raise ValueError(f'missing installed runtime file: {path}')
            files[relative] = file_digest(path)
        result[name] = {'version': distribution.version, 'sha256': digest(files), 'files': files}
        for specification in distribution.requires or ():
            dependency = Requirement(specification)
            if dependency.marker is not None and not dependency.marker.evaluate({'extra': ''}):
                continue
            child = canonicalize_name(dependency.name)
            installed = selected.get(child) or next(iter(by_name.get(child, ())), None)
            if installed is None or installed.version not in dependency.specifier:
                raise ValueError(f'unsatisfied runtime dependency: {name}: {specification}')
            selected[child] = installed
            pending.add(child)
    return result


def host_runtime_identity():
    """Coarse same-host guard; the unchanged system runtime remains trusted."""
    return {'hostname': platform.node(), 'system': platform.system(),
            'release': platform.release(), 'version': platform.version(),
            'machine': platform.machine(), 'libc': platform.libc_ver()}


def tool_identity(*, source_files=()):
    """Actual compiler/runtime tools and installed cocotb bytes, plus options."""
    overrides = [k for k in os.environ if k in UNSUPPORTED_ENV or k.startswith(('COCOTB_', 'GPI_', 'PYGPI_', 'LD_', 'DYLD_'))]
    if overrides:
        raise ValueError('unsupported performance execution override: ' + ', '.join(sorted(overrides)))
    tools = {}
    requested = {'python': sys.executable, 'verilator': os.environ.get('VERILATOR', 'verilator'),
                 'make': 'make', 'c++': os.environ.get('CXX', 'g++')}
    for name, command in requested.items():
        found = shutil.which(command)
        if not found:
            raise ValueError(f'missing performance tool: {command}')
        path = Path(found).resolve()
        tools[name] = {'path': str(path), 'sha256': file_digest(path)}
    binary = Path(tools['verilator']['path']).with_name('verilator_bin')
    if not binary.is_file():
        raise ValueError(f'missing Verilator compiler: {binary}')
    tools['verilator_bin'] = {'path': str(binary), 'sha256': file_digest(binary)}
    prefix = Path(os.environ.get('VERILATOR_ROOT') or binary.parent.parent / 'share/verilator')
    include = prefix / 'include'
    if not include.is_dir():
        raise ValueError(f'missing Verilator runtime include tree: {include}')
    tools['verilator_runtime'] = digest({str(p.relative_to(include)): file_digest(p)
                                          for p in sorted(include.rglob('*')) if p.is_file()})
    import find_libpython
    import cocotb
    import cocotb_tools.runner
    import jsonschema
    library = find_libpython.find_libpython()
    if not library or not Path(library).is_file():
        raise ValueError('cannot resolve actual cocotb libpython runtime')
    tools['libpython'] = {'path': str(Path(library).resolve()), 'sha256': file_digest(library)}
    tools['distributions'] = distribution_identity(source_files=source_files)
    return {'tools': tools, 'environment': {k: os.environ.get(k) for k in ENVIRONMENT},
            'host_runtime': host_runtime_identity()}


def input_identity(paths):
    """Names supplied by the run planner, never a receipt-provided allowlist."""
    return {name: file_digest(path) for name, path in sorted(paths.items())}


def record_work_digest(identity):
    """Compact independently recheckable committed work identity."""
    return digest({k: identity[k] for k in ('phase_table', 'seed', 'profile', 'tier')} | {
        'image': identity['image']['memory_sha256'], 'workload': identity['workload_sha256'],
        'windows': identity['measurement']['windows_sha256']})


def work_digest(identity):
    if any(key not in identity for key in WORK_KEYS):
        raise ValueError('incomplete measured-work identity')
    compact = dict(identity, workload_sha256=identity['workload']['sha256'],
                   measurement={'windows_sha256': digest(identity['windows'])})
    return record_work_digest(compact)
