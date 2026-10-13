# Hack computer verification

## Strategy

Tests drive public ports of product modules or fixtures in
[`dv/system/`](../../../../src/nand2tetris/dv/system/) against the
[system HAS](HAS.md) and [`hack_model.py`](../../../../src/nand2tetris/dv/core/hack_model.py)
encoders. Python never loops per clock: stimulus (including UART bytes from
`uart_stimulus.py`) is `Timer`- and edge-paced and frame checks accumulate in
simulation. [`targets.json`](../../../../src/nand2tetris/cfg/targets.json) sets
seed, bound and timeout; tests are directed.

## Test map

| Target | Top | Checks |
| --- | --- | --- |
| `hack_cpu_step_enable` | `hack_cpu` | Held and stepped retirement ([core DV](../core/DV.md)). `hack_alu`, `hack_cpu_step`, `hack_program_smoke` keep their coverage. |
| `hack_ps2_keys` | `hack_ps2_keys` | Letters; shift made before and released before the key; digits and shifted symbols; backslash and shifted quote (the numerically spelled codes); space, Enter, backspace, Esc, F1, unmapped key; E0 arrows/delete, keypad Enter; two keys held; typematic repeat; ignored parity-error frame. Inject port: make, F0 break, E0 arrows, shift+digit, physical make released by injected break, physical frame refusing a same-cycle offer (`inject_ready_o` low) and winning. |
| `hack_jtag_keys` | `hack_jtag_keys_fixture` | Common [JTAG endpoint](../../common/jtag/DV.md) with `hack_ps2_keys` as in `hack_de2_115`; `tools/jtag` translation supplies make/break: `a`, `A`, four arrows and Enter hold the right KBD code and release to 0; a hub-padded command (seven junk bits) with make and break leaves nothing held. |
| `hack_uart_mmio` | `hack_uart_mmio` | Busy rises on write and clears after the frame; a bridge byte with a CPU write goes first with busy high, then the CPU byte; a bridge byte offered while a CPU byte is pending still goes first. `tx_o` decoded at 115200. |
| `hack_vga` | `hack_vga_fixture` | Per frame: visible clocks 640x480, hsync-low 525x96, vsync-low 2x800, white-pixel count, first/last white and coordinate sums. A four-word pattern pins origin (64, 112), far corner (575, 367), LSB-first order and a mid-screen run; FRAME counts frames. |
| `hack_system_smoke` | `hack_system_fixture` | Smoke ROM `rom_images/hack_smoke_rom.hex` (equal to [`hack_smoke_program.py`](../../../../src/nand2tetris/dv/system/hack_smoke_program.py)): A- and M-source RAM writes, two screen words, FRAME wait, KBD poll, two busy-polled prints, halt. PS/2 `a` injected, UART captured; debug-port peeks of every I/O word and a reserved word, pokes read back; key release returns KBD to 0. With stall held through reset, debug writes are ignored, words kept, PC and FRAME 0, then debug writes work. |
| `hack_uart_bridge` | `hack_system_fixture` | [`hack_uart.py`](../../../../src/nand2tetris/tools/hack_uart.py) encoders from the host side. Stray byte ignored; peek/poke RAM and SCREEN; KBD, FRAME and reserved read 0 before the first frame; blocks of three RAM, three SCREEN and one word, and from `0x7FFE` wrapping to RAM 0; zero count sends nothing. Peeks and a four-word block around PS/2 `a` presses keep response bytes consecutive with `H`/`i` prints in order. UART_TX poke: `'K'` then the byte. After halt KBD tracks the key, memory holds, FRAME advances. A poke truncated after byte four plus a 100-bit pause, then a full poke: one `'K'`, only the second word written; a truncated block is dropped; a 20-bit pause stays within the limit. Reset mid-poke: no response or write, program restarts, next peek works. |
| `hack_chip_smoke` | `hack_chip_fixture` | The ASIC chip top [`hack_chip`](HAS.md#asic-chip) with the IHP SRAM backends over the DV macro models and the pad models of `src/common/dv/pads/`; an asynchronous program memory on the program pads holds the smoke ROM. All at the pins: bridge peeks of the program's RAM (A- and M-sourced) and screen words, pokes and a three-word block of the screen CPU copy, KBD, FRAME and reserved words; one complete VGA frame after the last screen write whose white-pixel count, first and last pixel and coordinate sums equal the written words (the 2P scan replica); FRAME wait and KBD poll followed on the program-address pads; PS/2 `a` makes the program print `Hi` and halt; KBD tracks press and release. `write_edge_word_reaches_cpu`/`_bridge` assertions active (a CPU stepping after a write edge fails at once). About 0.9 million clocks. |
| `hack_tetris` | `hack_tetris_fixture` | ROM built fresh from [`sw/tetris`](../../../../src/nand2tetris/sw/tetris/) and [`sw/os`](../../../../src/nand2tetris/sw/os/) by [`tetris_sim.py`](../../../../src/nand2tetris/tools/tetris_sim.py) (only runtime input of a generated one-target registry; nothing tracked). Rising `capture_i` writes the next full frame from `vga_*` to `hack_frame_<n>.pbm` and raises `capture_done_o`; PNGs go to `png/`. After poking seed and gravity and the title, captures follow spawn, three frames of period-1 gravity, a left arrow (E0 make one frame, E0 F0 break) and a right arrow. Checks: white only in the window at (64, 112), border, I piece at columns 3-6 of row 0, lower after gravity, 2-5 after left, 3-6 after right on that row, UART exactly `TETRIS` and newline. About 20 frames, 8.37 million clocks, 0.335 s simulated; the PNGs are the evidence. |

## Tool and image tests

`test_hack_uart.py` covers the protocol codecs, client, CLI and screen readout
over a fake transport (partial reads, a known 8192-word bitmap decoded to
512x256 rows and an exact PNG, a short block failing without PNG).
`test_nand2tetris_targets.py` pins the smoke ROM to its generator and the
`n2a_rom` contract and checks `hack_tetris` tracks no image. `tetris_sim.py`
needs two fresh `workdir/` directories.

```text
python3 tools/build/build.py test <target>   # each target above except hack_tetris
python3 -m src.nand2tetris.tools.tetris_sim --target hack_tetris \
  --output workdir/n2t/hack_tetris/prepare --workdir workdir/n2t/hack_tetris/sim
python3 tools/style/rtl_style.py check --project nand2tetris
python3 -m unittest src/nand2tetris/tools/tests/test_nand2tetris_targets.py
python3 -m unittest src/nand2tetris/tools/tests/test_hack_uart.py
```
