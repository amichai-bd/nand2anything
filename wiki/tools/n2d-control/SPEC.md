# nand2doom local control specification

## Command surface

Run [n2d_control.py](../../../src/nand2doom/tools/n2d_control.py) with Python3.10+
from the checkout or using its absolute path. Native Windows Python with Tk8.6
is supported. `--transport uart` (default) or `jtag` selects the link.
`--port PORT` (UART) or `--cable CABLE --device DEVICE` with optional
`--quartus-bin DIR` (JTAG) only prepopulate the window's link field; without
`--connect` nothing opens until Connect. `--baud` takes the image's link rate
or a board name (`de2_115` is 3,000,000) as in the
[UART tools](../n2d-uart/SPEC.md). `--timeout` is a finite0.01..1 seconds,
default1, per UART transaction. `--plan`/`--dry-run` prints JSON bindings,
transport and connection policy without importing
Tk, serial or Quartus, creating output or opening any handle. `--help` is
equally inert. `--smoke-test` opens a disconnected window and closes it
after300ms, with Connect disabled; no device access is possible in that mode.

```text
python -B -S src/nand2doom/tools/n2d_control.py --help
python -B -S src/nand2doom/tools/n2d_control.py --plan
python -B -S src/nand2doom/tools/n2d_control.py --smoke-test
python -B src/nand2doom/tools/n2d_control.py --port COM7
python3 src/nand2doom/tools/n2d_control.py --baud de2_115 --port PORT --connect
python3 src/nand2doom/tools/n2d_control.py --transport jtag --cable 'USB-Blaster [1-1]' \
    --device '@1: EP4CE115 (0x020F70DD)' --terminal
```

The JTAG device name is the exact `quartus_stp` name, which differs between
Quartus installs; [n2d_play](../n2d-play/SPEC.md) passes the name it
[resolved by IDCODE](../n2d-jtag-keyboard/SPEC.md#device-resolution), and the
JTAG keyboard dry run with `--cable` prints it.

Without `--connect` the window requires a human Connect click. Every live use
requires exclusive bench handoff and known wiring/image. There is no default
port, scan, automatic reconnection, Halt, Resume, reset, memory operation or
capture command. `--terminal`, or a Python without Tk (any other Tk failure
still exits 3), selects the [terminal controls](#terminal-controls), which
connect at once and therefore require the link arguments. Missing pyserial or
Quartus reports an actionable error without installation. CLI failures exit2
for arguments and3 for unavailable GUI; live errors remain visible in the
window. The [play command](../n2d-play/SPEC.md) runs this tool with
`--connect` after loading.

## Supported logical actions

This table is the GUI's binding policy. The firmware
[keyboard map](../../src/nand2doom/software/MAS.md#doom-keyboard-map) maps
every listed make code to a Doom key.
Events use the existing [ten-bit Set-2 contract](../../src/nand2doom/io/MAS.md#ps2-keyboard-receiver).
Make is the listed value; break ORs0x100, preserving extended bit0x200.

| Action | Keyboard keys | Make | Break |
| --- | --- | ---: | ---: |
| Forward | Up, W | 0x275 | 0x375 |
| Backward | Down, S | 0x272 | 0x372 |
| Turn left | Left, A | 0x26b | 0x36b |
| Turn right | Right, D | 0x274 | 0x374 |
| Fire | Control left/right, F | 0x014 | 0x114 |
| Use | Space, E | 0x029 | 0x129 |
| Run | Shift left/right, R | 0x012 | 0x112 |
| Strafe modifier | Alt left/right, Q | 0x011 | 0x111 |
| Enter | Return, keypad Enter | 0x05a | 0x15a |
| Escape | Escape | 0x076 | 0x176 |
| Yes | Y | 0x035 | 0x135 |
| No | N | 0x031 | 0x131 |
| Map | Tab | 0x00d | 0x10d |
| Weapon 1..7 | 1..7 | 0x016, 0x01e, 0x026, 0x025, 0x02e, 0x036, 0x03d | make OR 0x100 |

WASD means forward/back/turn, not independent strafe; hold Strafe with a turn
arrow for sideways movement. Keys apply only inside this application's focused
window or terminal, never globally; the editable link field does not inject keys.

## Transports

**UART.** One `n2d_uart.Client` over one serial handle opened at `--baud`;
each make or break is one CRC-checked `CMD_INPUT` transaction.

**JTAG.** The common [JTAG keyboard host](../jtag/SPEC.md) opens one persistent
`quartus_stp` transport with the exact cable and device names (fixed original
USB-Blaster at 6 MHz, instance 0) and one Session, whose construction reads and
checks the endpoint status identity. Each event is translated to its Set-2
bytes (`E0` extended prefix, `F0` break prefix, as
[n2d_jtag_keyboard](../n2d-jtag-keyboard/SPEC.md)) and delivered with the
proven-suffix resubmission of `send_all` within 3 s. JTAG Connect proves the
keyboard endpoint is present, not that Doom runs; a running-state check needs
the UART. A poisoned JTAG Session is the same latched failure as a poisoned
Client, and a close that does not report the device released is a fault.

## Lifecycle and concurrency

One worker thread owns one Session and its one transport handle. Tk callbacks
never wait for the link. Connect is explicit (button or `--connect`) and
asynchronous; input stays disabled until the connect check completes: over UART
the Client's CRC/identity checked Ping returns halted=0, over JTAG the endpoint
status identity is read.
No mutation precedes that response. A halted/wrong/malformed endpoint closes
without input or state-changing recovery. Healthy disconnect may be followed
by a new explicit Connect; failures latch the application faulted, requiring
operator diagnosis and a new invocation (not a reconnect button loop).

The worker serializes a bounded 32-operation FIFO. At the default timeout,
at most 32 queued operations plus one in-flight operation can precede a newly
requested barrier; failure stops the queue at its first uncertain command.
Overflow never silently drops a break: it faults the entire session. Each press identifies a
source (physical keycode or mouse) and action. Session tracks source ownership:
first source sends make, last release sends break, repeat presses send nothing.
Keyboard auto-repeat release/press pairs cancel an idle-deferred release;
physical keycodes keep Shift/case changes from stranding held keys.

Release All and focus loss clear keyboard/mouse ownership via a queued barrier.
Held keys must be released before another press can reactivate after Release
All; suppressed auto-repeat cannot immediately reassert them. Mouse uses a local
grab, cleared on release/focus loss, so release outside its button is observed.
Internal focus movement is distinguished from leaving the application.

Disconnect/close sets a stop flag immediately, disables submissions and discards
not-yet-executed queued input. A currently issued transaction may finish once;
if stop was already requested before worker startup, it never opens a transport.
then healthy Session releases at most one break per actually owned action (20
actions) and closes its handle. At worst one active command plus those releases
each consume the transaction bound (the UART timeout, 1s at default, or 3s per
JTAG event); the UI remains responsive while closing. Ctrl-C in the launching
terminal closes the window the same way. Serial open/close
are OS operations without a portable hard Python cancellation guarantee; they
run off the UI thread and are never duplicated or forcefully retried.

Any command/open/close exception, queue overflow or poisoned Client latches
failure, disables submissions, discards pending work and closes once. No break,
Ping or other command follows failure; no retry or speculative cleanup. The UI
warns input effects may be uncertain and operator recovery is required. Successful
input ACK proves FIFO acceptance, not that Doom has consumed the event.

The worker publishes an immutable terminal disposition before exiting. Before
discarding an exited worker, the UI consumes that authoritative result even if
the notice queue appeared empty immediately before exit. Missing terminal state
is itself a latched fault, never permission to reconnect. This covers failure
during connection, active input and handle close; healthy stop still disconnects
normally. Only the UI thread applies status, focus/grab and widget changes.

## Terminal controls

[n2d_control_terminal.py](../../../src/nand2doom/tools/n2d_control_terminal.py)
connects the same Session, puts the terminal in raw mode and enables focus
reporting (`CSI ?1004 h`). It queries the
[kitty keyboard protocol](https://sw.kovidgoyal.net/kitty/keyboard-protocol/)
(`CSI ? u`, then primary device attributes so every terminal answers, 0.5 s
bound):

- **Press/release mode** (kitty, foot, Ghostty, WezTerm, recent Alacritty):
  flags 1+2+8 are pushed, so every key, including bare Shift, Ctrl and Alt,
  reports press, repeat and release. Press sends make, release sends break,
  repeats send nothing, exactly as the window's key holds.
- **Tap mode** (any other terminal, or a multiplexer that does not pass the
  protocol through): only key bytes arrive. Each key is a tap: make on the
  first byte, break 0.5 s later, extended by 0.15 s by each auto-repeat byte.
  Limits: bare modifiers produce no bytes, so Fire, Run and Strafe use F, R and
  Q; Shift/Ctrl/Alt combinations are not chords; a hold shorter than the
  terminal's auto-repeat delay can stutter; a lone Escape is recognised after
  50 ms.

Focus-out releases every held key. F10 or Ctrl-C quits (in press/release mode
Ctrl-C is Ctrl+C, after Ctrl's own make); every exit, including an interrupt,
releases the held keys and closes the session once, then pops the protocol
flags, disables focus reporting and restores the terminal. A command failure
latches the Session as above and prints the uncertain-state warning. The
current held actions are shown on one status line.

## Verification

[test_n2d_control.py](../../../src/nand2doom/tools/tests/test_n2d_control.py)
uses the actual Client with fake framed transport. It checks all exact make/
break bytes, identity/running gating, mixed ownership and repeats, combined
holds, Release All, poison/status/CRC/timeouts/short writes/close failures and
no command after failure. Worker tests exercise bounded backlog, in-flight
close, dropped queued presses and one handle. UI callback tests cover keycode
repeat/deferred-release cancellation, mouse release, focus and close without
physical access. JTAG tests drive the real common Session and `send_all`
against the common wire peer: every action's make and break decoded from the
injected Set-2 bytes, release of held keys on close, an uncertain delivery
latching without release, an unconfirmed close and an open failure. Terminal
tests cover the kitty parser (press/repeat/release, modifiers, arrows, focus,
replies, split reads), the tap parser, protocol detection, the event loop's
holds, focus-loss release, tap auto-repeat extension, a device fault and an
interrupt that still releases. CLI tests cover the transport plan and terminal
dispatch. Native Tk smoke proves window construction only, not gameplay.

```text
python -B -m unittest discover -s src/nand2doom/tools/tests -p test_n2d_control.py -v
```

The existing UART and JTAG specs own framing, baud, deadlines and transport; no
duplicate protocol implementation belongs here. See the [PRD](PRD.md) for scope.
