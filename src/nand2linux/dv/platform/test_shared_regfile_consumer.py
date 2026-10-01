import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


CLOCK_HZ = 25_000_000
CLOCK_PERIOD_NS = 1_000_000_000 // CLOCK_HZ
WORD_MASK = 0xFFFF_FFFF


class RegisterStateModel:
    def __init__(self) -> None:
        self.words = [0] * 32

    def reset(self) -> None:
        self.words = [0] * 32

    def write(self, valid: int, index: int, data: int) -> None:
        if valid and index != 0:
            self.words[index] = data & WORD_MASK

    def read(self, index: int) -> int:
        return 0 if index == 0 else self.words[index]


def _required_nonnegative_integer(name: str) -> int:
    value = int(os.environ[name])
    assert value >= 0, f"{name} must be non-negative, observed={value}"
    return value


async def _check_observations(
    dut, model: RegisterStateModel, index_a: int, index_b: int, context: str
) -> None:
    dut.observe_a_index_i.value = index_a
    dut.observe_b_index_i.value = index_b
    await Timer(1, unit="ps")
    observed_a = int(dut.observe_a_data_o.value)
    observed_b = int(dut.observe_b_data_o.value)
    expected_a = model.read(index_a)
    expected_b = model.read(index_b)
    assert observed_a == expected_a, (
        f"{context} observe_a index={index_a} expected=0x{expected_a:08x} "
        f"observed=0x{observed_a:08x}"
    )
    assert observed_b == expected_b, (
        f"{context} observe_b index={index_b} expected=0x{expected_b:08x} "
        f"observed=0x{observed_b:08x}"
    )


@cocotb.test(timeout_time=5, timeout_unit="us")
async def shared_regfile_consumer_smoke(dut) -> None:
    clock_hz = _required_nonnegative_integer("DV_CLOCK_HZ")
    max_cycles = _required_nonnegative_integer("DV_MAX_CYCLES")
    seed = _required_nonnegative_integer("DV_SEED")
    assert clock_hz == CLOCK_HZ, (
        f"clock contract mismatch: expected={CLOCK_HZ} observed={clock_hz}"
    )
    assert max_cycles >= 5, f"cycle budget too small: required=5 observed={max_cycles}"

    model = RegisterStateModel()
    cycles = 0

    async def active_edge() -> None:
        nonlocal cycles
        cycles += 1
        assert cycles <= max_cycles, (
            f"cycle bound exceeded: cycle={cycles} maximum={max_cycles}"
        )
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        await Timer(1, unit="ps")

    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    dut.rst_i.value = 1
    dut.state_update_valid_i.value = 0
    dut.state_update_index_i.value = 0
    dut.state_update_data_i.value = 0
    dut.observe_a_index_i.value = 0
    dut.observe_b_index_i.value = 0

    await active_edge()
    await active_edge()
    model.reset()
    await _check_observations(dut, model, 0, 9, "reset")

    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 0
    dut.state_update_valid_i.value = 1
    dut.state_update_index_i.value = 0
    dut.state_update_data_i.value = WORD_MASK
    await active_edge()
    model.write(1, 0, WORD_MASK)
    await _check_observations(dut, model, 0, 0, "x0 write suppression")

    destination = 9
    value = 0xA5A5_5A5A
    await FallingEdge(dut.clk_i)
    dut.state_update_valid_i.value = 1
    dut.state_update_index_i.value = destination
    dut.state_update_data_i.value = value
    await _check_observations(
        dut, model, destination, destination, "ordinary update before edge"
    )
    await active_edge()
    model.write(1, destination, value)
    await _check_observations(
        dut, model, destination, destination, "ordinary update after edge"
    )

    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 1
    dut.state_update_valid_i.value = 1
    dut.state_update_index_i.value = destination
    dut.state_update_data_i.value = 0x1234_5678
    await active_edge()
    model.reset()
    await _check_observations(dut, model, destination, 0, "reset priority")

    cocotb.log.info(
        "nand2linux shared register-file consumer passed seed=%d cycles=%d",
        seed,
        cycles,
    )
