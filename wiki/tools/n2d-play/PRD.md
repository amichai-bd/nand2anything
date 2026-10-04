# nand2doom play requirements

## Outcome

The owner plays Doom on the DE2-115 with one command. The command checks the
board, programs a DE2-115 image, stream-loads Doom over the 3 Mbaud UART,
starts it, and opens real-time controls where held host keys reach Doom as
press and release, over UART or the USB-Blaster JTAG keyboard. Game experience
is the priority: a reload after a software change takes seconds, not the full
29 MB transfer.

## Requirements

- One explicit invocation is the authorization to program, load and play the
  board it names; it never discovers serial ports. The UART port comes from
  `--port` or `N2D_UART_PORT`. The JTAG cable comes from `jtagconfig`, which
  must show exactly one cable whose chain is exactly the board FPGA.
- Refuse before any device action when another process holds the UART or a
  JTAG client is running, reporting each PID. Never kill another process.
- Program a selected SOF (`--sof`) or the newest DE2-115 Quartus build under
  `workdir/quartus`. `--skip-program` keeps the FPGA image; `--skip-load`
  reconnects controls to a running game.
- Load with the [streaming loader](../n2d-uart/SPEC.md#streaming-load) and
  verify every segment's stored SDRAM digest before reset-PC and Resume. Skip
  every non-program segment whose stored digest already matches; always load
  the program segment. `--force-full` loads everything.
- Print each step with its timing, and per segment whether it was skipped or
  loaded and why. `--plan`/`--dry-run` prints the steps, inputs and modelled
  wire times and opens nothing.
- Ctrl-C never leaves the stream session open when avoidable, never resumes a
  partly loaded image, and prints the recovery command.
- Reuse the [UART client](../n2d-uart/SPEC.md), the
  [local controls](../n2d-control/SPEC.md) and the
  [JTAG keyboard host](../jtag/SPEC.md); no duplicate protocol code.

## Authority and acceptance

Programming and loading the board are physical actions that only the operator
holding the board runs. Unit tests use fake processes, fake `/proc` trees and
the independent stream device model; no test opens a device. Physical
acceptance is one invocation from programming to Doom on VGA, with webcam
evidence of the player turning and moving under held keys over JTAG and over
UART, and the measured load time. Exact behavior and verification are owned by
the [SPEC](SPEC.md).
