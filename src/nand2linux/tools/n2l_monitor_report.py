"""The bring-up monitor's UART report as one oracle (#171, wiki/src/nand2linux/monitor/HAS.md "Report format").

Shared by the Verilator smoke (`dv/platform/test_monitor.py`) and the console loader / TUI so the check
list, the PASS/FAIL grammar, the SUMMARY counts and the REPORT digest are judged by the same code on the
simulator and on the board. Pure text: nothing here touches a device.

    MONITOR 1 <digest8>            banner: format version and the first eight hex digits of the build digest
    <name> PASS|FAIL <detail>      one line per check, in CHECKS order
    SUMMARY pass=<n> fail=<n>
    REPORT <sha256>                SHA-256 of banner + check lines + SUMMARY, each with a bare LF

The `uart` check echoes one host byte (followed by CR LF) between the banner and the first check line
when the host sends one within its window; that echo line is not a report line. A `TRAP ...` line is
the monitor reporting an unexpected exception and halting: no REPORT follows it.
"""
from __future__ import annotations
import hashlib
import re

VERSION = 1
CHECKS = ('uart', 'vga', 'ps2', 'mailbox', 'window', 'sdram', 'clint', 'plic', 'warm_reset')
ECHO_BYTE = 0x21                      # '!' — the one byte the host offers the `uart` check
BANNER = re.compile(r'^MONITOR ([0-9]+) ([0-9a-f]{8})$')
CHECK_LINE = re.compile(r'^([a-z_0-9]+) (PASS|FAIL)(?: (.*))?$')
SUMMARY = re.compile(r'^SUMMARY pass=([0-9]+) fail=([0-9]+)$')
REPORT = re.compile(r'^REPORT ([0-9a-f]{64})$')
MAX_LINES = 64                        # the whole report is 12 lines; a runaway stream is a fault, not a report


def report_digest(lines):
    """The REPORT digest: every report line (banner, checks, SUMMARY) with a bare LF; echo lines excluded."""
    return hashlib.sha256(''.join(line + '\n' for line in lines).encode()).hexdigest()


def is_complete(lines):
    """True once a REPORT line has arrived (the caller stops collecting)."""
    return any(REPORT.match(line) for line in lines)


def trap(lines):
    """The TRAP line if the monitor halted on an unexpected exception, else None."""
    return next((line for line in lines if line.startswith('TRAP ')), None)


def parse(lines, *, expected_digest8=None, echo_byte=ECHO_BYTE):
    """Judge the collected non-empty lines. Returns a dict with `ok` (every check PASS, counts and
    digest consistent, banner as expected), `checks` [(name, passed, detail)], `failed` names, `passed`
    count, `digest8`, `report_sha256`, `echo` (the echo line was seen) and `summary`.
    Raises ValueError when the text is not a complete well-formed report (wrong banner or version,
    unexpected check names or order, missing SUMMARY/REPORT, digest not recomputable) — a malformed
    report is a fault, distinct from a monitor that ran and reported FAIL lines."""
    lines = [line for line in lines if line != '']
    if len(lines) > MAX_LINES:
        raise ValueError(f'{len(lines)} lines: not a monitor report')
    halted = trap(lines)
    if halted is not None:
        raise ValueError('monitor halted: ' + halted)
    if not lines or not BANNER.match(lines[0]):
        raise ValueError('no MONITOR banner: ' + (lines[0] if lines else '<no output>'))
    version, digest8 = BANNER.match(lines[0]).groups()
    if int(version) != VERSION:
        raise ValueError(f'unsupported report format version {version}')
    if expected_digest8 is not None and digest8 != expected_digest8:
        raise ValueError(f'banner build digest {digest8} is not the loaded image ({expected_digest8})')
    body = lines[1:]
    echo = False
    if body and body[0] == chr(echo_byte):
        echo, body = True, body[1:]
    checks, check_lines = [], []
    while body and CHECK_LINE.match(body[0]):
        name, verdict, detail = CHECK_LINE.match(body[0]).groups()
        checks.append((name, verdict == 'PASS', detail or ''))
        check_lines.append(body[0])
        body = body[1:]
    if tuple(name for name, _, _ in checks) != CHECKS:
        raise ValueError('check list is not the specified table: ' + ' '.join(name for name, _, _ in checks))
    if not body or not SUMMARY.match(body[0]):
        raise ValueError('no SUMMARY line after the checks')
    summary_pass, summary_fail = map(int, SUMMARY.match(body[0]).groups())
    passed = sum(1 for _, ok, _ in checks if ok)
    if (summary_pass, summary_fail) != (passed, len(checks) - passed):
        raise ValueError(f'SUMMARY {body[0]!r} disagrees with the check lines ({passed} PASS)')
    if len(body) < 2 or not REPORT.match(body[1]):
        raise ValueError('no REPORT line after SUMMARY')
    reported = REPORT.match(body[1]).group(1)
    expected = report_digest([lines[0], *check_lines, body[0]])
    if reported != expected:
        raise ValueError('REPORT digest does not match the report lines')
    if body[2:]:
        raise ValueError('bytes after REPORT inside the report window: ' + body[2])
    failed = [name for name, ok, _ in checks if not ok]
    return {'ok': not failed, 'version': VERSION, 'digest8': digest8, 'checks': checks, 'failed': failed,
            'passed': passed, 'summary': body[0], 'report_sha256': reported, 'echo': echo}


def summary_text(result):
    """One line for logs and the pipeline chip: `9/9 PASS <digest8>` or `2 FAIL: sdram, clint <digest8>`."""
    total = len(result['checks'])
    if result['ok']:
        return f"{result['passed']}/{total} PASS {result['digest8']}"
    return f"{len(result['failed'])} FAIL: {', '.join(result['failed'])} {result['digest8']}"
