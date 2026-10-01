from __future__ import annotations

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ReadOnly, RisingEdge

from .cache_driver import LineResponder, cpu_access, maintain, reset_cache
from .cache_model import CacheModel


@cocotb.test(timeout_time=300, timeout_unit="us")
async def icache_contract(dut):
    seed = int(os.environ.get("DV_SEED", "30"))
    assert seed == 30 or seed >= 0
    cocotb.start_soon(Clock(dut.clk_i, 40, unit="ns").start())
    memory = bytearray((index * 37 + 11) & 0xFF for index in range(0x8000))
    oracle = CacheModel(bytearray(memory), writable=False)
    responder = LineResponder(dut, memory)
    service = cocotb.start_soon(responder.run())
    await reset_cache(dut)

    addresses = [0x0000, 0x0004, 0x0008, 0x000C, 0x2000, 0x4000, 0x0000]
    for address in addresses:
        hits_before = oracle.hits
        expected = oracle.access(address)
        observed, error = await cpu_access(
            dut, address, expected_cycles=2 if oracle.hits > hits_before else None)
        assert not error and observed == expected, (
            f"read mismatch address={address:#x} expected={expected:#010x} observed={observed:#010x}"
        )

    actual = [(write, address, data) for write, address, data, _ in responder.transactions]
    assert actual == oracle.line_transactions
    assert oracle.hits == 3 and oracle.misses == 4

    assert not await maintain(dut)
    before = len(responder.transactions)
    expected = oracle.access(0x0004)
    observed, error = await cpu_access(dut, 0x0004)
    assert not error and observed == expected
    assert len(responder.transactions) == before + 1, "invalidate did not force a refill"

    _, error = await cpu_access(dut, 0x0400_0000)
    assert error, "address above the 26-bit physical range must fail"
    _, error = await cpu_access(dut, 0x0000_0002)
    assert error, "unaligned instruction request must fail"
    responder.fail_read_addresses.add(0x6000)
    _, error = await cpu_access(dut, 0x6000)
    assert error, "line refill error must reach the CPU response"
    responder.fail_read_addresses.clear()
    observed, error = await cpu_access(dut, 0x6000)
    assert not error and observed == oracle.access(0x6000)
    service.cancel()
    cocotb.log.info("seed=%d hits=%d misses=%d line_transactions=%d", seed, oracle.hits, oracle.misses, len(responder.transactions))
