# nand2doom JTAG keyboard specification

## Command surface

[`n2d_jtag_keyboard.py`](../../../src/nand2doom/tools/n2d_jtag_keyboard.py)
runs with Python 3.10+ from the checkout. It imports the Doom action table
from `n2d_control.py` and the shared host module
[`tools/jtag/n2a_jtag_keyboard.py`](../jtag/SPEC.md) only.

```text
python3 src/nand2doom/tools/n2d_jtag_keyboard.py key "Turn left" Fire --hold 0.5
python3 src/nand2doom/tools/n2d_jtag_keyboard.py key Forward --mode press
python3 src/nand2doom/tools/n2d_jtag_keyboard.py send 0x275 0x375
python3 src/nand2doom/tools/n2d_jtag_keyboard.py type idkfa
python3 src/nand2doom/tools/n2d_jtag_keyboard.py --cable 'USB-Blaster [1-1]' \
    --device '@1: EP4CE115 (0x020F70DD)' --yes key Fire
```

- `key ACTION...` names Doom actions (case-insensitive; `-` and `_` count as
  spaces). `--mode tap` (default) makes every action in order, holds
  `--hold` seconds (default 0.1), then breaks them in reverse order;
  `press` or `release` sends only that half.
- `send EVENT...` takes raw 10-bit `{extended, break, scan_code}` events
  (0..1023, any Python integer base). A scan code of `0xE0` or `0xF0` is
  refused: on the byte stream it is a prefix, not an event.
- `type TEXT` uses the shared `key_strokes` translation; each key's make
  bytes, a `--hold` pause (default 0.05 s), its break bytes, then a `--gap`
  pause (default 0.05 s).

Each event becomes `E0` if extended, `F0` if break, then the scan code.
Without `--yes` the command prints JSON with each step's Set-2 bytes and its
batches of at most four bytes, the configured cable and device, and a
`dry_run` note; it opens nothing. With `--yes`, `--cable` and `--device` are
required and validated by the shared `settings` (`--tck-hz`, `--clock-mode`,
`--cable-index` and `--quartus-bin` pass through). The tool opens one
transport, attaches one `Session` and delivers every step with `send_all`
within `--seconds` (default 20) for the whole request, then closes the
transport.

## Results and failures

The JSON result adds `sent` (bytes accepted), `status` and `close`. Exit 0
means every byte was accepted and the transport closed; exit 1 means a
transfer error, the delivery bound expiring (for example a FIFO that never
drains) or an unconfirmed close, with `error` set and no replay; the game's
key state may then be uncertain. Exit 2 means the request was refused before
any device effect: unknown action, invalid event, untranslatable text,
missing or invalid cable/device settings.

## Verification

`src/nand2doom/tools/tests/test_n2d_jtag_keyboard.py` checks the event
translation for every non-prefix event and every Doom action, chord ordering,
batching, the inert dry run and `--help`, refusal before opening, delivery
through the real shared `Session` against the shared test's independent wire
peer with refused suffixes, uncertain delivery and the whole-request bound.
The RTL path is covered by the
[io DV](../../src/nand2doom/io/DV.md#jtag-keyboard-input).
