from __future__ import annotations

import os

import cocotb
from cocotb.clock import Clock

from .cache_driver import LineResponder, cpu_access, maintain, reset_cache
from .cache_model import CacheModel, read_word


@cocotb.test(timeout_time=400, timeout_unit="us")
async def dcache_contract(dut):
    seed = int(os.environ.get("DV_SEED", "30"))
    cocotb.start_soon(Clock(dut.clk_i, 40, unit="ns").start())
    initial = bytearray((index * 19 + 3) & 0xFF for index in range(0x8000))
    memory = bytearray(initial)
    oracle = CacheModel(bytearray(initial), writable=True)
    responder = LineResponder(dut, memory, latency=3)
    service = cocotb.start_soon(responder.run())
    await reset_cache(dut)

    operations = [
        (False, 0x0010, 0, 0),
        (False, 0x0014, 0, 0),
        (True, 0x0014, 0xA1B2_C3D4, 0b0101),
        (False, 0x0014, 0, 0),
        (True, 0x2010, 0x5566_7788, 0b1111),
        (True, 0x4010, 0xDEAD_BEEF, 0b1111),
        (False, 0x0014, 0, 0),
        (True, 0x0300, 0x0000_0011, 0b0001),
        (True, 0x0301, 0x0000_2200, 0b0010),
        (True, 0x0302, 0x4433_0000, 0b1100),
        (False, 0x0300, 0, 0),
        # A different set proves clean-victim replacement independently.
        (False, 0x0100, 0, 0),
        (False, 0x2100, 0, 0),
        (False, 0x4100, 0, 0),
    ]
    for write, address, data, byte_enable in operations:
        hits_before = oracle.hits
        expected = oracle.access(
            address, write=write, write_data=data, byte_enable=byte_enable
        )
        observed, error = await cpu_access(
            dut, address, write=write, write_data=data, byte_enable=byte_enable,
            expected_cycles=2 if oracle.hits > hits_before else None,
        )
        assert not error and observed == expected, (
            f"access mismatch write={write} address={address:#x} expected={expected:#010x} observed={observed:#010x}"
        )
        actual = [(wr, addr, payload) for wr, addr, payload, _ in responder.transactions]
        assert actual == oracle.line_transactions

    assert oracle.access(0x0300) == 0x4433_2211
    observed, error = await cpu_access(dut, 0x0300)
    assert not error and observed == 0x4433_2211

    oracle.maintain()
    assert not await maintain(dut)
    actual = [(wr, addr, payload) for wr, addr, payload, _ in responder.transactions]
    assert actual == oracle.line_transactions
    assert memory == oracle.memory, "flush did not make dirty bytes visible in line memory"
    assert read_word(memory, 0x2010) == 0x5566_7788
    assert read_word(memory, 0x4010) == 0xDEAD_BEEF

    before = len(responder.transactions)
    expected = oracle.access(0x4010)
    observed, error = await cpu_access(dut, 0x4010)
    assert not error and observed == expected
    assert len(responder.transactions) == before + 1, "maintenance did not invalidate the D-cache"

    expected = oracle.access(0x0700, write=True, write_data=0xCAFE_BABE, byte_enable=0xF)
    observed, error = await cpu_access(
        dut, 0x0700, write=True, write_data=0xCAFE_BABE, byte_enable=0xF
    )
    assert not error and observed == expected
    responder.fail_write_addresses.add(0x0700)
    assert await maintain(dut), "maintenance writeback error was not reported"
    assert read_word(memory, 0x0700) != 0xCAFE_BABE
    responder.fail_write_addresses.clear()
    assert not await maintain(dut), "retry after maintenance error did not complete"
    oracle.maintain()
    assert read_word(memory, 0x0700) == 0xCAFE_BABE, "failed writeback was not retryable"

    _, error = await cpu_access(dut, 0x0400_0000)
    assert error
    responder.fail_read_addresses.add(0x6000)
    _, error = await cpu_access(dut, 0x6000)
    assert error, "line refill error must reach the CPU response"
    responder.fail_read_addresses.clear()
    observed, error = await cpu_access(dut, 0x6000)
    assert not error and observed == oracle.access(0x6000)
    service.cancel()
    cocotb.log.info("seed=%d hits=%d misses=%d line_transactions=%d", seed, oracle.hits, oracle.misses, len(responder.transactions))
