from dataclasses import dataclass


MASK16 = 0xFFFF
MASK15 = 0x7FFF


@dataclass(frozen=True)
class HackState:
    a: int = 0
    d: int = 0
    pc: int = 0


@dataclass(frozen=True)
class MemoryWrite:
    enable: int
    address: int
    data: int


def encode_a(value: int) -> int:
    assert 0 <= value <= MASK15
    return value


def encode_c(controls: int, destination: int = 0, jump: int = 0, *, use_m: int = 0) -> int:
    assert 0 <= controls < 64
    assert 0 <= destination < 8
    assert 0 <= jump < 8
    assert use_m in (0, 1)
    return 0xE000 | (use_m << 12) | (controls << 6) | (destination << 3) | jump


def alu_reference(x: int, y: int, controls: int) -> tuple[int, int, int]:
    zx, nx, zy, ny, function_add, negate = (
        (controls >> shift) & 1 for shift in range(5, -1, -1)
    )
    x_value = 0 if zx else x & MASK16
    y_value = 0 if zy else y & MASK16
    if nx:
        x_value = (~x_value) & MASK16
    if ny:
        y_value = (~y_value) & MASK16
    result = (x_value + y_value) & MASK16 if function_add else x_value & y_value
    if negate:
        result = (~result) & MASK16
    return result, int(result == 0), (result >> 15) & 1


def jump_is_taken(jump: int, zero: int, negative: int) -> bool:
    return (
        False,
        not negative and not zero,
        bool(zero),
        not negative,
        bool(negative),
        not zero,
        bool(negative or zero),
        True,
    )[jump]


def step(
    state: HackState, instruction: int, memory_read_data: int = 0, *, reset: bool = False
) -> tuple[HackState, MemoryWrite]:
    if reset:
        return HackState(), MemoryWrite(0, state.a & MASK15, 0)
    if not instruction & 0x8000:
        return (
            HackState(instruction & MASK15, state.d, (state.pc + 1) & MASK15),
            MemoryWrite(0, state.a & MASK15, 0),
        )

    controls = (instruction >> 6) & 0x3F
    destination = (instruction >> 3) & 0x7
    jump = instruction & 0x7
    operand_y = memory_read_data if instruction & 0x1000 else state.a
    result, zero, negative = alu_reference(state.d, operand_y, controls)
    next_a = result if destination & 0b100 else state.a
    next_d = result if destination & 0b010 else state.d
    next_pc = state.a & MASK15 if jump_is_taken(jump, zero, negative) else (state.pc + 1) & MASK15
    write = MemoryWrite(int(bool(destination & 0b001)), state.a & MASK15, result)
    return HackState(next_a, next_d, next_pc), write


# Canonical six-bit Hack ALU controls used by the owned smoke program and DV.
CONTROL_ZERO = 0b101010
CONTROL_D = 0b001100
CONTROL_A = 0b110000
CONTROL_D_PLUS_A = 0b000010
CONTROL_D_MINUS_A = 0b010011


def smoke_program() -> tuple[int, ...]:
    return (
        encode_a(2),
        encode_c(CONTROL_A, destination=0b010),       # D=A
        encode_a(3),
        encode_c(CONTROL_D_PLUS_A, destination=0b010),  # D=D+A
        encode_a(8),
        encode_c(CONTROL_D, jump=0b001),             # D;JGT
        encode_a(6),
        encode_c(CONTROL_ZERO, jump=0b111),          # fail loop
        encode_a(0),
        encode_c(CONTROL_D, destination=0b001),      # M=D
        encode_a(10),
        encode_c(CONTROL_ZERO, jump=0b111),          # pass loop
    )
