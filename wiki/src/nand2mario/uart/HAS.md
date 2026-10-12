# nand2mario UART loader architecture

`n2m_uart_loader` is the host side of the cartridge slot: over the
[common 8-N-1 PHY](../../common/uart/HAS.md) a host holds the core in
reset, writes and reads back an image through the
[load port](../cartridge/HAS.md#load-port), and releases the core to boot
it; the same link reads a displayed [frame snapshot](#frame-snapshot)
without stopping the core. Own protocol; 25 MHz, system reset domain. Out
of scope: flash or SD boot, other host peek, save-RAM persistence.

## Link

8-N-1, 115200 baud by default (`CLKS_PER_BIT` 217 at 25 MHz); the loader
passes the PHY's `CLKS_PER_BIT`/`FRAC_NUM`/`FRAC_DEN` (simulation uses 8
clocks per bit). No flow control: stop-and-wait, one frame then its
response.

## Frames

Every frame starts with sync `$A5` and ends with CRC-16/CCITT-FALSE
(polynomial `$1021`, init `$FFFF`, no reflection, no final XOR; check `$29B1`
over `"123456789"`), low byte first, over every byte after the sync.

| Byte | Request (host → loader) | Response (loader → host) |
| --- | --- | --- |
| 0 | `$A5` | `$A5` |
| 1 | command | status |
| 2 | address `[7:0]` | command (echo) |
| 3, 4 | address `[15:8]`, `[23:16]` | address `[7:0]`, `[15:8]` (echo) |
| 5 | length - 1 (1-256 bytes) | address `[23:16]` (echo) |
| 6 | payload (WRITE only) | length - 1 (echo) |
| 7 .. | ... | payload (READ, SNAP_READ with OK only) |
| last two | CRC | CRC |

Address field: `{2 reserved, RAM bit, offset[20:0]}`; bit 21 selects
cartridge RAM (offsets below 32 KiB) instead of ROM (below 2 MiB); `[23:22]`
must be zero.

| Command | Code | Address, length | Effect |
| --- | --- | --- | --- |
| PING | `$01` | zero, 1 | Status only. |
| HOLD | `$02` | zero, 1 | `hold_o` high from acceptance; idempotent. |
| RELEASE | `$03` | zero, 1 | Drop the hold; idempotent; the core starts at `$0100`. |
| WRITE | `$04` | range in store | Store the payload, only after the whole frame verified. |
| READ | `$05` | range in store | Answer the bytes. |
| SNAP_PIN | `$06` | zero, 1 | Pin the displayed frame; idempotent (keeps a pin). |
| SNAP_RELEASE | `$07` | zero, 1 | Release; idempotent. |
| SNAP_READ | `$08` | range in the 5,768-byte record | Answer record bytes. |

Status `{held, initialized, framing, timeout, overrun, code[2:0]}`: hold
after the command, backing initialized, and three flags sticky until
reported. Codes, decided in table order:

| Code | Name | Condition |
| --- | --- | --- |
| 0 | OK | Executed. |
| 1 | BAD_CRC | CRC mismatch; echo untrusted. |
| 2 | BAD_COMMAND | Unknown command. |
| 3 | BAD_ARGUMENT | PING, HOLD, RELEASE, SNAP_PIN, SNAP_RELEASE with nonzero address or length above 1. |
| 4 | NOT_HELD | WRITE or READ while not held. |
| 7 | NOT_PINNED | SNAP_READ with no pin. |
| 5 | BAD_ADDRESS | WRITE/READ: reserved bits or `offset + length` past the store. SNAP_READ: `address + length` past 5,768 (all 24 bits are the offset). |
| 6 | NO_FRAME | SNAP_PIN with no pin and no complete displayed frame (before the first, after LCD-off blank, core in reset). |

A non-OK code changes nothing (no write, hold and pin unchanged), so a
corrupted WRITE never leaves a partial image. WRITE and READ need the hold
because the load port and the running console share the backing.

## Frame snapshot

The commands drive the display's [frame snapshot](../display/HAS.md#frame-snapshot):
SNAP_PIN freezes the shown frame, SNAP_READ reads the 5,768-byte record in
at most 256-byte chunks (23 frames), SNAP_RELEASE resumes. None needs or
changes the hold.

The pin is in the core reset domain: HOLD, system reset or backing
re-initialization clears it and restarts frame IDs at 1, and a SNAP_READ
losing its pin mid-payload completes with `$00` (status already OK). The
host proves consistency by re-reading the header after the last chunk: same
bank and frame ID means the pin persisted; a closing on-screen flag high was
high throughout.

## Line events

| Event | Effect |
| --- | --- |
| Non-`$A5` byte outside a frame | Ignored. |
| Framing error (low stop bit) | Aborts a frame without response; sets `framing` (also outside a frame). |
| Frame incomplete for `RX_TIMEOUT_CLOCKS` (default 65,536 = 2.6 ms; at least ten bit periods) | Dropped without response; sets `timeout`. Host retry: wait for response or timeout, then resend. |
| Bytes during execute or respond | Dropped; sets `overrun`; the current frame completes. |

## Timing

Simple and rejected frames answer within a few clocks; WRITE after its
commit (one load write per byte: one clock on-chip, about 10 plus refresh on
SDRAM). READ and SNAP_READ bytes are fetched as sent (snapshot pixel byte
at most about 500 clocks against a 2,170-clock byte time at 115200). A
256-byte WRITE is about 23 ms on the wire: about 100 s per 1 MiB, 12 s per
128 KiB; a snapshot (about 6,000 bytes) about 0.55 s plus turnaround.

## Interface

[`n2m_uart_loader`](../../../../src/nand2mario/rtl/uart/n2m_uart_loader.sv):

| Port | Contract |
| --- | --- |
| `uart_rx_i`, `uart_tx_o` | 8-N-1 line, idle high. |
| `hold_o` | Core reset request; low after `reset_i`. |
| `backing_initialized_i` | Reported in status. |
| `load_request_o`, `load_ready_i`, `load_response_i` | [Load port](../cartridge/HAS.md#load-port): one outstanding. |
| `load_busy_o` | A load request is presented or owed (composition exclusivity against preload). |
| `snapshot_pin_o`, `snapshot_release_o` | One-cycle requests from an accepted SNAP_PIN/SNAP_RELEASE. |
| `snapshot_pinned_i`, `snapshot_available_i` | Pin and display-valid levels (NO_FRAME, NOT_PINNED, payload escape). |
| `snapshot_request_o`, `snapshot_ready_i`, `snapshot_response_i` | Snapshot byte port, one outstanding. |

`reset_i` clears hold, flags and any frame; the core reset it requests never
resets the loader.

## Architecture

[`n2m_loader_pkg`](../../../../src/nand2mario/rtl/uart/n2m_loader_pkg.sv):
sync, command and status encodings, address layout, payload bound,
`loader_state_t`, and helpers `crc16_byte`, `is_known_command`,
`has_payload`, `needs_address`, `needs_hold`, `reads_payload`,
`address_valid`. Snapshot record facts, port types and
`snapshot_range_valid` are in the [snapshot package](../display/HAS.md#architecture),
compiled into the loader target without the display package. The loader
wraps one `n2a_uart_rx`, one `n2a_uart_tx` and a 256 x 8
`n2m_dual_port_ram` payload buffer.

### State machine

| State | Role |
| --- | --- |
| `IDLE` | Wait for `$A5`; entering `CMD` seeds the CRC. |
| `CMD`, `ADDR0-2`, `LEN` | Header into `cmd_q`, `addr_q[23:0]`, `len_q`, accumulating `crc_q`; then `PAYLOAD` if `has_payload`, else `CRC_LO`. |
| `PAYLOAD` | `len_q + 1` bytes into buffer port A at `index_q`. |
| `CRC_LO`, `CRC_HI` | Received CRC; `crc_match_q`. |
| `DECIDE` | One clock: status code in table order; HOLD/RELEASE act; an accepted SNAP_PIN/RELEASE pulses its output (the display applies it on the same edge from the same registered levels); status latched with the flags, which clear; `COMMIT_READ` for accepted WRITE, else `RESPOND_HEADER`. |
| `COMMIT_READ`, `COMMIT_REQUEST`, `COMMIT_WAIT` | Per byte: buffer port B read, load write at `addr_q[20:0] + index_q` until accepted, wait completion. |
| `RESPOND_HEADER` | Seven bytes, CRC from status on; then `RESPOND_READ_REQUEST` for accepted READ/SNAP_READ, else `RESPOND_CRC_LO`. |
| `RESPOND_READ_REQUEST`, `_WAIT`, `_BYTE` | Per byte: load read (READ) or snapshot request at `addr_q + index_q`; transmit and fold into the CRC. For SNAP_READ, `snapshot_pinned_i` low in request or wait substitutes `$00`. |
| `RESPOND_CRC_LO`, `RESPOND_CRC_HI` | Response CRC, `IDLE`. |

A framing pulse or `timed_out` while receiving (`CMD`-`CRC_HI`) forces
`IDLE`; `timeout_count_q` counts byte-free clocks (`N2A_ASSERT_PARAM`: at
least ten bit periods); a byte while executing sets `overrun_q`. Besides
the buffer there are about 130 flop bits. `tx_byte_q` loads only while
`tx_pending_q` is low; the PHY's `byte_ready_o` clears it.
`load_request_o` is valid in `COMMIT_REQUEST` and in
`RESPOND_READ_REQUEST` of a READ (`ram` = address bit 21);
`snapshot_request_o` in `RESPOND_READ_REQUEST` of a pinned SNAP_READ;
`load_busy_o` covers load states only. Fatal assertions: responses only in
waiting states; buffer word valid at commit; known ready, response and
receive line.

## Host tool

[`cart_loader.py`](../../../../src/nand2mario/tools/cart_loader.py) encodes
frames (shared with the benches) and runs a bounded stop-and-wait session:
responses are found by SYNC (skipping at most two frames of noise);
timeouts, malformed frames and bad CRCs drain and resend; CRC-valid replies
with mismatched echoes are stale (at most four discarded); BAD_CRC is
retried, other non-OK codes are final. Image load is HOLD, 256-byte chunks
with optional READ-back, RELEASE; transports are pyserial (`--port`) and a
request dump (`--dump`); `--ping` reports status. A snapshot runs
SNAP_RELEASE, SNAP_PIN, chunks, the header again, SNAP_RELEASE; a changed
header fails; the final release is attempted on every exit path and an
unconfirmed one is reported; read/write timeouts and the deadline cap all
port I/O.

On the board the loader runs on Arduino D0/D1 through a 3.3 V adapter
([board](../fpga/HAS.md#pins-and-electrical-interfaces)), driven by the
[board tool](../../../tools/n2m-board/SPEC.md#operator-commands) `load`;
[`frame_snapshot.py`](../../../../src/nand2mario/tools/frame_snapshot.py)
captures and decodes snapshots ([board tools](../../../tools/n2m-board/SPEC.md#frame-snapshot)).

## Files

| Path | Role |
| --- | --- |
| [`rtl/uart/`](../../../../src/nand2mario/rtl/uart/) | Package and loader |
| [`dv/uart/loader_model.py`](../../../../src/nand2mario/dv/uart/loader_model.py) | Protocol model |
| [`dv/uart/`](../../../../src/nand2mario/dv/uart/) fixture and test | [DV](DV.md) |
| [`tools/cart_loader.py`](../../../../src/nand2mario/tools/cart_loader.py), [`tools/tests/test_cart_loader.py`](../../../../src/nand2mario/tools/tests/test_cart_loader.py) | Host tool and unit test |
