"""Bounded integration proof from an accepted Donut runtime capture.

This is a separately identified integration driver, not the original
full-upload proof or a canonical calibration snapshot. The launcher pins the
combined source, original accepted result, capture bytes and actual guest ELFs.
Capture241 predates original final policy readback/TTY restoration: the saved
shell n2l_tty variable still holds the original mode; the current mode is
canonical, no echo, IXOFF. No TTY or privilege policy is silently reset.
"""
import json
import os
from pathlib import Path
import re
import time

import cocotb
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

from src.nand2linux.dv.performance import perf_snapshot
from src.nand2linux.dv.performance.test_perf_linux import configure, restore
from src.nand2linux.dv.platform.linux_driver import initialize
from src.nand2linux.dv.pmon.test_donut_linux import Guest, UARTConsole
from src.nand2linux.tools.n2l_donut_check import POLICY_COMMAND, check_upload_sha, guest_sha_command, policy_values


MASKS = {'csr.mcounteren': 0x7f, 'csr.scounteren': 2, 'csr.mcountinhibit': 0x7d}
POLICY = {'perf_event_paranoid': 2, 'perf_user_access': 1, 'n2l_coherent': 1}


async def verify_files(run, console, spec):
    reply = await run.command(console, guest_sha_command(('/tmp/n2l-donut', '/tmp/n2l-access')))
    for name in ('donut', 'access'):
        check_upload_sha(reply, '/tmp/n2l-' + name, spec['artifacts'][name]['sha256'])


@cocotb.test()
async def counter_integration(dut):
    spec = json.loads(Path(os.environ['N2L_PERF_SPEC']).read_text())
    assert spec['kind'] == 'snapshot' and spec['mode'] == 'counter-integration'
    assert 0 < spec['max_cycles'] <= 120_000_000
    # Host preparation verifies these too; fail closed if bytes change afterward.
    for name, item in spec['pinned_inputs'].items():
        assert perf_snapshot.sha256(Path(item['path'])) == item['sha256'], name
    assert spec['original_full_pass'] is True
    started = time.monotonic()
    record = dict(schema='n2l-counter-integration/1', passed=False, stamps=[], captures=[],
                  provenance=spec['provenance'], limits=spec['limits'])
    run = Guest(dut, spec, record)
    await initialize(dut)
    configure(dut, spec)
    prefix = Path(spec['console_prefix']).read_text(encoding='latin-1')
    console = UARTConsole(dut, Path('counter-integration.uart.log'), prefix, record)
    try:
        await restore(dut, spec)
        start = run.cycles()
        while not int(dut.restore_checked.value):
            await RisingEdge(dut.clk)
            await ReadOnly()
            assert run.cycles() - start < 1_000_000, 'restore boundary timeout'
        await FallingEdge(dut.clk)
        dut.restore_arm.value = 0
        original = perf_snapshot.parse_state(Path(spec['snapshot_state']))
        restored = perf_snapshot.parse_state(Path('restored.state'))
        ok, detail = perf_snapshot.compare_restored(original, restored)
        assert ok, detail
        record['continuity'] = detail
        for state in (original, restored):
            assert {k: state[k] for k in MASKS} == MASKS
        await run.setup_uart(restored)
        # Preserve the original saved mode. Reassigning n2l_tty here would lose it.
        await run.command(console, 'test -n "$n2l_tty"')
        before = policy_values(await run.command(console, POLICY_COMMAND))
        assert before == POLICY
        record['policy_before'] = before
        await verify_files(run, console, spec)
        record['guest_hashes_before'] = True
        assert 'N2L_CSR_DENIED:6' in await run.command(console, '/tmp/n2l-access')
        await run.command(console, '/tmp/n2l-donut 3 0 > /tmp/integration-root.out')
        reply = await run.command(console, "grep 'HW-wide render IPC:' /tmp/integration-root.out")
        readings = re.findall(r'HW-wide render IPC: ([0-9]+\.[0-9]{2}|N/A)', reply)
        assert len(readings) == 3 and readings[0] == 'N/A', readings
        assert all(x != 'N/A' and float(x) > 0 for x in readings[1:]), readings
        assert reply.count('(CPU0 perf; U+S+M; N/A if denied)') == 3
        record['render_ipc'] = readings
        await run.command(console, '/tmp/n2l-access /tmp/n2l-donut > /tmp/integration-denied.out')
        denied = await run.command(console, "grep -E 'N2L_|HW-wide render IPC:' /tmp/integration-denied.out")
        assert 'N2L_CSR_DENIED:6' in denied and 'N2L_UNPRIVILEGED_PERF_DENIED' in denied
        denied_readings = re.findall(r'HW-wide render IPC: ([0-9]+\.[0-9]{2}|N/A)', denied)
        assert denied_readings == ['N/A', 'N/A'], denied_readings
        assert denied.count('(CPU0 perf; U+S+M; N/A if denied)') == 2
        record['denied_render_ipc'] = denied_readings
        assert 'N2L_CSR_DENIED:6' in await run.command(console, '/tmp/n2l-access')
        record['permission_checks'] = 'six CSR traps before/after; dropped UID perf denied'
        await verify_files(run, console, spec)
        record['guest_hashes_after'] = True
        after = policy_values(await run.command(console, POLICY_COMMAND))
        assert after == before == POLICY
        record['policy_after'] = after
        # Verify the shell's original stty -g value is restored, not just status0.
        await run.command(console, 'stty "$n2l_tty" && test "$(stty -g)" = "$n2l_tty"')
        record['original_tty_restored'] = True
        await run.capture(242, 'combined integration after policy and original TTY restore', console, 7)
        final = perf_snapshot.parse_state(Path('snap_242.state'))
        assert {k: final[k] for k in MASKS} == MASKS
        record['counter_policy'] = [{k: s[k] for k in MASKS} for s in (restored, final)]
        record['passed'] = True
        dut._log.info('COUNTER_INTEGRATION PASS IPC=%s cycles=%d', readings, run.cycles())
    except BaseException as exc:
        record['failure'] = repr(exc)
        raise
    finally:
        record.update(cycles=run.cycles(), wall_seconds=round(time.monotonic()-started, 3))
        Path('counter-integration.json').write_text(json.dumps(record, indent=2) + '\n')
        console.close()
