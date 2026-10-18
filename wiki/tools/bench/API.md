# Bench keyboard API

Both clients use the [bench service](SPEC.md) and its session guards.

## Keyboard control

Keyboard mode is a per-tab toggle. While it is off, the browser keeps its
shortcuts.

- **Events.** While it is on, each `keydown`/`keyup` `KeyboardEvent.code`
  becomes a Set-2 make or break code. These go out through the common
  [JTAG library](../jtag/SPEC.md), with one persistent bench session per
  board, into the [common Virtual JTAG endpoint](../../src/common/jtag/HAS.md).
- **Auto-repeat.** Browser auto-repeat is forwarded as repeated make codes,
  as a typematic keyboard does.
- **n2m.** n2m maps those codes to its joypad in RTL.
- **n2l.** The n2l console already drives this endpoint with its own
  persistent worker ([bridge mode](../n2l-console/SPEC.md#bridge-mode)). The
  bench uses its own session and never shares the cable with it.
- **Release.** Losing focus, hiding the tab, disconnecting or leaving
  keyboard mode sends a break code for every held key.
- **Errors.** A delivery error turns keyboard mode off, reports the library's
  error, and is never replayed.
- **Control API.** Send `{type: "keyboard", action: "start"}` on the board
  WebSocket and wait for `{type: "keyboard", active: true}` before sending
  `{type: "key", code: "ArrowLeft", down: true, repeat: false}`. `down` and
  optional `repeat` are booleans. Repeats require an already-held key;
  duplicate non-repeat downs and unmatched ups do nothing. `release` sends
  held breaks in reverse press order; `stop` releases and closes. Replies
  go only to the initiating socket, with boolean `active` and optional plain
  string `error`. Only one socket controls a board. The TUI sends modifier
  makes, key make, then reverse breaks through the same API.
- **Correlation.** Upgraded browser/TUI clients add `session` to every
  `keyboard` and `key` message: a fresh 1–64 character printable ASCII string
  for each explicit start. Replies echo the request token; asynchronous
  closure echoes the owned session. Clients ignore mismatched or missing
  tokens. Stale keys/stops/starts are refused without closing the current
  session. Legacy tokenless clients retain the original API, but must not mix
  tokenless messages into a correlated session. Clients ignore restart
  attempts until matching stop completion; no restart is queued. Late active
  ACKs cannot undo a requested stop. Matching inactive or error replies clear
  input intent, including errors accompanied by `active:true`; only a new
  explicit start can enable input. Duplicate inactive/error replies from an
  old session cannot cancel that new intent. Pending-start focus loss sends
  stop; active TUI focus loss may release without ending the session.
- **Lifetime.** A session holds the board's cable until its worker is joined.
  Programming invalidation closes it before taking the cable; starts are
  refused while programming. Detach closes registered keyboard sessions
  before taking device locks. Socket loss and daemon shutdown also close.
  No automatic restart occurs after reconnect or failure. An uncertain
  delivery cannot guarantee target release: no further codes are sent, the
  error is shown, and explicit recovery is required. Unconfirmed process
  cleanup keeps the cable unavailable, including failure after spawning but
  before the startup handshake returns. The cleanup handle and detach closer
  remain owned; another start, programming or detach cannot bypass them.
- **RTL convergence.** Every project board top binds the common
  `n2a_jtag_virtual` to the common endpoint and keeps no private JTAG
  keyboard tap ([consumers](../../src/common/jtag/HAS.md)).
