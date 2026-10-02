# Hack computer high-level architecture

This is the **Hack checkpoint** system contract: the complete Hack computer
running in Verilator simulation. The
[project architecture](../../../project/architecture.md) owns the Tetris
destination; the [core HAS](../core/HAS.md) owns the CPU and ALU this system
composes. The [MAS](MAS.md) owns the implementation and the [DV plan](DV.md)
owns verification. The Hack toolchain, Jack OS, the UART debug bridge and the
board top are separate deliverables that consume this contract.

## System

`hack_computer` ([`hack_computer.sv`](../../../../src/nand2tetris/rtl/system/hack_computer.sv))
is the Hack computer: `hack_cpu`, a 32Kx16 instruction ROM, 16Kx16 RAM, an
8Kx16 screen RAM scanned out as 640x480 VGA, a PS/2 keyboard decoder, a UART
transmitter register and a frame counter. It runs from one 25 MHz clock
with a synchronous active-high reset `rst_i`, which clears every register
except RAM, screen and ROM contents. Reset holds the CPU at PC 0 and
suppresses every memory write.

## Memory map

The shared n2t system contract (memory map, key codes, FRAME rate, ROM image
format) is owned by the
[software tools specification](../../../tools/n2t-sw/SPEC.md#system-contract);
this page states how the RTL realises it. The CPU and the debug port address
one 15-bit data space:

| Address | Name | Read | Write |
| --- | --- | --- | --- |
| `0x0000`-`0x3FFF` | RAM | 16Kx16 word | 16Kx16 word |
| `0x4000`-`0x5FFF` | SCREEN | 8Kx16 word | 8Kx16 word |
| `0x6000` | KBD | Hack key code of the key held, 0 for none | ignored |
| `0x6001` | UART_TX | bit 0 = busy, other bits 0 | low byte is transmitted |
| `0x6002` | FRAME | completed VGA frames since reset, modulo 2^16 | ignored |
| `0x6003`-`0x7FFF` | reserved | 0 | ignored |

The ROM is a separate 32Kx16 space read by PC. Its image is the common
`n2a_rom` portable `$readmemh` word image defined by
[`tools/build/rom_image.py`](../../../../tools/build/rom_image.py): exactly
32768 lines of four hex digits. `ROM_INIT_FILE` names the image and
`ROM_INIT_PLUSARG_FORMAT` optionally selects it by simulation plusarg, both
passed through unchanged to the
[common ROM contract](../../common/memory/SHARED_CONTRACTS.md#synchronous-rom-with-initial-contents).

## Instruction timing

The CPU retires one instruction every two clocks. Phase 0 presents PC to the
ROM and A to the data space; both are registered reads. Phase 1 executes the
instruction with the fetched word and the fetched M operand: memory writes
land and A, D and PC update at its edge. Every data read therefore returns
the word selected at one rising edge on the following cycle, for the CPU and
the debug port alike. A read at the same edge as a write to the same address
returns the old word.

Standard VGA timing at 25 MHz gives 420000 clocks per frame, so FRAME
advances every 210000 instructions while the CPU is not stalled; the Python
emulator uses the same ratio.

## Screen and VGA

SCREEN holds the 512x256 one-bit Hack screen: 32 words per row, row `y` at
words `32*y` to `32*y+31`, bit 0 of each word the leftmost of its 16 pixels.
A set bit is white, a clear bit black. The screen is shown letterboxed in a
640x480 raster with its top-left pixel at VGA (64, 112); the surround is
black.

| Port | Width | Contract |
| --- | ---: | --- |
| `vga_r_o`, `vga_g_o`, `vga_b_o` | 8 each | `0xFF` for a white pixel, `0x00` otherwise and whenever blanked. |
| `vga_hs_o`, `vga_vs_o` | 1 | Active-low sync per the common 640x480 [VGA timing](../../common/vga/HAS.md) (96 clocks, 2 lines). |
| `vga_blank_o` | 1 | High outside the 640x480 visible region. |

The six outputs are mutually aligned: the colour on a clock belongs to the
raster position whose sync and blank state is on the same clock.

## Keyboard

`ps2_clk_i` and `ps2_data_i` are a PS/2 keyboard in scan-code set 2,
received by the common [`n2a_ps2_rx`](../../common/ps2/HAS.md). KBD holds the
Hack code of the key currently held and 0 when none is held. The last key
made wins; releasing it returns 0 even when another key remains pressed;
releasing a key that is not the reported one changes nothing. Shift
(`0x12`, `0x59`) selects the shifted code of the held key and is never
itself reported. Frames with parity or stop errors are ignored.

Hack key codes: printable ASCII for letters (lowercase, uppercase with
shift), digits and punctuation with their US shifted symbols, space 32;
128 newline (Enter, keypad Enter), 129 backspace, 130 left, 131 up,
132 right, 133 down, 134 home, 135 end, 136 page up, 137 page down,
138 insert, 139 delete, 140 escape, 141-152 F1-F12. Other keys are held as
code 0.

## UART transmitter

UART_TX drives `uart_tx_o` through the common
[`n2a_uart_tx`](../../common/uart/HAS.md) at 115200 baud (217 clocks per
bit, 8-N-1). A write stores the low byte in a single holding register; busy
reads 1 from that write until the byte's stop bit has completed. Software
polls busy before writing: a write while busy replaces the pending byte.

## Debug hook

The UART debug bridge (a separate deliverable) uses two port groups:

| Port | Direction | Width | Contract |
| --- | --- | ---: | --- |
| `dbg_stall_i` | input | 1 | While high, the CPU does not start another instruction; an instruction already in phase 1 completes first. |
| `dbg_stalled_o` | output | 1 | High exactly while the CPU is held between instructions. The data port belongs to the debug side only then. |
| `dbg_address_i` | input | 15 | Data-space address read on every rising edge while stalled. |
| `dbg_read_data_o` | output | 16 | The word at the address presented at the previous rising edge (one-cycle read latency, same decode as the CPU). |
| `dbg_write_i` | input | 1 | Writes `dbg_write_data_i` to `dbg_address_i` at the rising edge, when stalled. |
| `dbg_write_data_i` | input | 16 | Write data. |
| `dbg_tx_valid_i`, `dbg_tx_byte_i` | input | 1, 8 | Bridge byte to transmit; accepted at a rising edge with `dbg_tx_ready_o` high. |
| `dbg_tx_ready_o` | output | 1 | High when the transmitter can accept a byte. |

Bridge bytes have priority on the shared transmitter: a pending CPU byte
waits, with busy staying high, and is never dropped. Debug reads and writes
go through the memory map above, including KBD, UART_TX and FRAME. The
VGA scanout and the FRAME counter keep running while the CPU is stalled.
`pc_o` exposes the current PC for observation; `dbg_stall_i` low and
`dbg_tx_valid_i` low leave the CPU and transmitter entirely to software.

## Invalid and unknown inputs

`dbg_stall_i` must be known. Unknown CPU inputs are excluded by the core
contract while stepping. A debug write while not stalled is ignored (the
data port belongs to the CPU), and a debug write while `rst_i` is high is
ignored like every other write; `dbg_stall_i` may stay high through reset
and the CPU is then held at PC 0 afterwards.

## Acceptance

- The composition and each block compile warning-free under Verilator
  `--Wall --timing --assert` and pass the [DV plan](DV.md) targets.
- The memory map, two-clock timing, screen mapping, key codes and UART
  register behave exactly as above.
- A bounded ROM program observes RAM, SCREEN, KBD, FRAME and UART_TX through
  the public ports and the debug hook.
