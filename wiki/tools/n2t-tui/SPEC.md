# nand2tetris console

One backend, a headless JSON CLI for agents and a Textual app for the bench,
to build a Hack program, compile or retarget the DE2-115 FPGA image, see the
512x256 screen, read UART prints and type on the PS/2 keyboard. Programs are
compiled into the ROM MIF inside the SOF; nothing is loaded over UART. It is
not the nand2linux console: no attached session, control handoff, Doctor,
file transfer or multi-client protocol.

Implementation: [backend and CLI](../../../src/nand2tetris/tools/n2t_console.py),
[Textual app](../../../src/nand2tetris/tools/n2t_console_tui.py); lab
defaults [cfg/console.json](../../../src/nand2tetris/cfg/console.json); screen
and bridge [hack_uart.py](../../../src/nand2tetris/tools/hack_uart.py);
Quartus flow [n2t_quartus.py](../../../src/nand2tetris/tools/n2t_quartus.py),
whose [board build specification](../../src/nand2tetris/fpga/DE2-115.md#build-flow)
owns transaction and lock contracts.

## Ownership

| Resource | Contract |
| --- | --- |
| Serial | Never searched: `--port` or `uart_port`, default `/dev/serial/by-id/usb-FTDI_TTL232R-3V3_FTATQ14W-if00-port0`, 115200 8-N-1. Busy: `serial port busy: <path>`, exit 5, and the TUI refuses to start; absent: the TUI still starts and no other device is opened. |
| Programming cable | `--cable` or `jtag_cable`, default index `1`. |
| Keyboard cable | `keyboard` object in `--config` with the common sender's `jtag_cable`, `jtag_device`, `quartus_bin`, optional TCK and native-Windows keys ([JTAG library](../jtag/SPEC.md)). Exact names, no discovery; empty by default, giving a visible configuration error. |

### Quiet-program precondition

CPU UART prints and the debug bridge share one unframed transmitter; a print
already in flight can precede a bridge response despite bridge TX priority,
and the host cannot demultiplex it. The default mode is print-streaming. Every
peek, poke and frame read (PNG and auto-refresh included) requires an
explicit assertion that **the running CPU emits no UART prints**: CLI
`--quiet-program` or the TUI checkbox "CPU emits no UART prints (quiet
program)". Pausing the host print view or keyboard mode does not satisfy it;
programming clears it. A false assertion can still corrupt responses (no
framing or hardware quiet detector).

The backend checks the assertion before opening serial or writing a command.
In quiet mode it holds the serial lock, drains stale bytes for at most 50 ms,
and runs the transaction, with print polling disabled. `uart-log` requires
print-streaming mode and sends nothing.

| Bound | Value |
| --- | --- |
| Read | ≤ 4096 bytes, timeout ≤ 20 ms and the remaining deadline; deadline checked between reads even under continuous output; reads and timeout changes hold the serial lock |
| Retained prints | 256 chunks of 4096 bytes |
| Job log | 512 lines of ≤ 4096 characters |
| CLI log output, dependency log tails | latest 64 KiB |

## Programs and FPGA

| Action | Contract |
| --- | --- |
| `programs` | Directories directly under `src/nand2tetris/sw/` with `.jack`, `.vm` or `.asm`, excluding `os`. |
| `build NAME` | Compiles the directory plus `sw/os` with `n2t_build` into `workdir/` (default `workdir/n2t/console/NAME`); outputs must stay under `workdir/`. |
| `fpga-build NAME -o RUN` | `build_rom`, `stage` (writes the MIF), `compile` in `RUN`. Does not program. |
| `mif-update -o RUN --rom HEX --yes` | `update_mif` on `RUN/src/nand2tetris/fpga` (MIF written inside its transaction). |
| `program --sof PATH --yes` | `program`; `--detect-cable` passes `cable=None`, so the helper detects inside its transaction. The console never calls `write_mif` or `detect_cable` itself. |

`n2t_quartus` loads lazily on first FPGA use, so builds and fakes need no
vendor tools; an absent module returns `not available on this branch` (exit
3), and an installed import failure keeps its real error. Timeouts are module
defaults unless `--timeout SECONDS`. Locks are the helper's: compile and
update hold `/tmp/n2l-quartus.lock` plus `/tmp/n2l-heavy.lock` on the board
host only; programming holds only the Quartus lock. MIF update, programming
and poke ask in the TUI and need `--yes` on the CLI (else exit 4, nothing
done).

## Screen

`frame --png PATH` and the Frame button call `hack_uart.read_frame` (lazy):
256 rows of 512 pixels, 1 = white. The view OR-reduces each 2x2 block to
256x128 and packs two rows per half-block character (` `, `▀`, `▄`, `█`): 256
columns by 64 rows in a viewport with both scrollbars. Every control fits at
120×40 and scrolling reaches the bottom-right pixel. At most one frame worker
is pending (auto-refresh included). PNG save is the full 512x256 image.
Auto-refresh is off by default, interval 2 s. A missing `read_frame` reports
`not available on this branch`.

## Keyboard

`type TEXT` and keyboard mode send make then break codes, Set 2 as in
`hack_ps2_keys.sv`:

| Key | Codes |
| --- | --- |
| `a` | `1C F0 1C` |
| `1` | `16 F0 16` |
| space | `29 F0 29` |
| Enter | `5A F0 5A` |
| shifted letter | left shift `12` held around the letter |
| left, up, right, down | `E0 6B E0 F0 6B`; `E0 75`, `E0 74`, `E0 72` (extended) |

The console uses the common [JTAG sender](../../../tools/jtag/n2a_jtag_keyboard.py):
`keys_to_scancodes`, `type_text` (50 ms hold for Hack KBD polling) and
`send_all`. `KeyboardTransport` opens and closes a session per action and
holds only the shared Quartus lock (30 s acquisition bound), so programming
cannot overlap input; cleanup must report `closed`; uncertain delivery is not
replayed. Escape leaves keyboard mode and is not sent. Single characters and
named keys (arrows, Home, End, PageUp, PageDown, Insert, Delete, Backspace,
Tab, Enter/Return, Space) translate; named keys take priority over Textual's
character fallback, so Delete sends extended Delete even when its character
is DEL `0x7f`. Other characters keep their text/modifier meaning; inputs edit
normally outside keyboard mode. Unsupported keys (F1, unknown modifier
combinations) fail visibly without opening a session or sending bytes.
`send_key` never types a multi-character name literally; arbitrary text
belongs to `type_text`.

## Command line

`--port`, `--cable`, `--config` precede the subcommand; `--timeout` belongs to
`fpga-build`, `mif-update` and `program`.

| Command | Result fields |
| --- | --- |
| `programs` | list |
| `build NAME [-o DIR]` | ROM summary |
| `fpga-build NAME -o RUN [--timeout S]` | compile record, log tail |
| `mif-update -o RUN --rom HEX --yes [--timeout S]` | update record |
| `program --sof PATH --yes [--detect-cable] [--timeout S]` | program record |
| `frame --png PATH --quiet-program` | PNG path, white-pixel count |
| `peek ADDRESS --quiet-program` | address, value |
| `poke ADDRESS VALUE --yes --quiet-program` | address, value |
| `type TEXT` | scan codes sent |
| `uart-log --seconds N` | text read |

Help exits 0. Otherwise stdout is one JSON object (`ok`, `command`, fields).
Exit: 0 success, 1 failure, 2 usage, 3 not available on this branch, 4
confirmation or quiet-program acknowledgement required, 5 serial port busy.
Argument, bridge, Quartus, serial and file errors become JSON failures at the
backend boundary; the TUI shows them in the job log. UART bytes and job/error
strings render literally (brackets and Rich-markup-like text never
interpreted). Base-screen lookups stay on the base screen while a
confirmation is open; timers and workers continue; queued timers return once
the app stops.

```sh
python3 src/nand2tetris/tools/n2t_console.py programs
python3 src/nand2tetris/tools/n2t_console.py build tetris -o workdir/n2t/console/tetris
python3 src/nand2tetris/tools/n2t_console_tui.py
```

## Tests

```sh
python3 -m unittest src.nand2tetris.tools.tests.test_n2t_console \
  src.nand2tetris.tools.tests.test_n2t_console_tui
```

Fake transports, with missing dependencies mocked, cover: an in-flight print
after a command write (no bridge write without acknowledgement; a false
assertion shows the corruption risk); exact dependency calls; installed-import
failures; clean-environment CLI subprocesses; argument and I/O errors;
continuous-print deadlines; bounded logs; held-key JTAG calls and cleanup;
120×40 visibility, both scroll axes and the far corner; one outstanding frame
worker; a confirmation modal with timers running at least two seconds;
literal rendering of timer-driven UART/job markup; real Home/F1 events,
distinct Delete/Backspace and normal input editing, with unsupported keys
sending zero bytes.

Without a board, `build`, `fpga-build` and `mif-update` run real Quartus on
the build host, with warnings reviewed against the
[DE2-115 dispositions](../../src/nand2tetris/fpga/DE2-115.md#synthesis-results).
Bridge and keyboard paths are proven against RTL by composition: the
`hack_uart_bridge` Verilator test drives the `hack_uart.Bridge`/`read_frame`
encoders into the running Hack computer, and `hack_jtag_keys` delivers
`key_strokes` into the KBD register. Physical acceptance (program Tetris
through the CLI, compare a frame readout with a webcam still of the VGA
monitor, move a piece from keyboard mode) is
[#230](https://github.com/amichai-bd/nand2anything/issues/230); no test stands
in for it.

| Path | Role |
| --- | --- |
| [`test_n2t_console.py`](../../../src/nand2tetris/tools/tests/test_n2t_console.py) | Backend and CLI. |
| [`test_n2t_console_tui.py`](../../../src/nand2tetris/tools/tests/test_n2t_console_tui.py) | Textual app. |
