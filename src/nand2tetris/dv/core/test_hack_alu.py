import itertools
import os

import cocotb
from cocotb.triggers import Timer


MASK = 0xFFFF
OPERANDS = (
    0x0000,
    0xFFFF,
    0x0001,
    0xFFFE,
    0x7FFF,
    0x8000,
    0x5555,
    0xAAAA,
)
CONTROL_WORDS = tuple(itertools.product((0, 1), repeat=6))
TRANSACTION_COUNT = len(OPERANDS) * len(OPERANDS) * len(CONTROL_WORDS)


def hack_alu_reference(
    x: int,
    y: int,
    zx: int,
    nx: int,
    zy: int,
    ny: int,
    function_add: int,
    negate_output: int,
) -> tuple[int, int, int]:
    x_value = 0 if zx else x
    if nx:
        x_value = (~x_value) & MASK

    y_value = 0 if zy else y
    if ny:
        y_value = (~y_value) & MASK

    if function_add:
        result = (x_value + y_value) & MASK
    else:
        result = x_value & y_value
    if negate_output:
        result = (~result) & MASK

    return result, int(result == 0), (result >> 15) & 1


def _required_nonnegative_integer(name: str) -> int:
    value = int(os.environ[name])
    assert value >= 0, f"{name} must be non-negative, observed={value}"
    return value


@cocotb.test(timeout_time=10, timeout_unit="us")
async def test_all_controls(dut) -> None:
    clock_hz = _required_nonnegative_integer("DV_CLOCK_HZ")
    max_transactions = _required_nonnegative_integer("DV_MAX_CYCLES")
    seed = _required_nonnegative_integer("DV_SEED")
    assert clock_hz == 25_000_000, (
        f"clock contract mismatch: expected=25000000 observed={clock_hz}"
    )
    assert max_transactions >= TRANSACTION_COUNT, (
        f"transaction bound too small: required={TRANSACTION_COUNT} "
        f"observed={max_transactions}"
    )
    cocotb.log.info(
        "Hack ALU directed check seed=%d controls=%d operand_pairs=%d "
        "transactions=%d",
        seed,
        len(CONTROL_WORDS),
        len(OPERANDS) * len(OPERANDS),
        TRANSACTION_COUNT,
    )

    transaction = 0
    for x, y in itertools.product(OPERANDS, repeat=2):
        for zx, nx, zy, ny, function_add, negate_output in CONTROL_WORDS:
            transaction += 1
            assert transaction <= max_transactions, (
                f"transaction bound exceeded: transaction={transaction} "
                f"maximum={max_transactions}"
            )

            dut.x_i.value = x
            dut.y_i.value = y
            dut.zx_i.value = zx
            dut.nx_i.value = nx
            dut.zy_i.value = zy
            dut.ny_i.value = ny
            dut.f_i.value = function_add
            dut.no_i.value = negate_output
            await Timer(1, unit="ns")

            expected = hack_alu_reference(
                x, y, zx, nx, zy, ny, function_add, negate_output
            )
            observed = (
                int(dut.out_o.value),
                int(dut.zr_o.value),
                int(dut.ng_o.value),
            )
            assert observed == expected, (
                f"transaction={transaction} x=0x{x:04x} y=0x{y:04x} "
                f"controls=(zx={zx},nx={nx},zy={zy},ny={ny},"
                f"f={function_add},no={negate_output}) "
                f"expected=(out=0x{expected[0]:04x},zr={expected[1]},"
                f"ng={expected[2]}) "
                f"observed=(out=0x{observed[0]:04x},zr={observed[1]},"
                f"ng={observed[2]})"
            )

    assert transaction == TRANSACTION_COUNT
