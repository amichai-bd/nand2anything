# Chip-to-chip (c2c) GPIO bridge playground

This experiment defines the IO protocol between two FPGA boards joined by
jumper wires on their 40-pin GPIO headers: the Terasic DE2-115 (`JP5`) and
the DE10-Lite (`JP1`). Every board runs the same node. A host on one board's
console UART can peek and poke the control registers (CR) and burst-read and
burst-write the word memory of its own node or of the far node. The far node
may later host a CPU, an accelerator or more nodes; the link does not depend
on what sits behind it. The verification plan is [DV](DV.md).

Status: board wrappers and Quartus projects are provided for both boards,
with a host tool and a two-clock Verilator composition. This is software,
simulation and synthesis qualification, not physical validation. Under the
[owner-authorized acceptance amendment](https://github.com/amichai-bd/nand2anything/issues/134#issuecomment-6100758804),
no board programming, wiring, webcam result or electrical link behavior is
claimed. The separate nand2mario DE10-Lite task #484 remains parked.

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

Inputs have weak pull-ups so an unconfigured peer reads as absent; all link
outputs request Quartus's minimum current strength. Each output goes only to
the peer's matching input, never to another output.

### Board images and pin provenance

[`n2p_c2c_de2_115`](../../../../src/nand2playground/fpga/n2p_c2c_de2_115.sv)
uses node ID 1, the JP5 pins 1/2 UART at 115200 baud, `LEDR[17:0]` from the
LED CR and the first green LED for link-up.
[`n2p_c2c_de10_lite`](../../../../src/nand2playground/fpga/n2p_c2c_de10_lite.sv)
uses node ID 2, `LEDR[8:0]` from the LED CR and `LEDR[9]` for link-up. Its
UART is tied idle inside the design: JP1 pins 1..4 are not assigned by this
image, preserving their PS/2 and alternate-UART owners. Higher LED CR bits
remain readable but do not drive LEDs.

The wrappers share `n2p_c2c_board`, which reuses the unchanged node, link,
UART, reset synchronizer and RAM. One resettable divide-by-two register makes
25 MHz from the 50 MHz oscillator and is assigned to a global clock network;
the SDC declares that generated clock. This simple clock has the same RTL in
simulation and synthesis, with no PLL model or extra source backend. Holding
KEY0 low stops the divider and asynchronously asserts the reset synchronizer.
While reset is asserted the wrapper forces READY_N high and LEDs/link-up low,
so the peer cannot mistake a stopped clock for a ready node. On release the
node remains reset for two 25 MHz edges, then the link's normal UP_DELAY
sequence runs. The RAM contents survive logical reset; reprogramming an FPGA
is not promised to preserve them.

Quartus selects the existing `n2a_sync_ram_intel` backend: 1024 x 32 bits in
M9K blocks. The DE2-115 QSF overrides its device family to Cyclone IV E; the
DE10-Lite uses MAX 10. Verilator selects the portable single-port RAM with
the same synchronous read/write contract.

GPIO package pins below are transcribed from the Terasic
[DE2-115 manual, table 4-12](https://www.terasic.com.tw/attachment/archive/502/DE2_115_User_manual.pdf)
and [DE10-Lite manual, table 3-7](https://e2e.ti.com/cfs-file/__key/communityserver-discussions-components-files/73/DE10_2D00_Lite_5F00_User_5F00_Manual.pdf)
(the latter is Terasic's June 5, 2020 manual hosted by TI). Clock, KEY0,
LED and DE2 console locations additionally match the reviewed local
nand2linux DE2-115 and playground DMA DE10-Lite QSFs. Structural tests audit
these facts and reject duplicate package pins.

| GPIO | Signal | DE2-115 package pin | DE10-Lite package pin |
| --- | --- | --- | --- |
| 22 | READY_N | AG25 | AA9 |
| 23 | PEER_READY_N | AD25 | Y8 |
| 24 | TX_REQ | AH25 | AA8 |
| 25 | RX_REQ | AE25 | Y7 |
| 26 | TX_D0 | AG22 | AA7 |
| 27 | RX_D0 | AE24 | Y6 |
| 28 | TX_D1 | AH22 | AA6 |
| 29 | RX_D1 | AF26 | Y5 |
| 30 | TX_D2 | AE20 | AA5 |
| 31 | RX_D2 | AG23 | Y4 |
| 32 | TX_D3 | AF20 | AB3 |
| 33 | RX_D3 | AH26 | Y3 |
| 34 | RX_ACK | AH23 | AB2 |
| 35 | TX_ACK | AG26 | AA2 |

The shared SDC constrains the 50/25 MHz clocks and explicitly declares the
asynchronous pin interfaces. Only external paths are excepted; synchronizer
inter-stage and all engine/RAM paths stay timed. The c2c bus is not sampled
against a forwarded clock: data precedes REQ by one full sender cycle, gets
two receive synchronizer stages against REQ's three, and remains stable until
ACK returns. Those assumptions need real-cable validation before board use.

### Native-tool diagnostic disposition

The bounded Quartus qualification permits these understood diagnostics; it
must still reject timing violations, ignored constraints, unconstrained
endpoints, unexpected pin assignments and any unexplained new warning:

- **292013 (both boards):** LogicLock requires a subscription. These small
  projects use no LogicLock regions; native fitting completes without that
  optional feature. This is a tool-edition notice, not a failed constraint.
- **15714 (DE2-115 only):** the I/O-assignment detail identifies only the
  18 red LEDs and the green link LED as missing explicit slew-rate settings.
  Their fitted defaults are slew setting 2 and minimum 4 mA drive. These are
  human-visible status outputs, not clocks or link timing signals; retaining
  the board flow's default is safe for the software/synthesis qualification.
  Link and UART outputs are not in this warning's detail.
- **169177 (both boards):** the 3.3/3.0/2.5 V interface advisory refers to
  Intel AN 447. The native fit does not prove overshoot, clamp-current or
  external-voltage compliance. It remains an explicit physical validation
  limitation; correct board voltages and electrical checks are prerequisites
  for any later authorized cable/board experiment.

`check_timing` also reports advisory rows for no virtual clock, equal zero
minimum/maximum I/O delays, and output delays referring to a generated clock.
Those delays only classify deliberately false-pathed asynchronous pins;
there is no synchronous off-board launch/capture relationship or claimed
cable timing budget. They do not waive internal paths. Clock, generated-clock,
missing/partial-delay, loop, latch and uncertainty checks must remain clear,
and both setup/hold unconstrained-path inventories must be zero. Report
these advisory counts explicitly rather than describing `check_timing` as
having no findings. Fitted global-clock routing and all available operating
corners remain part of the acceptance checks in [DV](DV.md).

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

## Host tool

[`c2c_host.py`](../../../../src/nand2playground/tools/c2c_host.py) uses the
existing frame helper. Addresses/counts are word units; burst files contain
1..256 little-endian 32-bit words. It defaults to a side-effect-free dry-run,
prints the exact frame, and opens a serial port only with `--execute --port`.
The default hop count is 1; use `--hops 0` for the local node.

```sh
python3 src/nand2playground/tools/c2c_host.py peek 0
python3 src/nand2playground/tools/c2c_host.py --dry-run poke 3 0x1a5
python3 src/nand2playground/tools/c2c_host.py burst-write 0 words.bin
python3 src/nand2playground/tools/c2c_host.py burst-read 0 256 --output readback.bin
python3 src/nand2playground/tools/c2c_host.py verify 0 words.bin
# Add --execute --port <authorized-console> before the subcommand for hardware.
```

`verify` reads and compares every word; it does not write memory. A transfer
has one whole-exchange deadline (2 seconds by default), bounded serial calls,
explicit status checks and byte/transaction counts. There is no automatic
retry: a failed or short exchange may have partly executed a write. The API
requires explicit `recover()` after an incomplete exchange; the CLI uses the
same recovery on opening a port. Recovery drains queued transmission and
incoming bytes, then requires 50 ms of continuous input quiet with no queued
output (longer than the node's 42 ms frame timeout). Any activity restarts the
quiet interval, so the tail of an 89 ms, 256-word response cannot contaminate
the next request even after a short host deadline. Recovery itself has a
bounded deadline (at least 2 seconds by default); failure leaves the API
blocked. Inspect uncertain writes before deciding to repeat them.

## Limits and next steps

No CRC or retry; one host and one outstanding transaction; a two-node line
only. The physical board pair is unverified; nand2linux integration remains
out of scope and follows a physically working pair. A
faster physical layer can reuse the same wires, with `TX_REQ` as a forwarded
clock and `ACK` as a credit return.
