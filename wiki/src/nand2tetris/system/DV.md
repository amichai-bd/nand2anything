# Hack computer design-verification plan

## Oracle boundary

Tests drive and observe public ports of the product modules or of
simulation-only fixtures in
[`src/nand2tetris/dv/system/`](../../../../src/nand2tetris/dv/system/).
Expected values come from this contract and the Python encoders of the core
[`hack_model.py`](../../../../src/nand2tetris/dv/core/hack_model.py); no
test reads generated Verilator internals. Python never loops per clock:
stimulus is paced with `Timer` and edge triggers, including host-side UART
bytes, and whole-frame checks are accumulated in simulation.

All targets are declared in
[`src/nand2tetris/cfg/targets.json`](../../../../src/nand2tetris/cfg/targets.json)
with explicit seed, cycle bound and process timeout. The tests are directed;
the seed is printed for uniformity.

## Targets

| Target | Top | Checks |
| --- | --- | --- |
| `hack_cpu_step_enable` | `hack_cpu` | With `step_i` low A, D, PC hold and the M write is suppressed across A-loads, an M-source write and a jump; with `step_i` high each presented instruction retires once. See the [core DV plan](../core/DV.md). |
| `hack_ps2_keys` | `hack_ps2_keys` | PS/2 device-side frames paced by `Timer`: letters, shift (made before and released before the key), digits and shifted symbols, backslash and shifted quote (the two codes the decoder spells numerically because Quartus rejects their string escapes), space, Enter, backspace, Esc, F1, an unmapped key, E0 arrows/delete, keypad Enter, two keys held, typematic repeat, and a parity-error frame that is ignored. Then the inject port: injected make, F0 break, E0 arrows, shift+digit, a physical make released by an injected break, and a physical frame completing while a byte is offered refusing the offer (`inject_ready_o` low) and winning the cycle. |
| `hack_jtag_keys` | `hack_jtag_keys_fixture` | The common [JTAG keyboard endpoint](../../common/jtag/DV.md) composed with `hack_ps2_keys` as wired in `hack_de2_115` (no vendor primitive). The common `Bench` drives the TAP and the shared host translation (`tools/jtag`) supplies each key's make/break codes: `a`, `A`, the four arrows and Enter each hold the right KBD code and release to 0; a hub-padded command (seven junk bits) carrying make and break leaves nothing held. |
| `hack_uart_mmio` | `hack_uart_mmio` | busy rises on write and clears after the frame; a bridge byte presented with a CPU write is sent first while busy stays high and the CPU byte follows; a bridge byte offered while a CPU byte is pending still goes first. A `Timer`-paced capture decodes `tx_o` at 115200 baud. |
| `hack_vga` | `hack_vga_fixture` | The fixture (screen RAM filled through port A plus simulation-side counters) publishes, per complete frame: visible clocks 640x480, hsync-low clocks 525x96, vsync-low clocks 2x800, the white-pixel count, first/last white positions and coordinate sums. A four-word pattern pins the letterbox origin (64, 112), the far corner (575, 367), LSB-first bit order and a mid-screen run; FRAME counts frames. |
| `hack_uart_bridge` | `hack_system_fixture` | The product top with the smoke ROM, driven from the host side of the UART at 115200-baud bit timing (`uart_stimulus.py`, `Timer`-paced) with the command encoders of the host helper [`hack_uart.py`](../../../../src/nand2tetris/tools/hack_uart.py). While the program waits for its first frame: a stray byte is ignored, the RAM it wrote is peeked, RAM and SCREEN words are poked and peeked back, KBD reads 0, FRAME reads 0 and a reserved word reads 0; block reads return three poked RAM words, three SCREEN words, one word, and a block from `0x7FFE` that wraps to RAM word 0 (`0`, `0`, the program's sum), while a zero count sends nothing and the next peek works. After the program reaches its KBD poll: FRAME and the frame the program saw. A peek sent around the PS/2 `a` press interleaves with the `H`/`i` prints: the two response bytes are consecutive and both prints still arrive in order. A poke of UART_TX returns `'K'` and then transmits the byte. After the halt: KBD follows the key and its release, RAM, the scratch word and the screen words hold their values, and FRAME advances across one more frame. A poke truncated after its fourth byte followed by a 100-bit-period pause and a complete poke of the next word: no response to the fragment, exactly one `'K'`, the first word unchanged and the second written (the retry's `'W'` is not taken as the fragment's last byte); a block command truncated before its count is likewise dropped and a complete block then reads both words; a 20-bit-period pause after the second byte of a poke stays within the limit and the poke lands. A reset after the fourth byte of a poke drops it: no response, no write, RAM kept, the program restarts and the next peek works. After the restart, a four-word block read sent around a second `a` press interleaves with the `H`/`i` prints: the eight block bytes are consecutive and both prints still arrive in order. |
| `hack_tetris` | `hack_tetris_fixture` | The product top with the Tetris ROM built from [`sw/tetris`](../../../../src/nand2tetris/sw/tetris/) and [`sw/os`](../../../../src/nand2tetris/sw/os/) by the adapter [`tetris_sim.py`](../../../../src/nand2tetris/tools/tetris_sim.py) (a fresh `n2t_build.py` run; the image is the only runtime input of a generated one-target registry, nothing generated is tracked) plus a simulation-side frame grabber: a rising edge of `capture_i` records the next complete 640x480 frame from the product's own `vga_*` outputs to `hack_frame_<n>.pbm` in the simulation directory (plain PBM, sixteen pixels per write) and raises `capture_done_o`. The test pokes the game's seed and gravity words through the debug port after reset, waits for the UART title, then captures and converts to PNG under the cocotb test directory's `png/` the frames after spawn, after three frames of one-frame gravity, after a PS/2 left arrow (E0 make, held one frame, E0 F0 break) and after a right arrow. The spawn capture is the post-title wait: it records the next full frame after the following vsync, so a further idle frame only duplicated it. Three frames at period 1 are enough for one drop (the first step only shortens the countdown); the earlier six frames at period 2 dropped the same I three rows and the check is only that the row is lower. One frame of make and one of break each contain a game step, because capture returns at the vsync just before that step; a second idle frame on each edge repeated the same sample. From the VGA pixels it checks that all white pixels lie inside the Hack window at (64, 112), the board border is present, the predicted I piece sits at columns 3-6 of row 0, is on a lower row after gravity, is at columns 2-5 after left and back at 3-6 after right with its row unchanged, and that the UART carried exactly `TETRIS` and a newline. Python samples no pixel clocks: the sim writes the frames, cocotb paces with `Timer` and edge triggers. |
| `hack_system_smoke` | `hack_system_fixture` | The product top with the tracked smoke ROM (`rom_images/hack_smoke_rom.hex`, a builder runtime input equal to [`hack_smoke_program.py`](../../../../src/nand2tetris/dv/system/hack_smoke_program.py)). The program writes RAM with A- and M-source operands, writes two screen words, waits for FRAME, polls KBD, prints two bytes polling UART busy, and halts. The test injects a PS/2 `a`, captures the UART bytes, then stalls the CPU and uses the debug port to peek RAM, SCREEN, KBD, FRAME, UART status and a reserved word, pokes RAM and SCREEN and reads them back, resumes, releases the key and checks KBD returns to 0 with the CPU still in its halt loop. Finally, with stall held, it asserts reset, attempts debug writes to RAM and SCREEN during reset, releases reset and checks the earlier words are preserved, PC is 0, FRAME is 0, and debug writes work again. |

Existing targets `hack_alu`, `hack_cpu_step` and `hack_program_smoke` keep
their coverage; the latter two tie or drive `step_i` high.

## Commands and evidence

```text
python3 tools/build/build.py test hack_cpu_step_enable
python3 tools/build/build.py test hack_ps2_keys
python3 tools/build/build.py test hack_jtag_keys
python3 tools/build/build.py test hack_uart_mmio
python3 tools/build/build.py test hack_vga
python3 tools/build/build.py test hack_system_smoke
python3 tools/build/build.py test hack_uart_bridge
python3 -m src.nand2tetris.tools.tetris_sim --target hack_tetris \
  --output workdir/n2t/hack_tetris/prepare --workdir workdir/n2t/hack_tetris/sim
python3 tools/style/rtl_style.py check --project nand2tetris
python3 -m unittest src/nand2tetris/tools/tests/test_nand2tetris_targets.py
python3 -m unittest src/nand2tetris/tools/tests/test_hack_uart.py
```

The host helper's unit tests cover the protocol encoders and decoders, the
peek/poke/stream client over a fake transport and the command line, and the
screen readout without hardware: `read_block` gathers a block from a
transport that returns partial reads, `read_frame` and the `frame` command
decode a known 8192-word bitmap into 512x256 pixel rows and a PNG whose
decoded rows carry exactly the known pixels, and a short block is an error
that writes no PNG; no test opens a serial port.

The project tools unit test also pins the tracked smoke ROM image to the
program generator and the complete `n2a_rom` image contract, and checks that
`hack_tetris` declares no tracked image and that the fixture names the file
the adapter stages. `tetris_sim.py` takes two fresh directories below
`workdir/` (its build output and the simulator's), so a rerun uses new
paths or removes the old ones; its regression entry is the adapter command
with the Jack sources as inputs. Generated output stays under `workdir/`;
waves are opt-in. The Tetris target is the slowest (about 20 VGA frames,
8.37 million clocks, 0.335 s of simulated time on the audited scenario);
its captured PNGs are the simulation evidence of the game on the RTL.
Spawn, fall, left and right are still read from those pixels.
