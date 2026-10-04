# Chip-to-chip (c2c) GPIO bridge playground

This experiment defines the IO protocol between two FPGA boards joined by
jumper wires on their 40-pin GPIO headers: the Terasic DE2-115 (`JP5`) and
the DE10-Lite (`JP1`). Every board runs the same node. A host on one board's
console UART can peek and poke the control registers (CR) and burst-read and
burst-write the word memory of its own node or of the far node. The far node
may later host a CPU, an accelerator or more nodes; the link does not depend
on what sits behind it. The verification plan is [DV](DV.md).

Status: Verilator simulation only. No board image, pin assignment or physical
result exists yet.

## Board wiring

Both headers share the Terasic layout: pins 1-10 are `GPIO[0..9]`, 11 is 5 V,
12 is GND, 13-28 are `GPIO[10..25]`, 29 is 3.3 V, 30 is GND and 31-40 are
`GPIO[26..35]`. Pins 1-2 (DE2-115 console UART, DE10-Lite PS/2), 3-4
(DE10-Lite alternative UART) and GND pin 12 stay with their current owners.
The bridge uses pins 25-28 and 30-40.

On each board an **odd pin is an output and the even pin beside it is the
matching input**. Each jumper runs from an odd pin on one board to the same
pair's even pin on the other board, so both boards use identical RTL and pin
roles. The two jumpers of a pair share a colour. Never connect pin 11 (5 V) or
pin 29 (3.3 V). The DE2-115 `JP6` I/O voltage jumper selects 3.3 V; the
DE10-Lite header is 3.3 V LVTTL.

| Pair | Colour | Odd pin (output) | Even pin (input) |
| --- | --- | --- | --- |
| 25/26 | purple | `READY_N` (`GPIO[22]`) | `PEER_READY_N` (`GPIO[23]`) |
| 27/28 | brown | `TX_REQ` (`GPIO[24]`) | `RX_REQ` (`GPIO[25]`) |
| 30 | black | GND to GND (one jumper) | |
| 31/32 | red | `TX_D0` (`GPIO[26]`) | `RX_D0` (`GPIO[27]`) |
| 33/34 | orange | `TX_D1` (`GPIO[28]`) | `RX_D1` (`GPIO[29]`) |
| 35/36 | yellow | `TX_D2` (`GPIO[30]`) | `RX_D2` (`GPIO[31]`) |
| 37/38 | green | `TX_D3` (`GPIO[32]`) | `RX_D3` (`GPIO[33]`) |
| 39/40 | blue | `RX_ACK` (`GPIO[34]`) | `TX_ACK` (`GPIO[35]`) |

Inputs need weak pull-ups so an unconfigured peer reads as absent.

## Link (`n2p_c2c_link`)

The boards share no clock. Each direction carries one 4-bit nibble per
two-phase handshake, with no timing constraint between the boards:

1. The sender drives `TX_D[3:0]`, then one cycle later toggles `TX_REQ`, and
   holds both until the acknowledge level equals the request level.
2. The receiver synchronizes `RX_REQ` (three flip-flops) and `RX_D` (two). A
   synchronized request level different from its `RX_ACK` is a new nibble; it
   captures `RX_D` and copies the request level to `RX_ACK`.

A byte is its low nibble then its high nibble. The receiver acknowledges a
high nibble only when its one-byte output register is free, so back-pressure
travels through the handshake. The extra request stage lets data lag the
request on the wires by up to about one sender cycle plus one receiver cycle.
At 25 MHz on both sides a byte takes about 16 cycles, about 1.5 MB/s each
way, full duplex.

`READY_N` is active low and is held high for `UP_DELAY` cycles (16) after
every local reset, so even a short reset is visible to the peer. The link is
up after the peer has been seen ready for `UP_DELAY` cycles and drops as soon
as it is not. While down, both halves hold their reset state, so both sides
restart with request and acknowledge at zero; bytes in flight are lost.

## Node (`n2p_c2c_node`)

The node has a UART port (8N1, `CLKS_PER_BIT`), a c2c port, the CR file and a
`MEM_WORDS` x 32 memory (1024 words by default, one M9K-backed `n2a_sync_ram`).
One transaction is in flight at a time and the UART host has priority when
idle. A system has one host.

### Frames

All multibyte fields are little-endian. A request is:

| Byte | Field |
| --- | --- |
| 0 | command: bits 7:6 hops, bits 5:2 reserved (zero), bits 1:0 operation |
| 1 | word count minus one (1..256 words) |
| 2-3 | word address |
| 4.. | writes only: 4 x count data bytes |

Operations: 0 CR write, 1 CR read, 2 memory write, 3 memory read. A response
is one status byte, followed by 4 x count data bytes only for a successful
read. Status values:

| Status | Byte | Meaning |
| --- | --- | --- |
| OK | `K` (`0x4b`) | Done. |
| BAD_CMD | `C` (`0x43`) | Reserved command bits set. |
| RANGE | `R` (`0x52`) | Address plus count beyond the CR file or memory. |
| NO_ROUTE | `N` (`0x4e`) | Nonzero hops with no next node, or the link went down. |

A rejected write frame's data bytes are consumed before the status is sent, so
the next request starts on a frame boundary.

### Routing

Hops 0 executes on this node. A request from the UART with nonzero hops goes
out of the c2c port with hops decremented; the far node's response streams
back to the UART unchanged. A request that arrives from the link with nonzero
hops has no further route in a two-node line and returns NO_ROUTE. If the link
is down, or drops before the far status arrives, the near node returns
NO_ROUTE. If it drops after part of a read response has been sent, the host
sees a short response and detects it with its own timeout.

A request that arrived over the link is aborted the moment the link goes
down: the node drops it, sends nothing more for it, and returns to idle. The
link's own reset discards bytes in flight. So when the requesting node resets
or disappears mid-transaction, no remaining response or data byte can reach
it as a new frame after the link recovers.

A frame that makes no progress for `TIMEOUT_CYCLES` (2^20, about 42 ms at
25 MHz) returns the engine to idle. The host sends a frame without gaps and
waits at least this long after a failed or partial exchange before resending.

### Control registers

Word addresses; reads outside 0-8 return zero, writes to read-only or unused
words are ignored, and an access beyond word 15 is RANGE.

| Word | Name | Access | Value |
| --- | --- | --- | --- |
| 0 | `ID` | RO | `0xc2c0_000N`, N = `NODE_ID` |
| 1 | `SCRATCH0` | RW | reset 0 |
| 2 | `SCRATCH1` | RW | reset 0 |
| 3 | `LED` | RW | reset 0; low bits drive board LEDs |
| 4 | `STATUS` | RO | bit 0 link up, bit 1 peer ready, bit 2 UART overflow, bit 3 UART framing error (sticky) |
| 5 | `TX_BYTES` | RO | bytes sent on the link |
| 6 | `RX_BYTES` | RO | bytes received from the link |
| 7 | `REQUESTS` | RO | requests executed on this node |
| 8 | `MEM_WORDS` | RO | memory size in words |

The memory has no reset; its contents survive a node reset.

## Limits and next steps

No CRC or retry; one host and one outstanding transaction; a two-node line
only. Board top levels, pin assignments with pull-ups, and a host tool over
the [frame helper](../../../../src/nand2playground/tools/c2c_frames.py) are the
board follow-up. nand2linux integration follows a working board pair. A
faster physical layer can reuse the same wires, with `TX_REQ` as a forwarded
clock and `ACK` as a credit return.
