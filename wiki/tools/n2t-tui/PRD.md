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
- FPGA build, MIF update and programming call `n2t_quartus` (`build_rom`,
  `write_mif`, `stage`, `compile`, `update_mif`, `detect_cable`, `program`).
  If that module cannot be imported, the action fails with
  `not available on this branch`. The vendor tools keep their own
  `flock` on `/tmp/n2l-heavy.lock` and `/tmp/n2l-quartus.lock`.
- The screen is the Hack 512x256 frame from `hack_uart.read_frame`, drawn in
  the terminal at 2x downscale with Unicode half-blocks. Refresh is manual.
  Auto-refresh is off until enabled; the interval defaults to 2 s because a
  frame takes about 1.5 s at 115200 baud. PNG save writes the full frame.
- UART prints use `Bridge.stream`. The serial line is shared with bridge
  responses, and bridge responses have transmitter priority. The host pauses
  print streaming and drains the line before every bridge command, then resumes.
- Keyboard mode translates terminal keys to PS/2 scan-code set 2 make/break
  codes (arrows are `E0`-prefixed) and sends them through `KeyboardTransport`.
  Escape or the Keys control leaves the mode. The JTAG sender is not in this
  console; without an injected transport the action is
  `not available on this branch`.
- Peek and poke are bridge operations. Poke, MIF update and programming ask
  for confirmation in the TUI and require `--yes` on the CLI.
- The CLI prints one JSON object and returns a non-zero status on failure.
  There is no multi-client protocol.

## Out of scope

Attached sessions, control handoff, file transfer, UART program loading, and
physical Quartus or board operation by this agent. Programming the board is a
pending physical check.
