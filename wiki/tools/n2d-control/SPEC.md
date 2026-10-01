# nand2doom local control specification

## Command surface

Run [n2d_control.py](../../../src/nand2doom/tools/n2d_control.py) with Python3.10+
from the checkout or using its absolute path. Native Windows Python with Tk8.6
is supported. `--port PORT` only prepopulates the entry; it never auto-opens.
`--timeout` is a finite0.01..1 seconds, default1, per existing UART transaction.
`--plan`/`--dry-run` prints JSON bindings/connection policy without importing Tk
or serial, creating output or opening any handle. `--help` is equally inert.
`--smoke-test` opens a disconnected window and closes it after300ms, with
Connect disabled; no serial access is possible in that mode.

```text
python -B -S src/nand2doom/tools/n2d_control.py --help
python -B -S src/nand2doom/tools/n2d_control.py --plan
python -B -S src/nand2doom/tools/n2d_control.py --smoke-test
python -B src/nand2doom/tools/n2d_control.py --port COM7
```

The last command still requires a human Connect click, exclusive bench handoff
and known wiring/image. There is no default port, scan, automatic reconnection,
Halt, Resume, reset, memory operation or capture command. Missing Tk/pyserial
reports an actionable error without installation. CLI failures exit2 for
arguments and3 for unavailable GUI; live errors remain visible in the window.

## Supported logical actions

This table is the GUI's binding policy; supported scan codes come from
[firmware doom_key](../../../src/nand2doom/sw/doom/platform.c).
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

WASD means forward/back/turn, not independent strafe; hold Strafe with a turn
arrow for sideways movement. Keys apply only inside this application's focused
window, never globally; the editable port field does not inject keys.

## Lifecycle and concurrency

One worker thread owns one Session, one `n2d_uart.Client` and one serial handle.
Tk callbacks never wait for UART. Connect is explicit and asynchronous; input
stays disabled until Client's CRC/identity checked Ping returns halted=0.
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
then healthy Session releases at most10 actually owned actions and closes its
handle. At worst one active command plus10 releases each consume the timeout
(11s at default); the UI remains responsive while closing. Serial open/close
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

## Verification

[test_n2d_control.py](../../../src/nand2doom/tools/tests/test_n2d_control.py)
uses the actual Client with fake framed transport. It checks all exact make/
break bytes, identity/running gating, mixed ownership and repeats, combined
holds, Release All, poison/status/CRC/timeouts/short writes/close failures and
no command after failure. Worker tests exercise bounded backlog, in-flight
close, dropped queued presses and one handle. UI callback tests cover keycode
repeat/deferred-release cancellation, mouse release, focus and close without
physical access. Native Tk smoke proves window construction only, not gameplay.

```text
python -B -m unittest discover -s src/nand2doom/tools/tests -p test_n2d_control.py -v
```

The existing UART specs own framing, baud, deadlines and transport; no duplicate
protocol implementation belongs here. See the [PRD](PRD.md) for scope.
