# nand2tetris console — product requirements

Project: nand2tetris on the DE2-115. The [console specification](SPEC.md) owns
the command surface, serial ownership and screen rendering. This console is
one process and one backend. It is not the nand2linux console: there is no
attached session, no control handoff and no Doctor.

## Problem and intended outcome

A person needs to build a Hack program, compile or retarget the FPGA image,
see the 512x256 screen, read UART prints and type on the PS/2 keyboard. An
agent needs the same actions as JSON from a headless CLI, without driving the
Textual UI.

One backend serves both. Programs are compiled into the ROM MIF inside the
SOF. Nothing is loaded over UART.

## Users and workflows

- At the bench, the operator picks a program, builds it, runs a full Quartus
  compile or a fast MIF update, programs the board, refreshes the screen and
  types in keyboard mode.
- An agent runs the same steps from the CLI, with `--yes` on anything that
  changes the board or a memory word.

## Product requirements

- List buildable programs (directories under `src/nand2tetris/sw/` that contain
  Jack, VM or asm sources). `sw/os` is not a program; it is added to every build.
- Build writes a ROM hex under `workdir/`.
- FPGA build, MIF update and programming delegate to the integrated
  `n2t_quartus` helper, imported lazily on first FPGA use. An
  absent module returns `not available on this branch`. Locking is the
  helper's: compile/update hold the Quartus lock, plus the heavy lock on the
  board host only; programming holds only the Quartus lock.
- The screen is the Hack 512x256 frame from `hack_uart.read_frame`, drawn
  at 2x downscale with Unicode half-blocks in a scrollable viewport. Every
  control and the full frame must be accessible at 120×40. Refresh is manual;
  auto-refresh defaults off, with a 2 s interval and one pending frame worker.
  PNG save writes the full frame.
- UART print reads have bounded deadlines and retained logs. Bridge operations
  require explicit CPU-quiet program acknowledgement in both front ends.
  Pausing a host reader does not stop CPU prints and is insufficient.
- Keyboard mode uses the common JTAG sender and exact configured cable/device
  names, holding keys briefly so Hack KBD polling observes them. Escape or
  Keys leaves the mode. Missing configuration produces a visible error.
- Peek and poke are bridge operations. Poke, MIF update and programming ask
  for confirmation in the TUI and require `--yes` on the CLI.
- The CLI prints one JSON object and returns a non-zero status on failure.
  There is no multi-client protocol.

## Out of scope

Attached sessions, control handoff, file transfer and UART program loading.
Physical acceptance (programming the board, comparing a frame readout with the
VGA monitor and moving a piece from keyboard mode) is tracked in [#230](https://github.com/amichai-bd/nand2anything/issues/230); the
console's delivery makes no physical claim.
