# nand2tetris console specification

[Requirements](PRD.md). Implementation:
[backend and CLI](../../../src/nand2tetris/tools/n2t_console.py),
[Textual app](../../../src/nand2tetris/tools/n2t_console_tui.py),
[tests](../../../src/nand2tetris/tools/tests/test_n2t_console.py),
[TUI test](../../../src/nand2tetris/tools/tests/test_n2t_console_tui.py).
Lab defaults: [cfg/console.json](../../../src/nand2tetris/cfg/console.json).
The Hack screen and bridge are
[hack_uart.py](../../../src/nand2tetris/tools/hack_uart.py). The Quartus flow
this console calls, when that module is on the branch, is `n2t_quartus`.

## Ownership

One process owns the serial port and the JTAG cable. The port is never
searched for: it is `--port` or `uart_port` in the config, default
`/dev/serial/by-id/usb-FTDI_TTL232R-3V3_FTATQ14W-if00-port0` at 115200 8-N-1.
The cable is `--cable` or `jtag_cable`, default index `1`. Opening a busy
port fails with `serial port busy: <path>` and exit status 5. A missing port
does not open some other device. The TUI still starts when the configured
port is absent; a busy port refuses to start.

The CPU's UART prints and the debug bridge share one transmitter. Bridge
responses have TX priority over program prints. Before every peek, poke or
frame read the host stops print streaming and drains until the line is idle
(or 50 ms), sends the command, reads the response, then resumes streaming.
Bytes drained during that pause are prints, not the response. A print that
starts during a command can still corrupt that response; peek and poke stay
reliable only while the program is not printing. `uart-log` is
`Bridge.stream` and sends no bridge command.

## Programs and the FPGA

`programs` lists directories directly under `src/nand2tetris/sw/` that contain
`.jack`, `.vm` or `.asm` files, excluding `os`. `build NAME` compiles that
directory plus `sw/os` with `n2t_build` into `workdir/` (default
`workdir/n2t/console/NAME`). Output paths must stay under `workdir/`.

`fpga-build NAME -o RUN` calls `build_rom`, `stage` (which writes the MIF)
and `compile` in `RUN`. `mif-update -o RUN --rom HEX --yes` calls `write_mif`
then `update_mif` on `RUN/src/nand2tetris/fpga`. `program --sof PATH --yes`
calls `program`. `--detect-cable` calls `detect_cable` first. Timeouts are
the module defaults unless `--timeout SECONDS` is set on that command.
Quartus is not invoked by this console itself; `n2t_quartus` holds
`/tmp/n2l-heavy.lock` and `/tmp/n2l-quartus.lock`. If `n2t_quartus` cannot be
imported, those commands fail with `not available on this branch` (status 3).

MIF update, programming and poke change the board or Hack memory. The TUI
asks first. The CLI requires `--yes` or it exits 4 and does not perform the
action. A full compile does not program the board.

## Screen

`frame --png PATH` and the Frame button call `hack_uart.read_frame` (lazy
import). The result is 256 rows of 512 pixels, 1 = white. The terminal view
OR-reduces each 2x2 block to 256x128, then packs two rows into one
half-block character (` ` blank, `▀` upper, `▄` lower, `█` both): 256 columns
by 64 rows. PNG save is the full 512x256 image. Auto-refresh is off by
default. The interval control defaults to 2 seconds. If `read_frame` is
missing, the action is `not available on this branch`. On this tree the
function is present.

## Keyboard

`type TEXT` and keyboard mode send make then break codes. Set 2 matches
`hack_ps2_keys.sv`: `a` is `1C F0 1C`, `1` is `16 F0 16`, space is `29 F0 29`,
Enter is `5A F0 5A`. A shifted letter holds left shift (`12`) around the
letter. Arrows are extended: left `E0 6B E0 F0 6B`, up `E0 75`, right `E0 74`,
down `E0 72`. `KeyboardTransport.send` takes the byte list. The default
transport has no JTAG cable driver and reports `not available on this branch`.
Tests supply a fake. Escape leaves keyboard mode and is not sent.

## CLI

`--port`, `--cable` and `--config` are options of the tool and come before
the subcommand. `--timeout` belongs to `fpga-build`, `mif-update` and `program`.

| Command | Status |
| --- | --- |
| `programs` | JSON list |
| `build NAME [-o DIR]` | ROM summary |
| `fpga-build NAME -o RUN [--timeout S]` | compile record and log tail |
| `mif-update -o RUN --rom HEX --yes [--timeout S]` | update record |
| `program --sof PATH --yes [--detect-cable] [--timeout S]` | program record |
| `frame --png PATH` | PNG path and white-pixel count |
| `peek ADDRESS` | address and value |
| `poke ADDRESS VALUE --yes` | address and value |
| `type TEXT` | scan codes that were sent |
| `uart-log --seconds N` | text read |

Stdout is one JSON object (`ok`, `command`, and the fields above). Exit
status: 0 success, 1 failure, 2 usage, 3 not available on this branch,
4 confirmation required, 5 serial port busy.

```sh
python3 src/nand2tetris/tools/n2t_console.py programs
python3 src/nand2tetris/tools/n2t_console.py build tetris -o workdir/n2t/console/tetris
python3 src/nand2tetris/tools/n2t_console_tui.py
```

```sh
python3 -m unittest src.nand2tetris.tools.tests.test_n2t_console \
  src.nand2tetris.tools.tests.test_n2t_console_tui
```

Physical checks (firstmate, once `n2t_quartus` is on the tree being run):
build Tetris, update the MIF, program the board, read a frame and compare it
with the webcam, and move a piece from keyboard mode. Those steps are not run
by the unit tests.
