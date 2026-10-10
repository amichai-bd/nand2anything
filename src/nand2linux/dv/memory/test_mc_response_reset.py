"""CPU-registered warm reset: settled public zero and old-value delivery."""
import json
from pathlib import Path
import cocotb
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time


def packet(channel):
    line = (1 << 128) - 1
    return {'fetch': (1 << 420) | (line << 290) | (7 << 31),
            'data': (1 << 419) | (line << 162),
            'fill': (1 << 418) | (line << 34) | (7 << 28) | 0x8001234}[channel]


def check_zero(d):
    if int(d.public_response.value) != 0:
        raise AssertionError('response-reset-public-zero')
    assert int(d.public_status.value) == 0, 'reset-credit-status-leak'
    assert int(d.return_delivered.value) == 0, 'reset-old-delivery-leak'
    assert int(d.request_actions.value) == 0, 'reset-request-admission-leak'


@cocotb.test()
async def response_reset_priority(d):
    for n in ('clk_cpu', 'clk_mem', 'mem_last', 'functional_request',
              'inject_stale_public', 'backend_response'):
        getattr(d,n).value = 0
    d.rst.value = 1
    await Timer(1, unit='ps')
    tick = 0
    next_mc_ps = 20000
    trace = []
    last_cpu = last_mc = None

    async def edge():
        nonlocal tick, last_cpu, last_mc, next_mc_ps
        common = tick % 2 == 1
        d.mem_last.value = int(common)
        await Timer(next_mc_ps-10000-get_sim_time(unit='ps'), unit='ps')
        d.clk_mem.value = 0
        await Timer(9999, unit='ps')
        pre = {'tick':tick, 'common':common, 'response':int(d.public_response.value),
               'status':int(d.public_status.value), 'delivery':int(d.return_delivered.value),
               'functional':int(d.functional_reset.value)}
        if common and not int(d.rst.value) and not pre['functional']:
            valids = pre['response'] >> 418
            expected = ((valids >> 2) & 1) | (valids & 2) | ((valids & 1) << 2)
            assert pre['delivery'] == expected, ('old-response-delivery',pre)
        if not common or int(d.rst.value) or pre['functional']:
            assert pre['delivery'] == 0, ('unaligned-or-reset-delivery',pre)
        await Timer(1, unit='ps')
        d.clk_mem.value = 1
        d.clk_cpu.value = int(common)
        now = get_sim_time(unit='ps')
        if last_mc is not None: assert now-last_mc == 20000
        last_mc = now
        next_mc_ps += 20000
        if common:
            if last_cpu is not None: assert now-last_cpu == 40000
            last_cpu = now
        await Timer(1, unit='ps')
        pre['settled_response'] = int(d.public_response.value)
        pre['settled_functional'] = int(d.functional_reset.value)
        trace.append(pre)
        tick += 1
        return pre

    async def common_edge():
        if tick % 2 == 0: await edge()
        return await edge()

    try:
        await common_edge()
        d.rst.value = 0
        await common_edge()
        await common_edge()
        # A normal owned response is published once, consumed one CPU edge later.
        if tick % 2 == 0: await edge()
        d.backend_response.value = packet('fetch')
        await edge()
        assert int(d.public_response.value) == packet('fetch')
        d.backend_response.value = 0
        await edge()
        row = await edge()
        assert row['delivery'] == 1 and row['settled_response'] == 0
        # Each channel presents a response at the same CPU edge that launches
        # registered functional reset. The old PRE bank is empty; after settle
        # the complete421-bit response and44-bit public status must be zero.
        for channel in ('fetch', 'data', 'fill'):
            if tick % 2 == 0: await edge()
            d.backend_response.value = packet(channel)
            d.functional_request.value = 1
            row = await edge()
            assert row['settled_functional'] == 1
            check_zero(d)
            d.backend_response.value = 0
            await edge()
            check_zero(d)
            await edge()  # reset is observed high at a CPU edge
            check_zero(d)
            d.inject_stale_public.value = 1
            await Timer(1, unit='ps')
            try: check_zero(d)
            except AssertionError as error:
                assert str(error) == 'response-reset-public-zero'
            else: raise AssertionError('stale-publication-negative-was-not-rejected')
            d.inject_stale_public.value = 0
            await Timer(1, unit='ps')
            await edge()  # exact off-phase MC edge; settle adds no period
            d.functional_request.value = 0
            row = await edge()  # release AFTER the previously observed edge
            assert row['functional'] == 1 and row['settled_functional'] == 0
            assert row['settled_response'] == 0 and int(d.public_status.value) == 0
            for _ in range(4):
                row = await edge()
                assert row['response'] == row['settled_response'] == row['delivery'] == 0
        # Off-edge cold assertion with a nonzero public response.
        if tick % 2 == 0: await edge()
        d.backend_response.value = packet('fill')
        await edge()
        assert int(d.public_response.value) == packet('fill')
        await Timer(7, unit='ns')
        d.rst.value = 1
        await Timer(1, unit='ps')
        check_zero(d)
    finally:
        Path('response-reset-trace.json').write_text(json.dumps(trace,indent=2)+'\n')
