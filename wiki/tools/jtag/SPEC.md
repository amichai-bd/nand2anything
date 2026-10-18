# JTAG keyboard host library

Types into an FPGA design over the USB-Blaster cable: raw PS/2 set-2 scan
codes reach the design's keyboard input exactly as from a physical keyboard,
through the common [Virtual JTAG keyboard endpoint](../../src/common/jtag/HAS.md),
which owns the [wire fields](../../src/common/jtag/HAS.md#wire-contract).
[`n2a_jtag_keyboard.py`](../../../tools/jtag/n2a_jtag_keyboard.py) is a
self-contained library (no CLI), because it also runs under native Windows
Python as the bounded Quartus owner (`--native-worker`); its Tcl peer is
[`n2a_jtag_keyboard.tcl`](../../../tools/jtag/n2a_jtag_keyboard.tcl).

Requirements: explicit cable/device configuration, never discovery or
programming; one persistent `quartus_stp` per session with bounded
operations; exactly-once delivery accounting; one shared Set-2 translation;
a "type this text" entry point for poll-based keyboards (the Hack KBD
register); hardware-free tests. Excluded: VGA/UART transport, programming,
project key semantics beyond translation.

## API

| Call | Contract |
| --- | --- |
| `settings(data)` | Validates the `jtag_*` keys (`JTAG_KEYS`): exact cable and device names (both or neither), TCK 1..10 MHz, instance 0, clock mode `fixed-original-6mhz` (exact original USB-Blaster name, 6 MHz) or `adjustable` (explicit `jtag_cable_index`). No side effect. |
| `open_transport(data, on_spawn=None)` | Starts `quartus_stp -t n2a_jtag_keyboard.tcl` (or the Windows worker through `windows_python`); returns a `ProcessTransport` after `N2A READY` (device opened and locked). Optional `on_spawn(transport)` receives ownership immediately after child creation, before fallible initialization/handshake. The caller retains the handle even if construction raises; absence of a returned transport does not prove cleanup. |
| `ProcessTransport.close()` | `'closed'` only when the device was unlocked and the process tree is gone. |
| `Session(transport)` | Attaches to a nonbusy clean status; derives next sequence and total. |
| `Session.send(data)` | One 1..4 byte command; returns the accepted count. Any mismatch, error bit, reset or lost reply raises `TransferError` and poisons the session (no replay). |
| `send_all(session, codes, deadline=...)` | Batches of four; resubmits only a proven refused suffix, never after an uncertain reply, until the bound. |
| `browser_scancodes(code, down)` | Physical browser `KeyboardEvent.code` to one Set-2 make/break; rejects unsupported codes and non-boolean direction before IO. Shared by bench browser and TUI input. |
| `keys_to_scancodes(bytes)` | TERM=linux key stream (letters, shifted symbols, Ctrl-A..Z, Enter, Tab, Esc, Backspace, arrow/Home/End/PgUp/PgDn/Insert/Delete escapes) to Set-2 make/break; returns the unsupported bytes. |
| `split_trailing_escape` | Holds back a partial escape. |
| `key_strokes(bytes)` | One `(make, break)` pair per key. |
| `type_text(session, text, hold=0.05, seconds=20)` | Per key: make codes, `hold` seconds so a polling program sees it, break codes; returns keys typed. Entry point for the nand2tetris console and agents typing into the Hack computer. |

Peer protocol, line based on stderr: `SCAN id ir hex64` answers `N2A OK id
hex`; `QUIT` answers `N2A CLOSED`. Any `N2A ERROR`/`OPEN_ERROR`/`CLOSE_ERROR`,
timeout or EOF fails closed.

## Failure behavior

Every bound is explicit: `OP_SECONDS` per scan, `BATCH_SECONDS` per batch, a
startup deadline. After `TransferError` the session refuses sends; the caller
must reattach explicitly, since keys may remain pressed on the target.

## Consumers

nand2linux `n2l_console_setup` (settings), `n2l_jtag_session` (bridge
keyboard worker), `n2l_headless type`, `n2l_hostbridge_client` (re-exports
the translation); the nand2tetris console; the [board bench](../bench/SPEC.md#keyboard); the nand2doom
[JTAG keyboard CLI](../n2d-jtag-keyboard/SPEC.md).

## Tests

`tools/jtag/tests/test_n2a_jtag_keyboard.py`, hardware-free.
