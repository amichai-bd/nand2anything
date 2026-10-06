# nand2tetris console specification

[Requirements](PRD.md). Implementation:
[backend and CLI](../../../src/nand2tetris/tools/n2t_console.py),
[Textual app](../../../src/nand2tetris/tools/n2t_console_tui.py),
[tests](../../../src/nand2tetris/tools/tests/test_n2t_console.py),
[TUI test](../../../src/nand2tetris/tools/tests/test_n2t_console_tui.py).
Lab defaults: [cfg/console.json](../../../src/nand2tetris/cfg/console.json).
The Hack screen and bridge are
[hack_uart.py](../../../src/nand2tetris/tools/hack_uart.py). The integrated Quartus flow is
[n2t_quartus.py](../../../src/nand2tetris/tools/n2t_quartus.py); its owning
[board build specification](../../src/nand2tetris/fpga/DE2-115.md#build-flow)
defines the transaction and lock contracts.

## Ownership

One process owns the serial port and the JTAG cable. The port is never
searched for: it is `--port` or `uart_port` in the config, default
`/dev/serial/by-id/usb-FTDI_TTL232R-3V3_FTATQ14W-if00-port0` at 115200 8-N-1.
The cable is `--cable` or `jtag_cable`, default index `1`. Opening a busy
port fails with `serial port busy: <path>` and exit status 5. A missing port
does not open some other device. The TUI still starts when the configured
port is absent; a busy port refuses to start.

The CPU's UART prints and the debug bridge share one unframed transmitter.
A CPU print already in flight can precede a bridge response despite bridge TX
priority. Host pausing or draining cannot demultiplex these bytes. The default
mode is print-streaming. Every peek, poke and frame read (including PNG and
auto-refresh) requires an explicit assertion that the **running CPU emits no
UART prints**: CLI `--quiet-program`, or the TUI's "CPU emits no UART prints
(quiet program)" checkbox. Stopping the host print view or entering keyboard
mode does not satisfy this precondition. Programming clears the assertion;
the operator must acknowledge the newly running program again. A false
assertion can still corrupt responses: there is no framing redesign or
hardware quiet detector. Choose a program known to be quiet before asserting.

The backend enforces the assertion before opening serial or writing a bridge
command. In quiet mode it holds the serial lock, drains stale bytes for at most
50 ms, and performs the bridge transaction. Print polling is disabled in this
mode. `uart-log` requires print-streaming mode and sends no command. Each read
requests at most 4096 bytes with a timeout at most 20 ms and the remaining
deadline; the deadline is checked between reads even under continuous output.
Reads and timeout changes hold the serial lock. Retained prints are at most
256 chunks of 4096 bytes, jobs at most 512 lines of at most 4096 characters, and CLI log output at most
the latest 64 KiB. Dependency log tails read at most the last 64 KiB.

## Programs and the FPGA

`programs` lists directories directly under `src/nand2tetris/sw/` that contain
`.jack`, `.vm` or `.asm` files, excluding `os`. `build NAME` compiles that
directory plus `sw/os` with `n2t_build` into `workdir/` (default
`workdir/n2t/console/NAME`). Output paths must stay under `workdir/`.

`fpga-build NAME -o RUN` calls `build_rom`, `stage` (which writes the MIF)
and `compile` in `RUN`. `mif-update -o RUN --rom HEX --yes` calls
`update_mif` (which writes the MIF inside its own transaction) on `RUN/src/nand2tetris/fpga`. `program --sof PATH --yes`
calls `program`. `--detect-cable` passes `cable=None` to that helper, which
owns cable detection inside the programming transaction. The console does not
call `write_mif` or `detect_cable` independently. Timeouts are
the module defaults unless `--timeout SECONDS` is set on that command.
Quartus is not invoked by this console itself; `n2t_quartus` holds
`/tmp/n2l-quartus.lock` for compile/update, plus `/tmp/n2l-heavy.lock` on
the board host only (the WSL build host has no heavy lock);
programming holds only `/tmp/n2l-quartus.lock`. The helper is integrated and
loads lazily on the first FPGA action, so software builds and fake transports
do not require vendor tools. Older checkouts that omit the helper return
`not available on this branch` (status 3); installed import failures retain
their actual error.

MIF update, programming and poke change the board or Hack memory. The TUI
asks first. The CLI requires `--yes` or it exits 4 and does not perform the
action. A full compile does not program the board.

## Screen

`frame --png PATH` and the Frame button call `hack_uart.read_frame` (lazy
import). The result is 256 rows of 512 pixels, 1 = white. The terminal view
OR-reduces each 2x2 block to 256x128, then packs two rows into one
half-block character (` ` blank, `▀` upper, `▄` lower, `█` both): 256 columns
by 64 rows inside a viewport with horizontal and vertical scrollbars. Every
control fits at 120×40; scrolling reaches the bottom-right pixel. At most one
frame worker is pending, including auto-refresh. PNG save is the full 512x256 image. Auto-refresh is off by
default. The interval control defaults to 2 seconds. If `read_frame` is
missing, the action is `not available on this branch`. On this tree the
function is present.

## Keyboard

`type TEXT` and keyboard mode send make then break codes. Set 2 matches
`hack_ps2_keys.sv`: `a` is `1C F0 1C`, `1` is `16 F0 16`, space is `29 F0 29`,
Enter is `5A F0 5A`. A shifted letter holds left shift (`12`) around the
letter. Arrows are extended: left `E0 6B E0 F0 6B`, up `E0 75`, right `E0 74`,
down `E0 72`. The console uses the common
[JTAG sender](../../../tools/jtag/n2a_jtag_keyboard.py): `keys_to_scancodes`
for translation, `type_text` for make/hold/break delivery (50 ms hold allows
Hack KBD polling), and `send_all` for raw byte batches. `KeyboardTransport`
opens and closes a session per action; it holds only the shared Quartus lock,
with a 30 s lock-acquisition bound, so programming cannot overlap input.
Transport cleanup must report `closed`; uncertain delivery is not replayed.
Escape leaves keyboard mode and is not sent. Single characters and explicit
named keys (arrows, Home, End, PageUp, PageDown, Insert, Delete, Backspace,
Tab, Enter/Return and Space) translate through the common Set-2 sender.
The TUI gives these named keys priority over Textual's character fallback, so
Delete sends extended Delete even when its character is DEL (`0x7f`); Backspace
remains Backspace. Other character events keep their text/modifier semantics,
and text inputs retain normal editing outside keyboard mode.
Unsupported named keys, including F1 and unknown modifier combinations, fail
visibly without opening a session or sending any bytes. `send_key` never
converts a multi-character key name to literal typing; arbitrary strings belong
to `type_text` / CLI `type TEXT`. Tests inject fake transports.

Exact keyboard configuration is a `keyboard` object in `--config` JSON,
using the common sender's `jtag_cable`, `jtag_device`, `quartus_bin` and optional
TCK/native-Windows settings described in the
[JTAG specification](../jtag/SPEC.md). Cable and device must be the exact
configured names; no keyboard cable discovery occurs. The top-level
`jtag_cable` / `--cable` remains the programming cable index/name. The default
configuration leaves keyboard cable/device empty, producing a visible
configuration error until the operator supplies them. Installed helper import
failures report their actual error; only an absent Quartus module returns
`not available on this branch`.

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
| `frame --png PATH --quiet-program` | PNG path and white-pixel count |
| `peek ADDRESS --quiet-program` | address and value |
| `poke ADDRESS VALUE --yes --quiet-program` | address and value |
| `type TEXT` | scan codes that were sent |
| `uart-log --seconds N` | text read |

Help prints argparse help and exits 0. Otherwise stdout is one JSON object (`ok`, `command`, and the fields above). Exit
status: 0 success, 1 failure, 2 usage, 3 not available on this branch,
4 confirmation or quiet-program acknowledgement required, 5 serial port busy.
Argument errors, bridge parsing/protocol failures, Quartus runtime failures,
serial I/O and file errors become JSON failures at the backend boundary. The
TUI shows them in the job log. UART bytes and job/error strings render as
literal text, including brackets and Rich markup-looking sequences; the log
never interprets their contents as markup. All base-screen lookups stay on the
base screen
while a confirmation screen is active; timers and worker completions continue.
Queued log/frame timers return once the app stops, before looking up widgets.

```sh
python3 src/nand2tetris/tools/n2t_console.py programs
python3 src/nand2tetris/tools/n2t_console.py build tetris -o workdir/n2t/console/tetris
python3 src/nand2tetris/tools/n2t_console_tui.py
```

```sh
python3 -m unittest src.nand2tetris.tools.tests.test_n2t_console \
  src.nand2tetris.tools.tests.test_n2t_console_tui
```

Without a board, the CLI's `build`, `fpga-build` and `mif-update` actions
run real Quartus on the build host; the compile's warnings are reviewed against
the [DE2-115 warning dispositions](../../src/nand2tetris/fpga/DE2-115.md#synthesis-results). The bridge and keyboard paths are proven
against RTL by composition, not by a console-specific simulation: the console
calls `hack_uart.Bridge` and `read_frame`, whose encoders the `hack_uart_bridge`
Verilator test drives into the bridge over the running Hack computer, and it
passes key bytes to the JTAG sender's `type_text`, whose `key_strokes` the
`hack_jtag_keys` test delivers into the Hack KBD register. The console tests
fix the console side of both seams with fake transports.

Physical acceptance is tracked in [#230](https://github.com/amichai-bd/nand2anything/issues/230): program Tetris through the CLI, compare
a frame readout with a webcam still of the VGA monitor, and move a piece from
keyboard mode. No unit or simulation test stands in for it.

Verification must cover an in-flight print injected after command write:
without CPU-quiet acknowledgement no bridge write occurs, and a falsely
asserted quiet mode demonstrates the unframed protocol's corruption risk.
Fake-only tests also cover exact dependency calls, installed-import failures,
clean-environment direct CLI subprocesses, argument/I/O errors, continuous
printing deadlines, bounded retained logs, held-key JTAG API calls and cleanup,
120×40 control visibility, both frame scroll axes and the far corner, one
outstanding frame worker, and a confirmation modal with timers running for at
least two seconds. Timer-driven literal UART/job markup and actual Home/F1
keyboard events (including distinct Delete/Backspace events and ordinary
text-input editing) must demonstrate literal log rendering, supported-key mapping
and unsupported-key rejection with zero transmitted bytes. Missing dependencies
are mocked rather than inferred from
the current checkout.
