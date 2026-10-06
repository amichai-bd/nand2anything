# Hack computer high-level architecture

This is the **Hack checkpoint** system contract: the complete Hack computer
running in Verilator simulation. The
[project architecture](../../../project/architecture.md) owns the Tetris
destination; the [core HAS](../core/HAS.md) owns the CPU and ALU this system
composes. The [MAS](MAS.md) owns the implementation and the [DV plan](DV.md)
owns verification. The Hack toolchain, Jack OS and the board top are
separate deliverables that consume this contract.

## System

`hack_computer` ([`hack_computer.sv`](../../../../src/nand2tetris/rtl/system/hack_computer.sv))
is the Hack computer: `hack_cpu`, a 32Kx16 instruction ROM, 16Kx16 RAM, an
8Kx16 screen RAM scanned out as 640x480 VGA, a PS/2 keyboard decoder, a UART
transmitter register, a frame counter and the UART debug bridge through
which a host peeks and pokes the data space. It runs from one 25 MHz clock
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
received by the common [`n2a_ps2_rx`](../../common/ps2/HAS.md). The
`scan_inject_*` port offers one further set-2 scan byte per cycle
(`scan_inject_valid_i`, `scan_inject_byte_i`, taken when `scan_inject_ready_o`
is high in that cycle) into the same decoder: on the DE2-115 the common
[Virtual JTAG keyboard endpoint](../../common/jtag/HAS.md) drives it, so host
scan codes typed over the USB-Blaster cable are indistinguishable from a
physical keyboard. A physical frame completing in the offered cycle wins and
refuses the offer; the endpoint resubmits the refused byte. Simulation tops
may tie the port off. KBD holds the Hack code of the key currently held and 0
when none is held. The last key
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

## UART debug bridge

`uart_rx_i` receives host commands at the UART_TX rate and framing (115200
baud, 8-N-1, common [`n2a_uart_rx`](../../common/uart/HAS.md)); responses
leave on `uart_tx_o`. Fields are bytes; 16-bit fields are big-endian.

| Command | Bytes from the host | Response |
| --- | --- | --- |
| peek | `'R'` `addr_hi` `addr_lo` | `data_hi` `data_lo`: the word at the address. |
| poke | `'W'` `addr_hi` `addr_lo` `data_hi` `data_lo` | `'K'` after the write has landed. |
| block read | `'B'` `addr_hi` `addr_lo` `count_hi` `count_lo` | `count` words from the address upwards, `data_hi` `data_lo` each, `2 * count` bytes. |

The address field carries the 15-bit word address of the memory map above;
its bit 15 is ignored. A block read advances the address by one word per
response and wraps from `0x7FFF` to `0x0000`; a count of zero reads nothing
and sends no response. The whole 8K-word screen is one block read of
16384 bytes, about 1.4 s at 115200 baud. Any other byte received while the
bridge waits for a command is ignored, and a byte with a framing error is
dropped. A command
whose next byte has not arrived within 32 bit periods (`IDLE_LIMIT_BITS`,
about 0.28 ms) of the previous one is abandoned without a response and
without an access, and the bridge waits for a new command. A host therefore
sends each command's bytes back to back and resynchronises after a missing
response by pausing longer than that limit and sending a complete command;
the retry is never completed by the remains of the earlier one. Bytes that
arrive while a command is being executed are also ignored: the host waits
for each response before sending the next command.

Each peek or poke performs exactly one data-space access, and a block read
one access per word, through the memory map above including KBD, UART_TX
and FRAME, while the CPU is held between two instructions: the CPU loses
one cycle per word accessed and otherwise keeps its timing; between the
words of a block it runs freely while the previous word is on the line. The
response has priority on the shared transmitter over UART_TX prints: a
pending print byte waits, with busy staying high, and is never dropped. A
print byte already being transmitted completes first, so the host sees it
before the response; the response bytes, all `2 * count` of a block, are
consecutive.
Peek and poke of the UART_TX word work like CPU accesses: a poke queues the
low byte for transmission after the `'K'`.

Reset drops a partly received command, or a block read in progress, and
never lands a write; the receiver then waits for a new command. `uart_rx_i` high leaves the CPU and
transmitter entirely to software.

## Debug hook

The bridge reaches the data space through the system's debug hook, which the
top also exposes as an external port group for simulation observation:

| Port | Direction | Width | Contract |
| --- | --- | ---: | --- |
| `dbg_stall_i` | input | 1 | While high, the CPU does not start another instruction; an instruction already in phase 1 completes first. |
| `dbg_stalled_o` | output | 1 | High exactly while the CPU is held between instructions, by this port or by the bridge. The data port belongs to the debug side only then. |
| `dbg_address_i` | input | 15 | Data-space address read on every rising edge while stalled. |
| `dbg_read_data_o` | output | 16 | The word at the address presented at the previous rising edge (one-cycle read latency, same decode as the CPU). |
| `dbg_write_i` | input | 1 | Writes `dbg_write_data_i` to `dbg_address_i` at the rising edge, when stalled. |
| `dbg_write_data_i` | input | 16 | Write data. |
| `dbg_tx_valid_i`, `dbg_tx_byte_i` | input | 1, 8 | Byte to transmit; accepted at a rising edge with `dbg_tx_ready_o` high. |
| `dbg_tx_ready_o` | output | 1 | High when the transmitter can accept a byte from this port. |

Debug bytes have priority on the shared transmitter exactly as bridge
responses do. The bridge has priority over the external port: while the
bridge holds a stall, the data port carries its access and
`dbg_read_data_o` returns its word; while it offers a byte,
`dbg_tx_ready_o` is low. The external port is meant for use while the
bridge is idle (`uart_rx_i` high). The VGA scanout and the FRAME counter
keep running while the CPU is stalled. `pc_o` exposes the current PC for
observation; `dbg_stall_i` low and `dbg_tx_valid_i` low leave the hook to
the bridge.

## Invalid and unknown inputs

`dbg_stall_i` and `uart_rx_i` must be known. Unknown CPU inputs are excluded
by the core contract while stepping. A debug write while not stalled is
ignored (the data port belongs to the CPU), and a debug write while `rst_i`
is high is ignored like every other write; `dbg_stall_i` may stay high
through reset and the CPU is then held at PC 0 afterwards.

## Acceptance

- The composition and each block compile warning-free under Verilator
  `--Wall --timing --assert` and pass the [DV plan](DV.md) targets.
- The memory map, two-clock timing, screen mapping, key codes and UART
  register behave exactly as above.
- A bounded ROM program observes RAM, SCREEN, KBD, FRAME and UART_TX through
  the public ports and the debug hook.
- A host peeks, pokes and block-reads RAM, SCREEN, KBD, FRAME and UART_TX over UART while
  the program runs and prints, with the protocol and priority above.
