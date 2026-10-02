"""Hand-encoded Hack program for the system smoke and its 32Kx16 ROM image.

The program exercises every system path the smoke test observes: RAM
destinations and M-source operands, screen words, the FRAME counter, a KBD
poll, UART_TX busy polling with two printed bytes, and a final halt loop.
`rom_image_text()` renders it as the complete `n2a_rom` portable image
(exactly 32768 four-digit hex lines); the tracked copy under `rom_images/`
must equal it (checked by the project tools unit test).
"""
from __future__ import annotations

from ..core.hack_model import (
    CONTROL_A,
    CONTROL_D,
    CONTROL_D_PLUS_A,
    encode_a,
    encode_c,
)

ROM_DEPTH = 32768
ROM_IMAGE_NAME = "hack_smoke_rom.hex"

RAM_SUM = 0
RAM_SUM_PLUS = 1
RAM_FRAME = 2
RAM_KEY = 3
SCREEN_BASE = 0x4000
SCREEN_LAST = 0x5FFF
KBD = 0x6000
UART_TX = 0x6001
FRAME = 0x6002

CONTROL_ONE = 0b111111
CONTROL_MINUS_ONE = 0b111010
CONTROL_M = CONTROL_A  # with use_m=1 the "A" operand is M
CONTROL_D_PLUS_M = CONTROL_D_PLUS_A

PRINT_BYTES = (ord("H"), ord("i"))

# Expected observable results after the program halts.
EXPECTED_RAM = {RAM_SUM: 7, RAM_SUM_PLUS: 10}
EXPECTED_SCREEN = {0: 0x0001, SCREEN_LAST - SCREEN_BASE: 0xFFFF}


def program() -> tuple[int, ...]:
    """Return the ROM words; labels are resolved by hand (see comments)."""
    words: list[int] = []

    def emit(*instructions: int) -> None:
        words.extend(instructions)

    # 0-3: RAM[0] = 7
    emit(encode_a(7), encode_c(CONTROL_A, destination=0b010))        # D=A
    emit(encode_a(RAM_SUM), encode_c(CONTROL_D, destination=0b001))  # M=D
    # 4-9: RAM[1] = RAM[0] + 3 (M-source operand)
    emit(encode_a(RAM_SUM), encode_c(CONTROL_M, destination=0b010, use_m=1))  # D=M
    emit(encode_a(3), encode_c(CONTROL_D_PLUS_A, destination=0b010))          # D=D+A
    emit(encode_a(RAM_SUM_PLUS), encode_c(CONTROL_D, destination=0b001))      # M=D
    # 10-13: SCREEN[0] = 1 ; SCREEN[8191] = -1
    emit(encode_a(SCREEN_BASE), encode_c(CONTROL_ONE, destination=0b001))        # M=1
    emit(encode_a(SCREEN_LAST), encode_c(CONTROL_MINUS_ONE, destination=0b001))  # M=-1
    # 14-17: wait until FRAME != 0  (label frame_wait = 14)
    frame_wait = len(words)
    emit(encode_a(FRAME), encode_c(CONTROL_M, destination=0b010, use_m=1))  # D=M
    emit(encode_a(frame_wait), encode_c(CONTROL_D, jump=0b010))             # D;JEQ
    # 18-19: RAM[2] = FRAME value just read
    emit(encode_a(RAM_FRAME), encode_c(CONTROL_D, destination=0b001))  # M=D
    # 20-23: wait until KBD != 0  (label key_wait = 20)
    key_wait = len(words)
    emit(encode_a(KBD), encode_c(CONTROL_M, destination=0b010, use_m=1))  # D=M
    emit(encode_a(key_wait), encode_c(CONTROL_D, jump=0b010))             # D;JEQ
    # 24-25: RAM[3] = key code
    emit(encode_a(RAM_KEY), encode_c(CONTROL_D, destination=0b001))  # M=D
    # print each byte: wait while UART busy, then write it
    for byte in PRINT_BYTES:
        busy_wait = len(words)
        emit(encode_a(UART_TX), encode_c(CONTROL_M, destination=0b010, use_m=1))  # D=M
        emit(encode_a(busy_wait), encode_c(CONTROL_D, jump=0b101))                # D;JNE
        emit(encode_a(byte), encode_c(CONTROL_A, destination=0b010))              # D=A
        emit(encode_a(UART_TX), encode_c(CONTROL_D, destination=0b001))           # M=D
    # halt loop
    halt = len(words)
    emit(encode_a(halt), encode_c(CONTROL_D, jump=0b111))  # 0;JMP (D irrelevant)
    return tuple(words)


def halt_address() -> int:
    return len(program()) - 2


def key_wait_address() -> int:
    return 20


def rom_image_text() -> str:
    words = program()
    assert len(words) <= ROM_DEPTH
    padded = words + (0,) * (ROM_DEPTH - len(words))
    return "".join(f"{word:04x}\n" for word in padded)
