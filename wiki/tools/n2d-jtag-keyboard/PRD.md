# nand2doom JTAG keyboard

## Outcome

An operator or agent plays an already running nand2doom image from the host
keyboard over the USB-Blaster cable, without a PS/2 keyboard attached: Doom
actions, raw Set-2 events or typed text reach the game through the same input
FIFO as the board's PS/2 connector and the UART input command.

## Requirements

- Reuse the shared [JTAG keyboard host transport](../jtag/SPEC.md): explicit
  cable and device names, one bounded `quartus_stp` session, exactly-once
  delivery with resubmission of only a proven refused suffix.
- The cable is always named explicitly. The device name may be given
  explicitly or resolved from that cable's `quartus_stp` device listing by the
  DE2-115 IDCODE `0x020F70DD`, because Quartus installs name the same device
  differently; anything but exactly one match is refused.
- Translate to the existing Set-2 event format only: the Doom actions of the
  [local controls](../n2d-control/SPEC.md#supported-logical-actions), raw
  10-bit events, and text through the shared translation. No new game key
  mapping.
- A dry run prints the Set-2 bytes, command batches and the device name it
  would use, and opens no transport; without `--cable` it needs no Quartus,
  cable or board.
- Hardware-free unit tests; no cable discovery, programming or UART fallback.

## Authority and acceptance

Sending requires `--yes` and the bench owner's JTAG access, which is shared
with programming and other projects' JTAG tools. Simulation evidence is the
[io DV](../../src/nand2doom/io/DV.md#jtag-keyboard-input); physical evidence
is a board run. Exact commands and failures are owned by the [SPEC](SPEC.md).
