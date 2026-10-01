from __future__ import annotations

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge


MAX_CYCLES = int(os.environ.get("MAX_CYCLES", "12000"))
NOP, ACTIVE, READ, WRITE = (1, 1, 1), (0, 1, 1), (1, 0, 1), (1, 0, 0)
PRECHARGE, REFRESH, MRS = (0, 1, 0), (0, 0, 1), (0, 0, 0)
POISON = 0xD15A


def command(dut) -> tuple[int, int, int]:
    return int(dut.sdram_ras_n_o.value), int(dut.sdram_cas_n_o.value), int(dut.sdram_we_n_o.value)


@cocotb.test()
async def sdram_pin_timing_contract(dut):
    seed = int(os.environ.get("SEED", "31"))
    cocotb.log.info("seed=%d max_cycles=%d", seed, MAX_CYCLES)
    cocotb.start_soon(Clock(dut.clk_i, 40, unit="ns").start())
    dut.reset_i.value = 1
    dut.request_valid_i.value = 0
    dut.request_write_i.value = 0
    dut.request_address_i.value = 0
    dut.request_write_data_i.value = 0
    dut.request_byte_enable_i.value = 0
    dut.sdram_dq_i.value = POISON
    for _ in range(3): await RisingEdge(dut.clk_i)
    dut.reset_i.value = 0

    cycle = {"value": 0}
    memory: dict[tuple[int, int, int], int] = {}
    open_row: dict[int, int] = {}
    due_reads: dict[int, int] = {}
    init_commands: list[tuple[int, int, int]] = []
    refresh_cycles: list[int] = []
    last_active: dict[int, int] = {}
    last_precharge = -100
    last_refresh = -100
    last_write = -100
    last_mrs = -100

    async def drive_read_data():
        while True:
            await FallingEdge(dut.clk_i)
            dut.sdram_dq_i.value = due_reads.get(cycle["value"] + 1, POISON)

    async def strict_device():
        nonlocal last_precharge, last_refresh, last_write, last_mrs
        while True:
            await RisingEdge(dut.clk_i)
            cycle["value"] += 1
            now = cycle["value"]
            cmd = command(dut)
            bank = int(dut.sdram_bank_o.value)
            address = int(dut.sdram_address_o.value)
            if not int(dut.init_done_o.value) and cmd != NOP:
                init_commands.append(cmd)
            if cmd == ACTIVE:
                assert not open_row, f"ACTIVE at cycle {now} while a row remains open"
                assert now - last_precharge >= 2, f"tRP violation at cycle {now}"
                assert now - last_refresh >= 2, f"tRFC violation at cycle {now}"
                assert now - last_mrs >= 2, f"tMRD violation at cycle {now}"
                assert now - last_active.get(bank, -100) >= 2, f"tRC violation at cycle {now}"
                open_row[bank] = address
                last_active[bank] = now
            elif cmd in (READ, WRITE):
                assert bank in open_row, f"column command without open row at cycle {now}"
                assert now - last_active[bank] >= 2, f"tRCD violation at cycle {now}"
                column = address & 0x3FF
                key = (bank, open_row[bank], column)
                if cmd == READ:
                    due_reads[now + 2] = memory.get(key, 0)
                else:
                    value = memory.get(key, 0)
                    data = int(dut.sdram_dq_o.value)
                    dqm = int(dut.sdram_dqm_o.value)
                    assert int(dut.sdram_dq_oe_o.value), f"WRITE without DQ drive at cycle {now}"
                    if not (dqm & 1): value = (value & 0xFF00) | (data & 0xFF)
                    if not (dqm & 2): value = (value & 0x00FF) | (data & 0xFF00)
                    memory[key] = value
                    last_write = now
            elif cmd == PRECHARGE:
                assert address & (1 << 10), "controller must use precharge-all"
                assert now - last_write >= 2, f"tWR violation at cycle {now}"
                open_row.clear()
                last_precharge = now
            elif cmd == REFRESH:
                assert not open_row, f"REFRESH with an open row at cycle {now}"
                assert now - last_precharge >= 2, f"refresh tRP violation at cycle {now}"
                assert now - last_refresh >= 2, f"tRFC violation at cycle {now}"
                refresh_cycles.append(now)
                last_refresh = now
            elif cmd == MRS:
                assert not open_row
                assert bank == 0
                assert address & 0x7 == 0, "MRS burst length is not one"
                assert (address >> 3) & 1 == 0, "MRS burst type is not sequential"
                assert (address >> 4) & 0x7 == 2, "MRS CAS latency is not two"
                assert address & ~0x7F == 0, "unexpected MRS reserved bits"
                assert now - last_refresh >= 2, f"MRS tRFC violation at cycle {now}"
                last_mrs = now
            else:
                assert cmd == NOP
                assert not int(dut.sdram_dq_oe_o.value), f"DQ driven outside WRITE at cycle {now}"

    cocotb.start_soon(drive_read_data())
    cocotb.start_soon(strict_device())
    for _ in range(MAX_CYCLES):
        await RisingEdge(dut.clk_i)
        if int(dut.init_done_o.value): break
    else: raise AssertionError("SDRAM initialization timeout")
    assert init_commands == [PRECHARGE, REFRESH, REFRESH, MRS], init_commands

    async def transact(write: bool, address: int, data: int = 0, enables: int = 0):
        while not int(dut.request_ready_o.value): await RisingEdge(dut.clk_i)
        dut.request_write_i.value = write
        dut.request_address_i.value = address
        dut.request_write_data_i.value = data
        dut.request_byte_enable_i.value = enables
        dut.request_valid_i.value = 1
        await RisingEdge(dut.clk_i)
        dut.request_valid_i.value = 0
        for _ in range(MAX_CYCLES):
            await RisingEdge(dut.clk_i)
            if int(dut.response_valid_o.value):
                return int(dut.response_data_o.value), int(dut.response_error_o.value)
        raise AssertionError("SDRAM transaction timeout")

    line0 = int.from_bytes(bytes((seed + i) & 0xFF for i in range(16)), "little")
    _, error = await transact(True, 0x001230, line0, 0xFFFF)
    assert not error
    observed, error = await transact(False, 0x001230)
    assert not error and observed == line0, f"CAS-two read expected={line0:032x} observed={observed:032x}"
    patch = int.from_bytes(bytes(0xE0 + i for i in range(16)), "little")
    _, error = await transact(True, 0x1001230, patch, 0x00F0)
    assert not error
    observed, error = await transact(False, 0x1001230)
    expected = sum((((0xE0 + i) if 4 <= i < 8 else 0) & 0xFF) << (8*i) for i in range(16))
    assert not error and observed == expected, "DQM masked write mismatch"
    _, error = await transact(False, 0x1003)
    assert error, "misaligned line request was not rejected"

    # Keep the request path busy across several refresh deadlines. Alternating
    # reads and writes also covers worst-case write recovery and CAS latency.
    for index in range(36):
        address = ((index % 4) << 24) | ((index * 0x810) & 0x00FFFFF0)
        if index & 1:
            _, error = await transact(True, address, (index + 1) * ((1 << 128) // 257), 0xFFFF)
        else:
            _, error = await transact(False, address)
        assert not error
    gaps = [right - left for left, right in zip(refresh_cycles, refresh_cycles[1:])]
    assert len(gaps) >= 3
    assert max(gaps) <= 195, f"refresh deadline exceeded: gaps={gaps}"
    cocotb.log.info("PASS init=%s refresh_count=%d max_gap=%d beats=%d",
                    init_commands, len(refresh_cycles), max(gaps), len(memory))
