from __future__ import annotations

import os
import random
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from .observation import read_observation
from .c_signature import compile_c_program, compile_signature_program
from .rv32im_model import (
    MASK32,
    c_like_signature_program,
    encode_b,
    encode_csr,
    encode_i,
    encode_j,
    encode_r,
    encode_s,
    encode_u,
    load_immediate,
    m_result,
    u32,
)

CLOCK_HZ = 25_000_000
CLOCK_PERIOD_NS = 40


@dataclass
class RunResult:
    observations: list
    memory: bytearray
    halt_drain_seen: bool = False


def _word(memory: bytearray, address: int) -> int:
    base = address & ~3
    return sum(memory[base + lane] << (8 * lane) for lane in range(4))


def _check_observation_shape(item, expected_order: int) -> None:
    assert item.order == expected_order
    if item.trap:
        assert not item.rd_write and item.rd_address == 0 and item.rd_write_data == 0
        assert not item.memory_valid and not item.memory_write
        assert item.memory_address == 0
        assert item.memory_read_data == 0 and item.memory_write_data == 0
        assert item.memory_read_mask == 0 and item.memory_write_mask == 0
        return
    assert item.cause == 0 and item.trap_value == 0
    if not item.rd_write:
        assert item.rd_address == 0 and item.rd_write_data == 0
    if not item.memory_valid:
        assert not item.memory_write and item.memory_address == 0
        assert item.memory_read_data == 0 and item.memory_write_data == 0
        assert item.memory_read_mask == 0 and item.memory_write_mask == 0
    elif item.memory_write:
        assert item.memory_read_data == 0 and item.memory_read_mask == 0
        assert item.memory_write_mask != 0
    else:
        assert item.memory_write_data == 0 and item.memory_write_mask == 0
        assert item.memory_read_mask != 0


async def _run(
    dut,
    words: tuple[int, ...] | list[int],
    *,
    stop_pc: int | None = None,
    stop_trap: bool = False,
    initial_memory: bytes | None = None,
    max_cycles: int = 256,
    instruction_error_address: int | None = None,
    data_error_address: int | None = None,
    stop_cause: int | None = None,
    instruction_latency: int = 1,
    data_latency: int = 1,
    instruction_ready_pattern: tuple[int, ...] = (1,),
    data_ready_pattern: tuple[int, ...] = (1,),
    halt_on_first_data: bool = False,
    platform_events: dict[int, int] | None = None,
    platform_observe_mask: int = 0,
    platform_observe_legal: int = 0,
    platform_fetch_window: tuple[int, int, int] | None = None,
) -> RunResult:
    memory = bytearray(256)
    if initial_memory is not None:
        memory[: len(initial_memory)] = initial_memory

    dut.rst_i.value = 1
    dut.enable_i.value = 1
    dut.halt_request_i.value = 0
    dut.reset_pc_request_i.value = 0
    dut.resume_i.value = 0
    dut.instruction_request_ready_i.value = 1
    dut.instruction_response_valid_i.value = 0
    dut.instruction_response_data_i.value = 0
    dut.instruction_response_error_i.value = 0
    dut.data_request_ready_i.value = 1
    dut.data_response_valid_i.value = 0
    dut.data_response_read_data_i.value = 0
    dut.data_response_error_i.value = 0
    dut.pmon_platform_events_i.value = 0
    await RisingEdge(dut.clk_i)
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 0
    await Timer(1, unit="ns")

    pending_instruction: tuple[int, int] | None = None
    pending_data: tuple[bool, int, int, int, int] | None = None
    observations = []
    halt_triggered = False
    halt_drain_seen = False
    resume_pulsed = False
    held_instruction_request: int | None = None
    held_data_request: tuple[bool, int, int, int] | None = None
    for cycle in range(max_cycles):
        instruction_response_now = (
            pending_instruction is not None and pending_instruction[1] == 0
        )
        data_response_now = pending_data is not None and pending_data[4] == 0
        dut.instruction_response_valid_i.value = int(instruction_response_now)
        if pending_instruction is not None:
            instruction_address = pending_instruction[0]
            index = instruction_address >> 2
            dut.instruction_response_data_i.value = (
                words[index] if index < len(words) else 0x0010_0073
            )
            dut.instruction_response_error_i.value = int(
                instruction_address == instruction_error_address
            )
        else:
            dut.instruction_response_data_i.value = 0
            dut.instruction_response_error_i.value = 0

        dut.data_response_valid_i.value = int(data_response_now)
        if pending_data is not None:
            _, address, _, _, _ = pending_data
            dut.data_response_read_data_i.value = _word(memory, address)
            dut.data_response_error_i.value = int(address == data_error_address)
        else:
            dut.data_response_read_data_i.value = 0
            dut.data_response_error_i.value = 0

        dut.instruction_request_ready_i.value = instruction_ready_pattern[
            cycle % len(instruction_ready_pattern)
        ]
        dut.data_request_ready_i.value = data_ready_pattern[cycle % len(data_ready_pattern)]
        platform_now = (platform_events or {}).get(cycle, 0)
        if platform_fetch_window is not None and int(dut.instruction_request_valid_o.value):
            window_low, window_high, window_events = platform_fetch_window
            if window_low <= int(dut.instruction_request_address_o.value) < window_high:
                platform_now |= window_events
        dut.pmon_platform_events_i.value = platform_now
        if halt_drain_seen and not resume_pulsed:
            dut.halt_request_i.value = 0
            dut.resume_i.value = 1
        else:
            dut.resume_i.value = 0

        await Timer(1, unit="ns")

        next_instruction = None
        if int(dut.instruction_request_valid_o.value):
            instruction_payload = int(dut.instruction_request_address_o.value)
            if held_instruction_request is not None:
                assert instruction_payload == held_instruction_request
            if int(dut.instruction_request_ready_i.value):
                next_instruction = instruction_payload
                held_instruction_request = None
            else:
                held_instruction_request = instruction_payload
        else:
            held_instruction_request = None
        next_data = None
        if int(dut.data_request_valid_o.value):
            data_payload = (
                bool(dut.data_request_write_o.value),
                int(dut.data_request_address_o.value),
                int(dut.data_request_write_data_o.value),
                int(dut.data_request_byte_enable_o.value),
            )
            if held_data_request is not None:
                assert data_payload == held_data_request
            if int(dut.data_request_ready_i.value):
                next_data = data_payload
                held_data_request = None
                if halt_on_first_data and not halt_triggered:
                    dut.halt_request_i.value = 1
                    halt_triggered = True
            else:
                held_data_request = data_payload
        else:
            held_data_request = None

        await RisingEdge(dut.clk_i)
        await ReadOnly()
        if platform_observe_mask:
            # The registered PMON vector shows this cycle's legal events.
            observed_events = int(dut.pmon_events_o.value) & platform_observe_mask
            assert observed_events == platform_now & platform_observe_legal, (
                f"cycle {cycle}: pmon_events_o {observed_events:#x}"
            )
        if data_response_now and pending_data is not None:
            write, address, data, mask, _ = pending_data
            if write and address != data_error_address:
                base = address & ~3
                for lane in range(4):
                    if mask & (1 << lane):
                        memory[base + lane] = (data >> (8 * lane)) & 0xFF
        if int(dut.observation_valid_o.value):
            observation = read_observation(dut)
            _check_observation_shape(observation, len(observations))
            if observation.cause != 1 and (observation.pc >> 2) < len(words):
                assert observation.instruction == words[observation.pc >> 2]
            observations.append(observation)
            if (
                (stop_pc is not None and observation.pc == stop_pc)
                or (stop_trap and observation.trap)
                or (
                    stop_cause is not None
                    and observation.trap
                    and observation.cause == stop_cause
                )
            ):
                await FallingEdge(dut.clk_i)
                return RunResult(observations, memory, halt_drain_seen)

        if halt_triggered and not data_response_now:
            assert not int(
                dut.halt_ack_o.value
            ), "halt acknowledged before data response drained"
        if halt_triggered and data_response_now:
            assert int(dut.halt_ack_o.value), "halt not acknowledged at drained retirement boundary"
            halt_drain_seen = True
        if halt_drain_seen and int(dut.resume_i.value):
            resume_pulsed = True

        if instruction_response_now:
            pending_instruction = None
        elif pending_instruction is not None:
            pending_instruction = (pending_instruction[0], pending_instruction[1] - 1)
        if data_response_now:
            pending_data = None
        elif pending_data is not None:
            pending_data = (*pending_data[:4], pending_data[4] - 1)
        if next_instruction is not None:
            assert pending_instruction is None
            pending_instruction = (next_instruction, instruction_latency - 1)
        if next_data is not None:
            assert pending_data is None
            pending_data = (*next_data, data_latency - 1)
        await FallingEdge(dut.clk_i)
    raise AssertionError(
        f"bounded run exceeded {max_cycles} cycles; observations={len(observations)} "
        f"last={observations[-1] if observations else None}"
    )


def _target_program(left: int, right: int, instruction: int) -> tuple[list[int], int]:
    words = load_immediate(1, left) + load_immediate(2, right)
    target_pc = len(words) * 4
    words += [instruction, 0x0010_0073]
    return words, target_pc


async def _check_m_boundaries(dut, rng: random.Random) -> None:
    vectors = [
        (0, 0),
        (1, 0),
        (MASK32, 0),
        (0x8000_0000, MASK32),
        (0x8000_0000, 2),
        (0x7FFF_FFFF, 3),
        (MASK32, MASK32),
        (0x1234_5678, 0x8765_4321),
    ]
    vectors += [(rng.getrandbits(32), rng.getrandbits(32)) for _ in range(4)]
    for funct3 in range(8):
        for left, right in vectors:
            instruction = encode_r(1, 2, 1, funct3, 3)
            words, target_pc = _target_program(left, right, instruction)
            result = await _run(dut, words, stop_pc=target_pc, max_cycles=96)
            observed = result.observations[-1]
            expected = m_result(funct3, left, right)
            assert not observed.trap
            assert observed.rd_address == 3 and observed.rd_write == 1
            assert observed.rd_write_data == expected, (
                f"M funct3={funct3} left=0x{left:08x} right=0x{right:08x} "
                f"expected=0x{expected:08x} got=0x{observed.rd_write_data:08x}"
            )


async def _check_integer_operations(dut) -> None:
    base_cases = [
        (0, 0, 0xFFFF_FFFF, 1, 0),
        (0x20, 0, 0, 1, MASK32),
        (0, 1, 0x8000_0001, 31, 0x8000_0000),
        (0, 2, 0x8000_0000, 1, 1),
        (0, 3, 0x8000_0000, 1, 0),
        (0, 4, 0xAAAA_5555, 0xFFFF_0000, 0x5555_5555),
        (0, 5, 0x8000_0000, 31, 1),
        (0x20, 5, 0x8000_0000, 31, MASK32),
        (0, 6, 0xA000_0000, 0x0F00_000F, 0xAF00_000F),
        (0, 7, 0xA5A5_5A5A, 0x0FF0_0FF0, 0x05A0_0A50),
    ]
    for funct7, funct3, left, right, expected in base_cases:
        words, pc = _target_program(left, right, encode_r(funct7, 2, 1, funct3, 3))
        result = await _run(dut, words, stop_pc=pc, max_cycles=48)
        observed = result.observations[-1]
        assert observed.rd_write_data == expected, (
            f"OP funct7=0x{funct7:02x} funct3={funct3} left=0x{left:08x} "
            f"right=0x{right:08x} expected=0x{expected:08x} observed={observed} "
            f"stream={result.observations}"
        )

    immediate_cases = [
        (0, -1, 0, MASK32),
        (2, -1, 0x8000_0000, 1),
        (3, -1, 0, 1),
        (4, -1, 0xAAAA_5555, 0x5555_AAAA),
        (6, 0x55, 0xAA00, 0xAA55),
        (7, 0x0F0, 0xA5A5, 0x00A0),
    ]
    for funct3, imm, left, expected in immediate_cases:
        words = load_immediate(1, left)
        pc = len(words) * 4
        words += [encode_i(imm, 1, funct3, 3), 0x0010_0073]
        observed = (await _run(dut, words, stop_pc=pc, max_cycles=40)).observations[-1]
        assert observed.rd_write_data == expected
    for shift, expected_sll, expected_srl, expected_sra in (
        (0, 0x8000_0001, 0x8000_0001, 0x8000_0001),
        (31, 0x8000_0000, 1, MASK32),
    ):
        for funct3, high, expected in ((1, 0, expected_sll), (5, 0, expected_srl), (5, 0x20, expected_sra)):
            words = load_immediate(1, 0x8000_0001)
            pc = len(words) * 4
            words += [encode_i((high << 5) | shift, 1, funct3, 3), 0x0010_0073]
            observed = (await _run(dut, words, stop_pc=pc, max_cycles=40)).observations[-1]
            assert observed.rd_write_data == expected


async def _check_control_memory_system(dut) -> None:
    # Upper immediates, both jumps, all six branches, and x0 suppression.
    cases = [
        ([encode_u(0xABCDE000, 3, 0x37)], 0xABCDE000, 4),
        ([encode_u(0x12345000, 3, 0x17)], 0x12345000, 4),
        ([encode_j(8, 3)], 4, 8),
    ]
    for words, expected_rd, expected_next in cases:
        observed = (await _run(dut, words, stop_pc=0, max_cycles=16)).observations[-1]
        assert observed.rd_write_data == expected_rd and observed.next_pc == expected_next

    words = load_immediate(1, 16)
    pc = len(words) * 4
    words += [encode_i(0, 1, 0, 3, 0x67)]
    observed = (await _run(dut, words, stop_pc=pc, max_cycles=32)).observations[-1]
    assert observed.rd_write_data == pc + 4 and observed.next_pc == 16

    branch_values = [
        (0, 5, 5), (1, 5, 4), (4, 0x8000_0000, 1),
        (5, 1, 0x8000_0000), (6, 1, 0x8000_0000), (7, MASK32, 1),
    ]
    for funct3, left, right in branch_values:
        words, pc = _target_program(left, right, encode_b(8, 2, 1, funct3))
        observed = (await _run(dut, words, stop_pc=pc, max_cycles=48)).observations[-1]
        assert observed.next_pc == pc + 8
    words, pc = _target_program(5, 5, encode_b(8, 2, 1, 1))
    observed = (await _run(dut, words, stop_pc=pc, max_cycles=48)).observations[-1]
    assert observed.next_pc == pc + 4

    observed = (await _run(dut, [encode_i(1, 0, 0, 0)], stop_pc=0)).observations[-1]
    assert observed.rd_write == 0 and observed.rd_address == 0

    initial = bytes((0x01, 0x7F, 0xFF, 0x80))
    load_cases = [(0, 0, 1), (0, 2, MASK32), (1, 2, 0xFFFF_80FF), (2, 0, 0x80FF_7F01), (4, 2, 0xFF), (5, 2, 0x80FF)]
    for funct3, offset, expected in load_cases:
        instruction = encode_i(offset, 0, funct3, 3, 0x03)
        observed = (await _run(dut, [instruction], stop_pc=0, initial_memory=initial)).observations[-1]
        assert observed.rd_write_data == expected
        assert observed.memory_read_mask in (1, 2, 4, 8, 3, 12, 15)

    for funct3, offset, value, expected_mask in ((0, 3, 0xAA, 8), (1, 2, 0xBEEF, 12), (2, 0, 0x12345678, 15)):
        words = load_immediate(1, value)
        pc = len(words) * 4
        words += [encode_s(offset, 1, 0, funct3)]
        result = await _run(dut, words, stop_pc=pc, max_cycles=40)
        observed = result.observations[-1]
        assert observed.memory_write_mask == expected_mask
        expected_bus = u32(value << (offset * 8))
        expected_lane_bits = sum(
            0xFF << (8 * lane) for lane in range(4) if expected_mask & (1 << lane)
        )
        assert observed.memory_write_data == expected_bus
        assert _word(result.memory, 0) == (expected_bus & expected_lane_bits)

    # FENCE retires, every CSR operation decodes, and MRET uses aligned MEPC.
    observed = (await _run(dut, [0x0000_000F], stop_pc=0)).observations[-1]
    assert not observed.trap and observed.next_pc == 4
    for funct3 in (1, 2, 3, 5, 6, 7):
        operand = 1 if funct3 < 5 else 7
        words = ([encode_i(7, 0, 0, 1)] if funct3 < 5 else []) + [encode_csr(0x340, operand, funct3, 3)]
        pc = (len(words) - 1) * 4
        observed = (await _run(dut, words, stop_pc=pc, max_cycles=32)).observations[-1]
        assert not observed.trap and observed.rd_write == 1
    words = load_immediate(1, 16) + [encode_csr(0x341, 1, 1, 0), 0x3020_0073]
    pc = (len(words) - 1) * 4
    observed = (await _run(dut, words, stop_pc=pc, max_cycles=40)).observations[-1]
    assert not observed.trap and observed.next_pc == 16

    for instruction, cause, tval in ((0x0000_0073, 11, 0), (0x0010_0073, 3, 0), (0, 2, 0)):
        observed = (await _run(dut, [instruction], stop_trap=True)).observations[-1]
        assert observed.trap and observed.cause == cause and observed.trap_value == tval
    for instruction, cause, tval in (
        (encode_i(1, 0, 1, 3, 0x03), 4, 1),
        (encode_s(2, 1, 0, 2), 6, 2),
        (encode_j(2, 0), 0, 2),
    ):
        observed = (await _run(dut, [instruction], stop_trap=True)).observations[-1]
        assert observed.trap and observed.cause == cause and observed.trap_value == tval

    observed = (
        await _run(dut, [encode_i(0, 0, 2, 3, 0x03)], stop_trap=True, data_error_address=0)
    ).observations[-1]
    assert observed.cause == 5 and observed.trap_value == 0 and not observed.rd_write
    store_words = load_immediate(1, 0x1234) + [encode_s(0, 1, 0, 2)]
    observed = (
        await _run(dut, store_words, stop_trap=True, data_error_address=0, max_cycles=40)
    ).observations[-1]
    assert observed.cause == 7 and observed.trap_value == 0 and not observed.memory_valid
    observed = (
        await _run(dut, [encode_i(0, 0, 0, 0)], stop_trap=True, instruction_error_address=0)
    ).observations[-1]
    assert observed.cause == 1 and observed.trap_value == 0 and observed.instruction == 0


async def _check_reset_halt_backpressure(dut) -> None:
    dut.rst_i.value = 1
    dut.enable_i.value = 1
    dut.halt_request_i.value = 0
    dut.reset_pc_request_i.value = 0
    dut.resume_i.value = 0
    dut.instruction_request_ready_i.value = 0
    dut.instruction_response_valid_i.value = 0
    dut.instruction_response_data_i.value = 0
    dut.instruction_response_error_i.value = 0
    dut.data_request_ready_i.value = 0
    dut.data_response_valid_i.value = 0
    dut.data_response_read_data_i.value = 0
    dut.data_response_error_i.value = 0
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    assert not int(dut.instruction_request_valid_o.value)
    dut.rst_i.value = 0
    for _ in range(3):
        await RisingEdge(dut.clk_i)
        await FallingEdge(dut.clk_i)
        assert int(dut.instruction_request_valid_o.value)
        assert int(dut.instruction_request_address_o.value) == 0

    # Accept one request, then reset its transaction epoch before any response.
    dut.instruction_request_ready_i.value = 1
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 1
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    assert not int(dut.observation_valid_o.value)
    assert not int(dut.instruction_request_valid_o.value)
    dut.rst_i.value = 0
    dut.halt_request_i.value = 1
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    assert int(dut.halt_ack_o.value)
    assert not int(dut.instruction_request_valid_o.value)
    dut.halt_request_i.value = 0
    dut.resume_i.value = 1
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.resume_i.value = 0
    assert not int(dut.halt_ack_o.value)
    assert int(dut.instruction_request_valid_o.value)

    # Accept a fetch, request halt while its response is pending, and require
    # the fetched instruction to retire before the precise-boundary ack.
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.instruction_response_data_i.value = encode_i(1, 0, 0, 1)
    dut.instruction_response_valid_i.value = 1
    dut.halt_request_i.value = 1
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.instruction_response_valid_i.value = 0
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    assert int(dut.observation_valid_o.value)
    retired = read_observation(dut)
    assert (
        retired.pc == 0 and retired.next_pc == 4 and retired.rd_write_data == 1
    )
    assert int(dut.halt_ack_o.value)

    # Debug reset-PC changes only the preserved PC while halted, then resume
    # restarts fetch at the architectural boot PC.
    await FallingEdge(dut.clk_i)
    dut.halt_request_i.value = 0
    dut.reset_pc_request_i.value = 1
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.reset_pc_request_i.value = 0
    dut.resume_i.value = 1
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.resume_i.value = 0
    assert int(dut.instruction_request_valid_o.value)
    assert int(dut.instruction_request_address_o.value) == 0


async def _check_divide_halt_reset(dut) -> None:
    # Public-port setup, followed by halt/reset during the pending divide.
    for funct3 in range(4, 8):
        for cancel in (False, True):
            await _run(dut, [encode_i(-13, 0, 0, 1), encode_i(5, 0, 0, 2)],
                       stop_pc=4, instruction_latency=3,
                       instruction_ready_pattern=(0, 1, 0, 1))
            dut.instruction_request_ready_i.value = 1
            await RisingEdge(dut.clk_i)
            await FallingEdge(dut.clk_i)
            dut.instruction_response_data_i.value = encode_r(1, 2, 1, funct3, 3)
            dut.instruction_response_valid_i.value = 1
            await RisingEdge(dut.clk_i)
            await FallingEdge(dut.clk_i)
            dut.instruction_response_valid_i.value = 0
            for _ in range(5):
                await RisingEdge(dut.clk_i)
                await FallingEdge(dut.clk_i)
                assert not int(dut.observation_valid_o.value)
                assert not int(dut.instruction_request_valid_o.value)
                assert not int(dut.data_request_valid_o.value)
            if cancel:
                dut.rst_i.value = 1
                dut.enable_i.value = 0
                await RisingEdge(dut.clk_i)
                await FallingEdge(dut.clk_i)
                dut.rst_i.value = 0
                for _ in range(36):
                    await RisingEdge(dut.clk_i)
                    await FallingEdge(dut.clk_i)
                    assert not int(dut.observation_valid_o.value), "reset failed to cancel divide"
                    assert not int(dut.halt_ack_o.value)
                    assert int(dut.instruction_request_address_o.value) == 0
            else:
                dut.halt_request_i.value = 1
                for _ in range(36):
                    await RisingEdge(dut.clk_i)
                    await FallingEdge(dut.clk_i)
                    if int(dut.observation_valid_o.value):
                        retired = read_observation(dut)
                        assert retired.pc == 8 and retired.order == 2
                        assert retired.rd_write and retired.rd_address == 3
                        assert retired.rd_write_data == m_result(funct3, u32(-13), 5)
                        assert int(dut.halt_ack_o.value)
                        break
                    assert not int(dut.halt_ack_o.value), "halt acknowledged before divide retired"
                else:
                    raise AssertionError("divide failed to drain into halt")
                for _ in range(3):
                    await RisingEdge(dut.clk_i)
                    await FallingEdge(dut.clk_i)
                    assert int(dut.halt_ack_o.value)
                    assert not int(dut.observation_valid_o.value), "duplicate retirement"


async def _check_generated_signature(dut) -> None:
    result = await _run(dut, c_like_signature_program(), stop_trap=True, max_cycles=160)
    assert result.observations[-1].cause == 3
    assert _word(result.memory, 0) == 127
    assert any(item.memory_write and item.memory_write_data == 127 for item in result.observations)
    assert sum(item.instruction == encode_r(1, 1, 2, 0, 2) for item in result.observations) == 5


async def _check_compiled_c_signature(dut) -> None:
    words, provenance = compile_signature_program()
    cocotb.log.info(
        "freestanding C image words=%d provenance=%s", len(words), provenance
    )
    result = await _run(dut, words, stop_cause=3, max_cycles=512)
    assert result.observations[-1].trap and result.observations[-1].cause == 3
    assert _word(result.memory, 0x80) == 127
    assert any(
        item.memory_write
        and item.memory_address == 0x80
        and item.memory_write_data == 127
        for item in result.observations
    )


async def _check_csr_trap_state(dut) -> None:
    nop = encode_i(0, 0, 0, 0)
    words = [nop] * 16
    words[0] = encode_i(32, 0, 0, 1)
    words[1] = encode_csr(0x305, 1, 1, 0)  # mtvec = 32
    words[2] = encode_i(8, 0, 0, 1)
    words[3] = encode_csr(0x300, 1, 1, 0)  # request MIE=1, MPP WARL->M
    words[4] = 0x0000_0073               # ECALL
    words[5] = encode_csr(0x300, 0, 2, 9)   # state after MRET
    words[6] = 0x0010_0073
    words[8] = encode_csr(0x300, 0, 2, 5)  # trap mstatus
    words[9] = encode_csr(0x341, 0, 2, 6)  # mepc
    words[10] = encode_csr(0x342, 0, 2, 7)  # mcause
    words[11] = encode_csr(0x343, 0, 2, 8)  # mtval
    words[12] = encode_i(4, 6, 0, 6)
    words[13] = encode_csr(0x341, 6, 1, 0)
    words[14] = 0x3020_0073
    result = await _run(dut, words, stop_cause=3, max_cycles=192)
    assert [item.order for item in result.observations] == list(
        range(len(result.observations))
    )
    by_pc = {item.pc: item for item in result.observations}
    assert by_pc[16].trap and by_pc[16].cause == 11 and by_pc[16].next_pc == 32
    assert not by_pc[16].rd_write and not by_pc[16].memory_valid
    assert by_pc[32].rd_write_data == 0x0000_1880  # MPP=M, MPIE=1, MIE=0
    assert by_pc[36].rd_write_data == 16
    assert by_pc[40].rd_write_data == 11
    assert by_pc[44].rd_write_data == 0
    assert by_pc[56].next_pc == 20
    assert by_pc[20].rd_write_data == 0x0000_1888  # MPP=M, MPIE=1, MIE=1

    csr_cases = (
        (1, 0x0F, 0x0F),
        (2, 0x30, 0x3F),
        (3, 0x03, 0x0C),
        (5, 0x0F, 0x0F),
        (6, 0x10, 0x1F),
        (7, 0x03, 0x0C),
    )
    for funct3, operand, expected in csr_cases:
        program = [
            encode_i(0x0F, 0, 0, 1),
            encode_csr(0x340, 1, 1, 0),
        ]
        if funct3 < 5:
            program += load_immediate(2, operand)
            csr_operand = 2
        else:
            csr_operand = operand
        target_pc = len(program) * 4
        program += [
            encode_csr(0x340, csr_operand, funct3, 3),
            encode_csr(0x340, 0, 2, 4),
        ]
        result = await _run(dut, program, stop_pc=target_pc + 4, max_cycles=64)
        assert result.observations[-2].rd_write_data == 0x0F
        assert result.observations[-1].rd_write_data == expected

    # Zero-operand CSRRS/CSRRCI read without changing the CSR.
    for instruction in (encode_csr(0x340, 0, 2, 3), encode_csr(0x340, 0, 7, 3)):
        program = [
            encode_i(0x55, 0, 0, 1),
            encode_csr(0x340, 1, 1, 0),
            instruction,
            encode_csr(0x340, 0, 2, 4),
        ]
        result = await _run(dut, program, stop_pc=12, max_cycles=48)
        assert result.observations[-2].rd_write_data == 0x55
        assert result.observations[-1].rd_write_data == 0x55

    # M-only MPP is WARL=M even when software requests unsupported modes.
    program = [
        encode_i(0, 0, 0, 1),
        encode_csr(0x300, 1, 1, 0),
        encode_csr(0x300, 0, 2, 3),
    ]
    result = await _run(dut, program, stop_pc=8, max_cycles=40)
    assert result.observations[-1].rd_write_data == 0x1800

    for instruction in (encode_csr(0x301, 1, 1, 0), encode_csr(0x777, 0, 2, 3)):
        observed = (await _run(dut, [instruction], stop_trap=True)).observations[-1]
        assert observed.cause == 2 and observed.trap_value == instruction

    counters = [
        encode_csr(0xB02, 0, 2, 3),
        encode_csr(0xB02, 0, 2, 4),
        encode_csr(0xB00, 0, 2, 5),
        encode_csr(0xB00, 0, 2, 6),
    ]
    result = await _run(dut, counters, stop_pc=12, max_cycles=48)
    assert result.observations[0].rd_write_data == 0
    assert result.observations[1].rd_write_data == 1
    assert result.observations[3].rd_write_data > result.observations[2].rd_write_data

    # Encoded rs1, not its contents, controls CSR write intent. x1 resets to
    # zero, but CSRRS/CSRRC with x1 must still reject a write to read-only MISA.
    for funct3 in (2, 3):
        instruction = encode_csr(0x301, 1, funct3, 3)
        observed = (await _run(dut, [instruction], stop_trap=True)).observations[-1]
        assert observed.cause == 2 and observed.trap_value == instruction

    # Writing either half of MINSTRET overrides its implicit increment, even
    # for a read/modify/write whose nonzero source register contains zero.
    for address in (0xB02, 0xB82):
        for funct3 in (1, 2, 3):
            program = [encode_csr(address, 1, funct3, 3), encode_csr(0xB02, 0, 2, 4)]
            result = await _run(dut, program, stop_pc=4, max_cycles=32)
            assert result.observations[0].rd_write_data == 0
            assert result.observations[1].rd_write_data == 0


def _pmon_program(steps: list[tuple[list[int], int | None]]) -> tuple[list[int], dict[int, int]]:
    """Concatenate (instructions, expected rd value of the last one) steps."""
    words: list[int] = []
    expected: dict[int, int] = {}
    for instructions, value in steps:
        words += instructions
        if value is not None:
            expected[(len(words) - 1) * 4] = value
    return words + [0x0010_0073], expected


def _check_pmon_results(result: RunResult, expected: dict[int, int]) -> None:
    by_pc = {item.pc: item for item in result.observations if not item.trap}
    for pc, value in expected.items():
        assert by_pc[pc].rd_write_data == value, (
            f"pc {pc:#x}: read {by_pc[pc].rd_write_data:#x}, expected {value:#x}"
        )


async def _check_pmon(dut) -> None:
    nop = encode_i(0, 0, 0, 0)
    csrrw, csrrs = 1, 2

    def read(csr: int, rd: int = 3) -> list[int]:
        return [encode_csr(csr, 0, csrrs, rd)]

    def write(csr: int, value: int) -> list[int]:
        return load_immediate(1, value) + [encode_csr(csr, 1, csrrw, 0)]

    # Selector legalization (unsupported IDs read back NONE) and the
    # writable mcountinhibit mask 0x7d.
    steps = [(write(0x320, MASK32), None), (read(0x320), 0x7D),
             (write(0x320, 0), None), (read(0x320), 0)]
    for value, legal in ((2, 2), (7, 0), (11, 0), (35, 0), (64, 64), (69, 69),
                         (70, 0), (75, 0), (76, 76), (77, 77), (78, 0), (130, 0),
                         (0x8000_0002, 0)):
        steps += [(write(0x323, value), None), (read(0x323), legal)]
    for index in range(4):
        steps += [(write(0x323 + index, 64 + index), None), (read(0x323 + index), 64 + index)]
    words, expected = _pmon_program(steps)
    _check_pmon_results(await _run(dut, words, stop_trap=True, max_cycles=600), expected)

    # INSTRET counts nontrap retirements selected from the cycle after the
    # selector writer; a counter-half write replaces that half, keeps the
    # other (including a pending carry) and drops its writer's own event;
    # inhibit applies from the cycle after its writer.
    words = [
        encode_i(2, 0, 0, 1),                 # 0
        encode_csr(0x323, 1, csrrw, 0),       # 4  select INSTRET
        nop,                                  # 8   count 1
        nop,                                  # 12  count 2
        encode_csr(0xB03, 0, csrrs, 3),       # 16  reads 2
        encode_csr(0xB03, 0, csrrs, 4),       # 20  reads 3
        encode_csr(0xB03, 0, csrrw, 5),       # 24  reads 4, writes 0
        encode_csr(0xB03, 0, csrrs, 6),       # 28  reads 0
        encode_i(-1, 0, 0, 7),                # 32
        encode_csr(0xB03, 7, csrrw, 0),       # 36  low = 0xffffffff
        encode_csr(0xB83, 0, csrrs, 8),       # 40  reads high 0, then carries
        encode_csr(0xB83, 0, csrrs, 9),       # 44  reads high 1
        encode_csr(0xB03, 0, csrrs, 10),      # 48  reads low 1
        encode_i(5, 0, 0, 11),                # 52  low 3 after this retires
        encode_csr(0xB83, 11, csrrw, 0),      # 56  high = 5, low kept
        encode_csr(0xB83, 0, csrrs, 12),      # 60  reads 5
        encode_csr(0xB03, 0, csrrs, 13),      # 64  reads 4
        encode_i(8, 0, 0, 14),                # 68  low 5
        encode_csr(0x320, 14, csrrw, 0),      # 72  inhibit HPM3; counted (old)
        nop,                                  # 76  not counted
        encode_csr(0xB03, 0, csrrs, 15),      # 80  reads 7
        encode_csr(0x320, 0, csrrw, 0),       # 84  resume; not counted (old)
        encode_csr(0xB03, 0, csrrs, 16),      # 88  reads 7
        encode_csr(0xB03, 0, csrrs, 17),      # 92  reads 8
        0x0010_0073,
    ]
    expected = {16: 2, 20: 3, 24: 4, 28: 0, 40: 0, 44: 1, 48: 1, 60: 5, 64: 4,
                80: 7, 88: 7, 92: 8}
    _check_pmon_results(await _run(dut, words, stop_trap=True, max_cycles=400), expected)

    # CY/IR inhibit stop mcycle and minstret; the stopping writer retires
    # under the old (counting) controls.
    words = [
        encode_i(5, 0, 0, 1),
        encode_csr(0x320, 1, csrrw, 0),
        encode_csr(0xB00, 0, csrrs, 3),
        encode_csr(0xB02, 0, csrrs, 4),
        nop,
        encode_csr(0xB00, 0, csrrs, 5),
        encode_csr(0xB02, 0, csrrs, 6),
        0x0010_0073,
    ]
    result = await _run(dut, words, stop_trap=True, max_cycles=128)
    by_pc = {item.pc: item.rd_write_data for item in result.observations}
    assert by_pc[12] == 2 and by_pc[24] == 2
    assert by_pc[20] == by_pc[8]

    # A CYCLES counter advances exactly with mcycle between reads.
    steps = [(write(0x324, 1), None)]
    steps += [(read(0xB00, 3), None), (read(0xB04, 4), None), ([nop, nop], None),
              (read(0xB00, 5), None), (read(0xB04, 6), None)]
    words, _ = _pmon_program(steps)
    result = await _run(dut, words, stop_trap=True, max_cycles=128,
                        instruction_latency=2)
    reads = [item.rd_write_data for item in result.observations if item.rd_write][-4:]
    assert reads[3] - reads[1] == reads[2] - reads[0] > 0

    # Core stall and redirect events with variable fetch and data latency.
    words, _ = _pmon_program([
        (write(0x323, 3), None),                # IFETCH_WAIT
        (write(0x324, 4), None),                # DATA_HOLD
        (write(0x325, 6), None),                # MULDIV_HOLD
        (write(0x326, 9), None),                # BRANCH_REDIRECT
    ])
    words = words[:-1]
    first_counted = 2  # fetches after the IFETCH_WAIT selector writer
    words += [
        encode_i(0, 0, 2, 2, opcode=0x03),    # lw x2, 0(x0)
        encode_r(1, 1, 1, 4, 3),              # div x3, x1, x1
        encode_b(8, 0, 0, 0),                 # beq x0, x0, +8
        nop,                                  # skipped
        encode_j(4, 0),                       # jal x0, +4
        encode_csr(0xB03, 0, csrrs, 10),
        encode_csr(0xB04, 0, csrrs, 11),
        encode_csr(0xB05, 0, csrrs, 12),
        encode_csr(0xB06, 0, csrrs, 13),
        0x0010_0073,
    ]
    fetched = (len(words) - 5) - first_counted  # through the first reader, less the skip
    result = await _run(dut, words, stop_trap=True, max_cycles=600,
                        instruction_latency=3, data_latency=4)
    reads = {item.rd_address: item.rd_write_data for item in result.observations if item.rd_write}
    assert reads[10] == 2 * fetched, reads
    assert reads[11] == 3 and reads[12] == 32 and reads[13] == 2, reads

    # Platform events are counted from the input vector; unsupported IDs are
    # neither selectable nor visible on the registered pmon_events_o vector.
    words, _ = _pmon_program([(write(0x325, 12), None), (write(0x326, 70), None),
                              ([nop] * 24, None), (read(0xB05, 3), None),
                              (read(0x326, 4), None), (read(0xB06, 5), None)])
    pulses = {cycle: (1 << 12) | (1 << 70) for cycle in range(40, 50)}
    pulses.update({cycle: 1 << 70 for cycle in range(50, 54)})
    result = await _run(dut, words, stop_trap=True, max_cycles=256,
                        platform_events=pulses,
                        platform_observe_mask=(1 << 12) | (1 << 70),
                        platform_observe_legal=1 << 12)
    reads = {item.rd_address: item.rd_write_data for item in result.observations if item.rd_write}
    assert reads == {1: 70, 3: 10, 4: 0, 5: 0}, reads


def _configure_window(elf_path: Path) -> tuple[int, int]:
    """Fetch range of pmon_configure_under_test before its inhibit restore."""
    objdump = shutil.which(os.environ.get("N2D_RISCV_OBJDUMP", "riscv64-unknown-elf-objdump"))
    assert objdump is not None, "riscv64-unknown-elf-objdump (or N2D_RISCV_OBJDUMP) required"
    listing = subprocess.run([objdump, "-d", str(elf_path)], check=True,
                             capture_output=True, text=True, timeout=20).stdout
    start = None
    restores = []
    for line in listing.splitlines():
        symbol = re.match(r"([0-9a-f]+) <(\w+)>:", line)
        if symbol:
            if start is not None and symbol.group(2) != "pmon_configure_under_test":
                break
            if symbol.group(2) == "pmon_configure_under_test":
                start = int(symbol.group(1), 16)
            continue
        instruction = re.match(r"\s+([0-9a-f]+):\s+[0-9a-f]+\s+(.*)", line)
        if start is not None and instruction and re.search(
                r"csrw\s+(mcountinhibit|0x320),", instruction.group(2)):
            restores.append(int(instruction.group(1), 16))
    assert start is not None and len(restores) == 2, (start, restores)
    return start, restores[-1]


async def _check_pmon_accessor(dut) -> None:
    """n2d_pmon.h configure stops the counter across its selector and half
    writes, then restores the previous inhibit mask."""
    sw_dir = Path(__file__).resolve().parents[2] / "sw"
    words, provenance, elf_path = compile_c_program(
        "c_pmon_configure", "pmon_configure", (sw_dir,))
    low, high = _configure_window(elf_path)
    cocotb.log.info("PMON accessor image words=%d window=[%#x,%#x) provenance=%s",
                    len(words), low, high, provenance)
    result = await _run(dut, words, stop_cause=3, max_cycles=2048,
                        platform_fetch_window=(low, high, 1 << 12))
    out = [_word(result.memory, 0x80 + 4 * index) for index in range(7)]
    assert out[6] > 0, out          # counter 3 had a count to clear
    assert out[0:4] == [0, 0, 12, 0], out
    assert out[4] == 0x10 and out[5] == 0, out


async def _check_variable_latency_halt_drain(dut) -> None:
    words = (
        encode_i(0x55, 0, 0, 1),
        encode_s(0, 1, 0, 2),
        encode_i(1, 0, 0, 2),
        0x0010_0073,
    )
    result = await _run(
        dut,
        words,
        stop_cause=3,
        max_cycles=192,
        instruction_latency=3,
        data_latency=5,
        instruction_ready_pattern=(0, 0, 1, 0, 1),
        data_ready_pattern=(0, 0, 0, 1),
        halt_on_first_data=True,
    )
    assert result.halt_drain_seen
    assert _word(result.memory, 0) == 0x55
    assert any(item.pc == 8 and item.rd_write_data == 1 for item in result.observations)


@cocotb.test(timeout_time=400, timeout_unit="us")
async def rv32im_architecture_contract(dut) -> None:
    assert int(os.environ["DV_CLOCK_HZ"]) == CLOCK_HZ
    seed = int(os.environ["DV_SEED"])
    maximum = int(os.environ["DV_MAX_CYCLES"])
    assert maximum >= 4096
    cocotb.log.info("RV32IM architectural regression seed=%d max_cycles=%d", seed, maximum)
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    rng = random.Random(seed)
    await _check_m_boundaries(dut, rng)
    await _check_integer_operations(dut)
    await _check_control_memory_system(dut)
    await _check_csr_trap_state(dut)
    await _check_pmon(dut)
    await _check_pmon_accessor(dut)
    await _check_generated_signature(dut)
    await _check_compiled_c_signature(dut)
    await _check_variable_latency_halt_drain(dut)
    await _check_reset_halt_backpressure(dut)
    await _check_divide_halt_reset(dut)
    cocotb.log.info("RV32IM architectural regression PASS seed=%d", seed)
