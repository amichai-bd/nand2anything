#!/usr/bin/env python3
"""Launch the repository dashboard with explicit previewed run controls."""

import argparse
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit

sys.dont_write_bytecode = True
SCRIPT_ROOT = Path(__file__).resolve().parents[2]


def git_value(root, *args):
    try:
        return subprocess.run(
            ['git', '-C', str(root), *args], check=True, capture_output=True,
            text=True, timeout=5,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise ValueError('Cannot discover repository origin; supply --root and --project.') from None


def origin_project(remote):
    """Convert supported clone transports, never echo credentials or raw remotes."""
    error = 'Unsupported origin; supply an HTTPS GitHub OWNER/REPO URL with --project.'
    try:
        if '://' not in remote:
            match = re.fullmatch(r'(?:[^@/:\s]+@)?([\w.-]+):([^\s]+)', remote)
            if not match:
                raise ValueError(error)
            host, path = match.groups()
        else:
            value = urlsplit(remote)
            if (value.scheme not in ('https', 'ssh') or not value.hostname
                    or value.query or value.fragment or value.password
                    or (value.scheme == 'https' and value.username)):
                raise ValueError(error)
            host = value.hostname
            # SSH's transport port is not the HTTPS service port.
            if value.scheme == 'https' and value.port not in (None, 443):
                raise ValueError(error)
            path = value.path.lstrip('/')
        path = path.removesuffix('.git')
        if (not re.fullmatch(r'[\w.-]+', host) or len(path.split('/')) != 2
                or any(not re.fullmatch(r'[\w.-]+', part) or part in ('.', '..')
                       for part in path.split('/'))):
            raise ValueError(error)
        return f'https://{host}/{path}'
    except ValueError:
        raise ValueError(error) from None


def resolve_options(options):
    options.root = options.root.resolve()
    if not options.demo and not options.project:
        options.project = origin_project(git_value(options.root, 'remote', 'get-url', 'origin'))
    return options


def dependency_fallback():
    """One exec into an existing local environment; never install dependencies."""
    if importlib.util.find_spec('textual') is not None:
        return
    if not os.environ.get('N2A_DASHBOARD_REEXEC'):
        roots = [SCRIPT_ROOT]
        try:
            common = Path(git_value(SCRIPT_ROOT, 'rev-parse', '--path-format=absolute', '--git-common-dir'))
            roots.append(common.parent)
        except ValueError:
            pass
        for root in dict.fromkeys(roots):
            python = root / 'workdir/dashboard/venv/bin/python'
            if python.is_file() and os.access(python, os.X_OK):
                env = dict(os.environ, N2A_DASHBOARD_REEXEC='1')
                try:
                    os.execve(str(python), [str(python), str(Path(__file__).resolve()), *sys.argv[1:]], env)
                except OSError:
                    break
    raise ValueError('Dashboard needs Textual. Install tools/dashboard/requirements.txt in workdir/dashboard/venv, then retry.')


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument(
        "--project", help="HTTPS GitHub repository URL, https://HOST/OWNER/REPO (default: selected checkout origin)"
    )
    result.add_argument(
        "--root",
        type=Path,
        default=SCRIPT_ROOT,
        help="Local git checkout (default: this script's checkout)",
    )
    result.add_argument(
        "--ref",
        default="origin/main",
        help="Committed git ref and worktree comparison base (default: origin/main; no fetch)",
    )
    result.add_argument(
        "--demo",
        action="store_true",
        help="Deterministic synthetic offline demonstration",
    )
    result.add_argument(
        "--days",
        type=int,
        choices=(7, 30, 90),
        default=7,
        help="UTC window in days (default: 7; w cycles 7, 30, 90)",
    )
    result.add_argument(
        "--pages", type=int, choices=range(1, 11), default=3, metavar="1..10"
    )
    result.add_argument(
        "--links", type=int, choices=range(1, 101), default=50, metavar="1..100"
    )
    result.add_argument(
        "--refresh",
        type=int,
        default=300,
        help="Refresh interval seconds (0 disables; minimum 30)",
    )
    return result


def main():
    p = parser()
    options = p.parse_args()
    if options.refresh != 0 and options.refresh < 30:
        p.error("--refresh must be zero or at least 30 seconds")
    try:
        resolve_options(options)
        dependency_fallback()
    except ValueError as exc:
        p.error(str(exc))
    try:
        from app import Dashboard
    except ImportError as exc:
        p.exit(
            2,
            f"Dashboard dependency unavailable: {exc}. Install tools/dashboard/requirements.txt in a workdir venv.\n",
        )
    Dashboard(options).run()


if __name__ == "__main__":
    main()
