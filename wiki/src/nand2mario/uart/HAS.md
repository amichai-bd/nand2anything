# nand2mario UART loader high-level architecture

## Purpose

The UART cartridge loader is the host side of the cartridge slot. Over the
common 8-N-1 byte PHY ([common UART HAS](../../common/uart/HAS.md)) a host
holds the console core in reset, writes a cartridge image into the
cartridge backing through the [load port](../cartridge/HAS.md#load-port),
reads it back for verification and releases the core, which then boots the
image as if the cartridge had been inserted. The protocol is nand2mario's
own, documented here; the byte PHY is consumed at its documented boundary
and nothing of the reference UART stack is copied
([source lineage](../source-lineage.md)). The [MAS](MAS.md) owns the
implementation, the [DV plan](DV.md) the verification, and the host tool
[`cart_loader.py`](../../../../src/nand2mario/tools/cart_loader.py) is the
reference host.

## Link

8-N-1 at 115200 baud by default (`CLKS_PER_BIT` 217 at 25 MHz); the loader
takes the common PHY's `CLKS_PER_BIT`/`FRAC_NUM`/`FRAC_DEN` so a board top or
a simulation target may choose another rate (the simulation targets use 8
clocks per bit). The protocol does not depend on the rate. No flow control:
the host sends one frame and waits for its response before the next
(stop-and-wait).

## Frames

Every frame starts with the sync byte `$A5` and ends with a CRC-16
(CRC-16/CCITT-FALSE: polynomial `$1021`, initial `$FFFF`, no reflection,
no final XOR; check value `$29B1` over `"123456789"`) sent low byte first,
over every byte after the sync.

Request (host to loader):

| Byte | Field |
| --- | --- |
| 0 | `$A5` |
| 1 | command |
| 2, 3, 4 | address, least significant byte first (24 bits) |
| 5 | length - 1 (`$00` to `$FF` for 1 to 256 bytes) |
| 6 .. | payload, `length` bytes, WRITE only |
| last two | CRC-16 over bytes 1 .. payload |

Response (loader to host):

| Byte | Field |
| --- | --- |
| 0 | `$A5` |
| 1 | status |
| 2 | command (echoed) |
| 3, 4, 5 | address (echoed) |
| 6 | length - 1 (echoed) |
| 7 .. | payload, `length` bytes, READ with status OK only |
| last two | CRC-16 over bytes 1 .. payload |

The address field is `{2 reserved bits, RAM bit, 21-bit offset}`: bits
`[20:0]` the byte offset, bit 21 selects the cartridge RAM store (offsets
below 32 KiB) instead of the ROM store (offsets below 2 MiB), bits `[23:22]`
must be zero.

Commands:

| Command | Code | Address, length | Effect |
| --- | --- | --- | --- |
| PING | `$01` | zero, length 1 | None; the response carries the status. |
| HOLD | `$02` | zero, length 1 | Requests the core reset (`hold_o` high) from the frame's acceptance on; idempotent. |
| RELEASE | `$03` | zero, length 1 | Drops the request; idempotent. The core starts at `$0100` with the loaded image. |
| WRITE | `$04` | a range inside the selected store | Stores the payload at `offset .. offset + length - 1`, only after the whole frame verified. |
| READ | `$05` | a range inside the selected store | Answers the `length` bytes of the range. |

Status byte: `{held, initialized, framing, timeout, overrun, code[2:0]}`.
`held` is the hold level after the command, `initialized` whether the
backing finished its power-up initialization (an SDRAM backing needs about
200 us after reset; the on-chip backing is always initialized). The three
flags are sticky events since the previous response and clear when the
response that reports them is sent. Codes, decided in this order:

| Code | Name | Condition |
| --- | --- | --- |
| 0 | OK | The frame executed. |
| 1 | BAD_CRC | The received CRC does not match; the echoed fields are untrusted. |
| 2 | BAD_COMMAND | Unknown command byte. |
| 3 | BAD_ARGUMENT | PING, HOLD or RELEASE with a nonzero address or a length above 1. |
| 4 | NOT_HELD | WRITE or READ while the core is not held. |
| 5 | BAD_ADDRESS | Reserved bits set, or `offset + length` beyond the selected store. |

Any code other than OK changes nothing: no byte is written, the hold level
does not change. A WRITE is committed only after its CRC verified, so a
corrupted frame never leaves a partial image. A WRITE or READ requires the
hold because the backing's load port and the running console share the
backing; reads of the live cartridge RAM are therefore taken with the core
held.

## Line events

- A byte that is not `$A5` while no frame is in progress is ignored (line
  noise, a late tail of an aborted frame).
- A framing error (low stop bit) anywhere aborts the frame in progress
  without a response and sets the `framing` flag; outside a frame it only
  sets the flag.
- A frame left incomplete for `RX_TIMEOUT_CLOCKS` clocks (65,536 by default,
  2.6 ms at 25 MHz, at least ten bit periods) is dropped without a response
  and sets the `timeout` flag. The host's retry guard is therefore "wait for
  the response or at least the timeout, then resend".
- Bytes arriving while a frame is executed or answered are dropped and set
  the `overrun` flag; the frame in progress completes normally. The host
  tool never causes this: it waits for the response.

## Timing

A response begins within a few clocks of the last request byte for PING,
HOLD, RELEASE and every rejected frame, and after the commit for an
accepted WRITE: one load-port write per byte, each waiting for the backing's
completion (one clock on the on-chip backing, about 10 plus any refresh
stall on SDRAM). A READ's payload bytes are read from the backing one at a
time as they are transmitted. At 115200 baud a 256-byte WRITE frame takes
about 23 ms on the wire and its commit under 1 ms on SDRAM, so a 1 MiB
image loads in roughly 100 s and a 128 KiB one in 12 s; the simulation
targets run the link at 8 clocks per bit.

## Interfaces

[`n2m_uart_loader`](../../../../src/nand2mario/rtl/uart/n2m_uart_loader.sv),
in the 25 MHz system reset domain:

| Port | Contract |
| --- | --- |
| `uart_rx_i`, `uart_tx_o` | The 8-N-1 line, idle high. |
| `hold_o` | Core reset request level; low after `reset_i`. |
| `backing_initialized_i` | Reported in the status byte. |
| `load_request_o`, `load_ready_i`, `load_response_i` | The cartridge [load port](../cartridge/HAS.md#load-port) records: at most one request outstanding, the next presented after the response. |
| `load_busy_o` | A load-port request is presented or awaits its response (the composition's exclusivity assertion against the direct preload port). |

`reset_i` clears the hold, the flags and any frame in progress. The loader
is never reset by the core reset it requests.

## Host tool

[`cart_loader.py`](../../../../src/nand2mario/tools/cart_loader.py) encodes
and decodes frames (shared by the simulation benches), runs the
stop-and-wait session with bounded recovery: it finds each response by its
SYNC byte (skipping at most two frames' worth of noise), treats a timeout, a
truncated or malformed frame or a CRC failure as a transport error that
drains the input (restoring framing) before the request is resent, and
discards a CRC-valid response whose echoed command, address or length
differs from the request as a stale or delayed reply to an earlier request,
reading on for at most four such frames. Every command is idempotent, so a
retry after a lost reply is safe; a BAD_CRC answer's echo is untrusted and
exempt from the check and is retried; a BAD_COMMAND, BAD_ARGUMENT, NOT_HELD
or BAD_ADDRESS answer is final. It loads an image: HOLD, every 256-byte
chunk, optionally READ every chunk back and compare, RELEASE. It uses pyserial for a board port (`--port`, optional
dependency) or writes the request stream to a file (`--dump`) for
inspection; `--ping` reports the status. On the board the loader runs on
Arduino D0/D1 at 115200 baud through a 3.3 V adapter
([board top](../fpga/HAS.md#pins-and-electrical-interfaces)), driven by the
board tool's `load` ([board tools](../../../tools/n2m-board/SPEC.md#operator-commands));
the tool is simulation-tested through its unit test and through the
benches that use its encoder.

## Consumers and verification

[`n2m_system`](../system/HAS.md#reset-domains) composes the loader, feeds
its hold into the core reset and arbitrates its load port with the direct
preload port in front of the backing. Verification obligations are in
[DV.md](DV.md); the [system SDRAM boot test](../system/DV.md#n2m_system-sdram-boot)
loads a multi-bank image through this protocol into the SDRAM backing.

## Out of scope here

Flash or SD boot sources, a host-visible debug/peek interface into the
console, save-RAM persistence policy and physical runs.
