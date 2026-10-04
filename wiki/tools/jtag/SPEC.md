# JTAG keyboard host contract

Source: [`tools/jtag/n2a_jtag_keyboard.py`](../../../tools/jtag/n2a_jtag_keyboard.py)
with its Tcl peer [`n2a_jtag_keyboard.tcl`](../../../tools/jtag/n2a_jtag_keyboard.tcl);
tests `tools/jtag/tests/test_n2a_jtag_keyboard.py`. The module is a library
(no CLI) and is self-contained, because it also runs under native Windows
Python as the bounded Quartus owner (`--native-worker`). Wire fields are owned
by the [endpoint HAS](../../src/common/jtag/HAS.md#wire-contract).

- `settings(data)` validates the `jtag_*` keys (`JTAG_KEYS`): exact cable and
  device names (both or neither), TCK 1..10 MHz, instance 0, clock mode
  `fixed-original-6mhz` (exact original USB-Blaster name, 6 MHz) or
  `adjustable` (explicit `jtag_cable_index`). It has no side effect.
- `open_transport(data)` starts `quartus_stp -t n2a_jtag_keyboard.tcl` (or the
  Windows worker through `windows_python`) and returns a `ProcessTransport`
  after the Tcl peer reports `N2A READY` (device opened and locked). The peer
  protocol is line based on stderr: `SCAN id ir hex64` answers `N2A OK id hex`,
  `QUIT` answers `N2A CLOSED`; any `N2A ERROR`/`OPEN_ERROR`/`CLOSE_ERROR`,
  timeout or EOF is fail-closed. `close()` returns `'closed'` only when the
  device was unlocked and the process tree is gone.
- `Session(transport)` attaches to a nonbusy, clean status and derives the next
  sequence and total. `send(data)` submits one 1..4 byte command and returns
  the accepted count; any mismatch, error bit, reset or lost reply raises
  `TransferError` and poisons the session (no replay).
- `send_all(session, codes, deadline=...)` delivers a scan-code sequence in
  batches of four, resubmitting only a proven refused suffix until the bound.
- Translation shared by all consumers: `keys_to_scancodes(bytes)` maps a
  TERM=linux key stream (letters, shifted symbols, Ctrl-A..Z, Enter, Tab, Esc,
  Backspace, arrow/Home/End/PgUp/PgDn/Insert/Delete escapes) to Set-2
  make/break sequences and returns the unsupported bytes;
  `split_trailing_escape` holds back a partial escape; `key_strokes(bytes)`
  returns one `(make, break)` pair per key.
- `type_text(session, text, hold=0.05, seconds=20)` sends each key's make
  codes, pauses `hold` seconds so a polling program observes the key, then its
  break codes; returns the number of keys typed. This is the entry point for
  the nand2tetris console (issue 85) and any agent typing into the Hack
  computer.

Failure behavior: every bound is explicit (`OP_SECONDS` per scan,
`BATCH_SECONDS` per batch, startup deadline); after `TransferError` the
session refuses further sends and the caller must reattach explicitly, since
keys may remain pressed on the target. Consumers: nand2linux
`n2l_console_setup` (settings), `n2l_jtag_session` (bridge keyboard worker),
`n2l_headless type`, `n2l_hostbridge_client` (re-exports the translation);
nand2tetris console (issue 85); the nand2doom
[JTAG keyboard CLI](../n2d-jtag-keyboard/SPEC.md).
