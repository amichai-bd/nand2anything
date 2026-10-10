#!/usr/bin/env python3
"""Select and run the fast, offline CI checks and Python suites for a change.

Suites are the `python:` unittest entries that tools/build/regress.py discovers
and loads with cfg/regression.json, at any level or none. cfg/ci.json declares the static checks, exclusions and
ordered path rules; a static `ast` import graph maps changed Python modules to
the suites that import them.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/build'))
import regress  # noqa: E402

CONFIG = 'cfg/ci.json'
EMPTY_TREE = '4b825dc642cb6eb9a060e54bf8d69288fbee4904'
GRAPH_ROOTS = ('src/', 'tools/')
STDLIB = frozenset(sys.stdlib_module_names)


def glob_regex(pattern: str):
    """`**/` spans directories, `*` stays within one path component."""
    out, i = '', 0
    while i < len(pattern):
        if pattern.startswith('**/', i):
            out, i = out + '(?:.*/)?', i + 3
        elif pattern.startswith('**', i):
            out, i = out + '.*', i + 2
        elif pattern[i] == '*':
            out, i = out + '[^/]*', i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + r'\Z')


def load_config(root: Path = ROOT):
    config = json.loads((root / CONFIG).read_text())
    if config.get('schema_version') != 1:
        raise ValueError(f'{CONFIG}: unsupported schema')
    for rule in config['rules']:
        rule['patterns'] = [glob_regex(g) for g in rule['globs']]
        for token in rule['select']:
            if not re.fullmatch(r'all|imports|area:\w+|suite:python:\S+|check:\S+', token):
                raise ValueError(f'{CONFIG}: unknown selection {token!r}')
    config['self_patterns'] = [glob_regex(g) for g in config['self']]
    return config


def candidates(entries, config):
    """Every discovered python unittest entry, at any level or none, minus exclusions."""
    pool = {e.id: e for e in entries if e.id.startswith('python:')}
    stale = sorted(k for k in config['excluded'] if k.startswith('python:') and k not in pool)
    if stale:
        raise ValueError('CI exclusion names no python entry: ' + ', '.join(stale))
    return {k: e for k, e in sorted(pool.items()) if k not in config['excluded']}


def area_root(directory):
    """`src/<project>/` or `tools/<tool>/`: where a bare file name resolves first."""
    parts = directory.split('/')
    return '/'.join(parts[:2]) + '/' if len(parts) >= 2 else directory + '/'


class ImportGraph:
    """Static repository import edges between tracked Python files."""

    def __init__(self, files, read):
        self.files = set(files)
        self.text = {f: read(f) for f in files}
        self.by_stem = {}
        for f in sorted(files):
            self.by_stem.setdefault(Path(f).stem if Path(f).name != '__init__.py' else Path(f).parent.name, []).append(f)
        self._closure_text = {}
        self.by_name = {}
        for f in sorted(files):
            self.by_name.setdefault(Path(f).name, []).append(f)
        self.edges = {f: self._imports(f) for f in files}

    def merge(self, other):
        """Union of edges; a file's reference text covers both versions."""
        for path in other.files:
            self.edges[path] = self.edges.get(path, set()) | other.edges[path]
            if path not in self.text:
                self.text[path] = other.text[path]
            elif other.text[path] != self.text[path]:
                self.text[path] += '\n' + other.text[path]
        self.files |= other.files
        self._closure_text = {}

    def _module(self, dotted, base):
        """Repository files a dotted name can denote, from the root, `base`, or by stem."""
        parts = dotted.split('.')
        hits = set()
        for prefix in ('', base + '/' if base else ''):
            stem = prefix + '/'.join(parts)
            hits |= {p for p in (stem + '.py', stem + '/__init__.py') if p in self.files}
        if not hits and len(parts) == 1 and parts[0] not in STDLIB:
            # A bare import resolves through sys.path entries the module or test inserts.
            same = [f for f in self.by_stem.get(parts[0], ()) if str(Path(f).parent) == base]
            hits |= set(same or self.by_stem.get(parts[0], ()))
        return hits

    def _imports(self, path):
        try:
            tree = ast.parse(self.text[path])
        except SyntaxError:
            return set()
        here = str(Path(path).parent)
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    found |= self._module(alias.name, here)
            elif isinstance(node, ast.ImportFrom):
                base = here
                for _ in range(max(node.level - 1, 0)):
                    base = str(Path(base).parent)
                if node.level:
                    prefix = (node.module or '').replace('.', '/')
                    target = f'{base}/{prefix}'.rstrip('/')
                    names = [f'{target}.py', f'{target}/__init__.py']
                    names += [f'{target}/{a.name}.py' for a in node.names]
                    found |= {n for n in names if n in self.files}
                elif node.module:
                    found |= self._module(node.module, here)
                    for alias in node.names:
                        found |= self._module(f'{node.module}.{alias.name}', here) - {None}
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                found |= self._path_literal(node.value, here)
        found.discard(path)
        return found

    def _path_literal(self, text, here):
        """Files a `.py` string literal can name: modules loaded by path through
        spec_from_file_location, runpy or a subprocess, often as `HERE / "x.py"`."""
        text = text.strip().lstrip('./') if text.startswith('./') else text.strip()
        if not text.endswith('.py') or any(c in text for c in ' *\n') or text.endswith('__init__.py'):
            return set()
        exact = {p for p in (text, os.path.normpath(f'{here}/{text}')) if p in self.files}
        if exact:
            return exact
        suffix = [f for f in self.by_name.get(Path(text).name, ()) if f.endswith('/' + text)]
        local = [f for f in suffix if f.startswith(area_root(here))]
        return set(local or suffix)

    def chain(self, start, target):
        """Shortest import chain start -> ... -> target, or None."""
        previous, frontier = {start: None}, [start]
        while frontier:
            following = []
            for node in frontier:
                if node == target:
                    path = []
                    while node:
                        path.append(node)
                        node = previous[node]
                    return path[::-1]
                for nxt in sorted(self.edges.get(node, ())):
                    if nxt not in previous:
                        previous[nxt] = node
                        following.append(nxt)
            frontier = following
        return None

    def closure_text(self, start):
        if start not in self._closure_text:
            self._closure_text[start] = '\n'.join(self.text.get(f, '') for f in sorted(self.closure(start)))
        return self._closure_text[start]

    def closure(self, start):
        seen, stack = {start}, [start]
        while stack:
            for nxt in self.edges.get(stack.pop(), ()):
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        return seen


def tracked_files(root: Path = ROOT):
    result = subprocess.run(['git', 'ls-files', '-z'], cwd=root, check=True, capture_output=True)
    return [p for p in result.stdout.decode().split('\0') if p]


def graph_file(path):
    return path.endswith('.py') and path.startswith(GRAPH_ROOTS)


def tree_texts(rev, root: Path = ROOT):
    """Python sources of a committed tree, read in one `git cat-file --batch` pass."""
    listing = subprocess.run(['git', 'ls-tree', '-r', '-z', '--name-only', rev], cwd=root,
                             check=True, capture_output=True).stdout.decode().split('\0')
    files = [f for f in listing if f and graph_file(f)]
    batch = subprocess.run(['git', 'cat-file', '--batch'], cwd=root, check=True, capture_output=True,
                           input=''.join(f'{rev}:{f}\n' for f in files).encode()).stdout
    texts, at = {}, 0
    for path in files:
        header_end = batch.index(b'\n', at)
        header = batch[at:header_end].split()
        if header[-1] == b'missing':
            raise ValueError(f'{rev}:{path} missing')
        size = int(header[2])
        texts[path] = batch[header_end + 1:header_end + 1 + size].decode(errors='replace')
        at = header_end + 2 + size
    return texts


def build_graph(root: Path = ROOT, base=None):
    """Import graph of the checkout, united with the graph of the `base` tree, so a
    module deleted or renamed by the change keeps the importers it had at base."""
    files = [f for f in tracked_files(root) if graph_file(f) and (root / f).is_file()]
    graph = ImportGraph(files, lambda f: (root / f).read_text(errors='replace'))
    if base is not None:
        texts = tree_texts(base, root)
        graph.merge(ImportGraph(list(texts), texts.__getitem__))
    return graph


def merge_base(base, head, root: Path = ROOT):
    return subprocess.run(['git', 'merge-base', base, head], cwd=root, check=True,
                          capture_output=True, text=True).stdout.strip()


def changed_paths(base: str, head: str, root: Path = ROOT) -> list[str]:
    # Three-dot: the change since the merge base, so a moved base adds nothing.
    result = subprocess.run(['git', 'diff', '--name-only', '--no-renames', f'{base}...{head}'],
                            cwd=root, check=True, capture_output=True, text=True)
    return sorted(line for line in result.stdout.splitlines() if line)


class Selection:
    def __init__(self):
        self.reasons = {}  # item -> first reason

    def add(self, item, reason):
        self.reasons.setdefault(item, reason)


def select(paths, config, pool, graph, everything=None):
    """Return a Selection of `check:` and `python:` items with one reason each."""
    chosen = Selection()
    for token in config['always']:
        chosen.add(token, 'always')
    full = everything
    for path in paths:
        if any(p.match(path) for p in config['self_patterns']):
            full = full or f'{path}: CI-self change'
            continue
        rule = next((r for r in config['rules'] if any(p.match(path) for p in r['patterns'])), None)
        if rule is None:
            full = full or f'{path}: no rule matches'
            continue
        where = f'{path}: rule {rule["globs"][0]} ({rule["why"]})'
        for token in rule['select']:
            if token == 'all':
                full = full or where
            elif token.startswith('check:'):
                chosen.add(token, where)
            elif token.startswith('suite:'):
                if token[6:] in pool:
                    chosen.add(token[6:], where)
            elif token.startswith('area:'):
                for key, entry in pool.items():
                    if entry.area == token[5:]:
                        chosen.add(key, where)
            elif token == 'imports':
                found = False
                for key in pool:
                    route = graph.chain(key[7:], path) if path in graph.files else None
                    if route:
                        found = True
                        chosen.add(key, f'{path}: import/load ' + ' -> '.join(route))
                if not found:
                    area = regress.inventory.area_for(path)
                    for key, entry in pool.items():
                        if entry.area == area:
                            chosen.add(key, f'{path}: no suite imports it; area {area} fallback')
        # Any suite whose import closure names the changed path literally reads it,
        # documentation included (tests assert on skills and MAS tables).
        for key in pool:
            if key not in chosen.reasons and path in graph.closure_text(key[7:]):
                chosen.add(key, f'{path}: path referenced by {key[7:]} or a module it imports')
    if full:
        for key in pool:
            chosen.add(key, f'all: {full}')
        for name in config['checks']:
            chosen.add(f'check:{name}', f'all: {full}')
    return chosen


def uses_range(config, name):
    return any('{base}' in arg or '{head}' in arg for arg in config['checks'][name]['argv'])


def check_argv(config, name, base, head, changed, full):
    py = sorted(p for p in (tracked_files() if full else changed) if p.endswith('.py') and (ROOT / p).is_file())
    argv = []
    for arg in config['checks'][name]['argv']:
        if arg == '{py}':
            argv += py
        else:
            argv.append(arg.replace('{base}', base).replace('{head}', head))
    return argv


def suite_argv(entry, outputs: Path):
    """The regression runner's expansion, with a fresh `{output}` directory per suite."""
    out = outputs / hashlib.sha256(entry.id.encode()).hexdigest()[:20]
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    return regress.effective_argv(entry, out, 'python3')


def run_item(key, argv, logs: Path, timeout: float, unittest_rule: bool):
    log = logs / (re.sub(r'[^A-Za-z0-9_.-]+', '_', key) + '.log')
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    start = time.monotonic()
    with log.open('w') as sink:
        process = subprocess.Popen(argv, cwd=ROOT, env=env, stdout=sink, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, start_new_session=True)
        try:
            result = 'PASS' if process.wait(timeout=timeout) == 0 else 'FAIL'
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            result = 'TIMEOUT'
    if result == 'PASS' and unittest_rule and not regress.unittest_covered(log.read_text(errors='replace')):
        result = 'SKIPPED'  # same zero/skipped-coverage rule as the regression runner
    return key, result, time.monotonic() - start, log


def compile_files(paths) -> int:
    failed = 0
    for path in paths:
        try:
            compile(Path(path).read_bytes(), path, 'exec')
        except SyntaxError as error:
            print(f'{path}:{error.lineno}: {error.msg}')
            failed += 1
    print(f'compiled {len(paths)} file(s), {failed} failed')
    return 1 if failed else 0


def check_registry() -> int:
    files = [f for f in tracked_files() if f.endswith('.json') and (f.startswith('cfg/') or re.match(r'src/[^/]+/cfg/', f))]
    for path in files:
        json.loads((ROOT / path).read_text())
    entries, _, _ = regress.load(ROOT)
    load_config()
    listing = subprocess.run([sys.executable, '-B', 'tools/build/build.py', 'list'], cwd=ROOT,
                             capture_output=True, text=True)
    print(f'parsed {len(files)} cfg JSON file(s); loaded {len(entries)} regression entries; '
          f'build.py list exit {listing.returncode}, {len(listing.stdout.splitlines())} line(s)')
    print(listing.stderr[-2000:], end='')
    return listing.returncode


def summary(rows, reasons):
    lines = ['## ci-gate', '', '| Result | Seconds | Item | Why selected |', '| --- | ---: | --- | --- |']
    lines += [f'| {r} | {t:.1f} | `{k}` | {reasons[k]} |'
              for k, r, t, _ in sorted(rows, key=lambda x: (x[1] == 'PASS', x[0]))]
    return '\n'.join(lines) + '\n'


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('select', 'run'):
        command = sub.add_parser(name)
        command.add_argument('--diff', nargs=2, metavar=('BASE', 'HEAD'),
                             help='the change; also the range for the whitespace check '
                                  '(required unless --all)')
        command.add_argument('--all', action='store_true', help='select every check and suite')
        command.add_argument('--jobs', type=int, help='concurrent items, 1..4 (default from cfg/ci.json)')
        command.add_argument('--logs', type=Path, default=ROOT / 'workdir/ci/logs')
    sub.add_parser('compile').add_argument('paths', nargs='*')
    sub.add_parser('registry')
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == 'compile':
        return compile_files(args.paths)
    if args.command == 'registry':
        return check_registry()
    config = load_config()
    jobs = args.jobs or config['jobs']
    if not 1 <= jobs <= 4:
        parser.error('--jobs must be 1..4')
    if args.command in ('select', 'run') and not (args.diff or args.all):
        parser.error('--diff BASE HEAD is required unless --all is given')
    entries, _, _ = regress.load(ROOT)
    pool = candidates(entries, config)
    base, head = args.diff or (None, None)
    changed = changed_paths(base, head) if args.diff else []
    started = time.monotonic()
    everything = 'requested --all' if args.all else None
    if args.all:
        graph = build_graph()
    else:
        try:
            graph = build_graph(base=merge_base(base, head))
        except (subprocess.CalledProcessError, ValueError) as error:
            everything = f'base import graph unavailable ({error})'
            graph = build_graph()
    chosen = select(changed, config, pool, graph, everything=everything)
    reasons = chosen.reasons
    if not args.diff:
        # A check over the change has no range to inspect without --diff.
        for key in [k for k in reasons if k.startswith('check:') and uses_range(config, k[6:])]:
            print(f'skip {key}: no --diff range')
            del reasons[key]
    print(f'{len(changed)} changed path(s); selection took {time.monotonic() - started:.1f}s')
    for key in sorted(reasons):
        print(f'select {key}  <- {reasons[key]}')
    for key, why in sorted(config['excluded'].items()):
        print(f'excluded {key}: {why}')
    if args.command == 'select':
        return 0
    full = bool(args.all)
    plan = [(k, check_argv(config, k[6:], base, head, changed, full) if k.startswith('check:')
             else suite_argv(pool[k], args.logs.parent / 'out'),
             config['timeout_seconds'] if k.startswith('check:') else min(config['timeout_seconds'], pool[k].timeout),
             k.startswith('python:')) for k in sorted(reasons)]
    args.logs.mkdir(parents=True, exist_ok=True)
    print(f'running {len(plan)} item(s), jobs={jobs}', flush=True)
    with ThreadPoolExecutor(jobs) as executor:
        rows = list(executor.map(lambda item: run_item(item[0], item[1], args.logs, item[2], item[3]), plan))
    for key, result, seconds, log in rows:
        print(f'{result:7} {seconds:6.1f}s {key}', flush=True)
        if result != 'PASS':
            print(log.read_text(errors='replace')[-4000:], flush=True)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as sink:
            sink.write(summary(rows, reasons))
    failed = [r for r in rows if r[1] != 'PASS']
    print(f'ci-gate: {len(rows) - len(failed)} passed, {len(failed)} failed, '
          f'{time.monotonic() - started:.1f}s')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
