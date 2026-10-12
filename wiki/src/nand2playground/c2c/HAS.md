# Chip-to-chip (c2c) GPIO bridge

A DE2-115 (`JP5`) and a DE10-Lite (`JP1`) are jumpered on their 40-pin GPIO
headers and run the same node; a host on one console UART peeks and pokes
control registers (CR) and bursts word memory of either node.

**Evidence boundary:** software, simulation and synthesis qualification only.
Under the [acceptance amendment](https://github.com/amichai-bd/nand2anything/issues/134#issuecomment-6100758804)
no board programming, wiring, webcam or electrical link behavior is claimed.

## Board wiring

Header (both boards): pins 1-10 `GPIO[0..9]`, 11 5 V, 12 GND, 13-28
`GPIO[10..25]`, 29 3.3 V, 30 GND, 31-40 `GPIO[26..35]`. Pins 1-4 and 12 keep
their owners. The bridge uses pins 25-28 and 30-40: each **odd pin is an output
wired to the same pair's even input pin** on the other board, so both run
identical RTL. Never connect pin 11 or 29. 3.3 V I/O (DE2-115 `JP6`); inputs
have weak pull-ups (absent peer reads idle), outputs minimum current strength.

| Pair | Colour | Output (odd) | Input (even) | DE2-115 out/in | DE10-Lite out/in |
| --- | --- | --- | --- | --- | --- |
| 25/26 | purple | `READY_N` `GPIO[22]` | `PEER_READY_N` `GPIO[23]` | AG25 / AD25 | AA9 / Y8 |
| 27/28 | brown | `TX_REQ` `GPIO[24]` | `RX_REQ` `GPIO[25]` | AH25 / AE25 | AA8 / Y7 |
| 30 | black | GND to GND (one jumper) | | | |
| 31/32 | red | `TX_D0` `GPIO[26]` | `RX_D0` `GPIO[27]` | AG22 / AE24 | AA7 / Y6 |
| 33/34 | orange | `TX_D1` `GPIO[28]` | `RX_D1` `GPIO[29]` | AH22 / AF26 | AA6 / Y5 |
| 35/36 | yellow | `TX_D2` `GPIO[30]` | `RX_D2` `GPIO[31]` | AE20 / AG23 | AA5 / Y4 |
| 37/38 | green | `TX_D3` `GPIO[32]` | `RX_D3` `GPIO[33]` | AF20 / AH26 | AB3 / Y3 |
| 39/40 | blue | `RX_ACK` `GPIO[34]` | `TX_ACK` `GPIO[35]` | AH23 / AG26 | AB2 / AA2 |

Pins come from the [DE2-115 manual, table 4-12](https://www.terasic.com.tw/attachment/archive/502/DE2_115_User_manual.pdf)
and [DE10-Lite manual, table 3-7](https://e2e.ti.com/cfs-file/__key/communityserver-discussions-components-files/73/DE10_2D00_Lite_5F00_User_5F00_Manual.pdf)
(June 5, 2020); clock, KEY0, LED and console pins match the nand2linux and DMA
QSFs. Structural tests audit them and reject duplicates.

## Board images

| Top | Node ID | UART | LEDs |
| --- | --- | --- | --- |
| [`n2p_c2c_de2_115`](../../../../src/nand2playground/fpga/n2p_c2c_de2_115.sv) | 1 | JP5 pins 1/2, 115200 baud | `LEDR[17:0]` from the LED CR; first green LED is link-up |
| [`n2p_c2c_de10_lite`](../../../../src/nand2playground/fpga/n2p_c2c_de10_lite.sv) | 2 | Tied idle; JP1 pins 1-4 unassigned | `LEDR[8:0]` from the LED CR; `LEDR[9]` link-up |

Both wrap `n2p_c2c_board` (node, link, UART, reset synchronizer, RAM
unchanged). A resettable divide-by-two register makes 25 MHz from 50 MHz on a
global network (no PLL). KEY0 low stops it and asserts reset, during which
`READY_N` is forced high and LEDs low; the node then stays reset two edges
before `UP_DELAY`. RAM survives logical reset, not reprogramming. Quartus uses
`n2a_sync_ram_intel` (1024 x 32, M9K; DE2-115 family overridden to Cyclone IV
E), Verilator the portable RAM. The shared SDC constrains the 50/25 MHz clocks
and excepts only external asynchronous pins. Data precedes REQ by one sender
cycle, gets two receive stages to REQ's three and is held until ACK, pending
real-cable validation.

### Native-tool diagnostic disposition

Qualification must reject timing violations, ignored constraints, unconstrained
endpoints, unexpected pins and any unexplained new warning. Permitted:

| Code | Boards | Disposition |
| --- | --- | --- |
| 292013 | both | LogicLock subscription notice; no regions used. |
| 15714 | DE2-115 | Only the 19 status LEDs lack explicit slew (defaults slew 2, 4 mA). |
| 169177 | both | AN 447 voltage advisory; overshoot and clamp compliance stay a physical prerequisite. |

`check_timing` advisories (no virtual clock, zero I/O delays, output delays on
a generated clock) only classify false-pathed pins and are reported as counts;
all other checks stay clear and unconstrained-path inventories are zero.

## Link (`n2p_c2c_link`)

No shared clock. Each direction carries one 4-bit nibble per two-phase
handshake:

1. The sender drives `TX_D[3:0]`, toggles `TX_REQ` one cycle later, and holds
   both until the acknowledge level equals the request level.
2. The receiver synchronizes `RX_REQ` (three flops) and `RX_D` (two); a request
   level differing from its `RX_ACK` is a new nibble, captured, and the level is
   copied to `RX_ACK`.

A byte is low then high nibble; the high nibble is acknowledged only when the
one-byte output register is free. The extra request stage tolerates data lag of
about one sender plus one receiver cycle. A byte takes about 16 cycles at
25 MHz (about 1.5 MB/s each way, full duplex).

`READY_N` (active low) stays high `UP_DELAY` (16) cycles after every reset; the
link is up after the peer is ready for `UP_DELAY` cycles and drops at once
otherwise, holding both halves in reset (in-flight bytes lost).

## Node (`n2p_c2c_node`)

UART port (8N1, `CLKS_PER_BIT`), c2c port, CR file and a `MEM_WORDS` x 32
memory (default 1024, one `n2a_sync_ram`, no reset). One transaction at a time;
the UART host has priority when idle; one host per system.

### Frames

Little-endian. Request: byte 0 command (bits 7:6 hops, 5:2 reserved zero, 1:0
operation: 0 CR write, 1 CR read, 2 memory write, 3 memory read); byte 1 word
count minus one (1..256); bytes 2-3 word address; writes then carry 4 x count
data bytes. Response: one status byte, then 4 x count data bytes only for a
successful read. A rejected write's data is consumed before the status.

| Status | Byte | Meaning |
| --- | --- | --- |
| OK | `K` (`0x4b`) | Done. |
| BAD_CMD | `C` (`0x43`) | Reserved bits set. |
| RANGE | `R` (`0x52`) | Address plus count beyond the CR file or memory. |
| NO_ROUTE | `N` (`0x4e`) | Nonzero hops with no next node, or link down. |

### Routing

Hops 0 executes locally. A UART request with nonzero hops is forwarded with
hops decremented and the response streamed back; a link request with nonzero
hops gets NO_ROUTE. Link down before the far status gives NO_ROUTE; mid-response
leaves a short response the host times out. A link-originated request is
dropped when the link drops, so none of it arrives as a new frame after
recovery. A frame idle for `TIMEOUT_CYCLES` (2^20, about 42 ms) resets the
engine; hosts send frames without gaps and wait that long before resending.

### Control registers

Reads of 9-15 return zero, writes to read-only or unused words are ignored,
beyond word 15 is RANGE.

| Word | Name | Access | Value |
| --- | --- | --- | --- |
| 0 | `ID` | RO | `0xc2c0_000N`, N = `NODE_ID` |
| 1, 2 | `SCRATCH0`, `SCRATCH1` | RW | reset 0 |
| 3 | `LED` | RW | reset 0; low bits drive LEDs |
| 4 | `STATUS` | RO | bit 0 link up, 1 peer ready, 2 UART overflow, 3 UART framing error (sticky) |
| 5, 6 | `TX_BYTES`, `RX_BYTES` | RO | link bytes sent, received |
| 7 | `REQUESTS` | RO | requests executed here |
| 8 | `MEM_WORDS` | RO | memory size in words |

## Host tool

[`c2c_host.py`](../../../../src/nand2playground/tools/c2c_host.py) uses the
frame helper (`c2c_frames.py`); addresses and counts are words, burst files hold
1..256 little-endian 32-bit words. Default is a side-effect-free dry-run that
prints the frame; a port opens only with `--execute --port`. Default hops 1;
`--hops 0` is local.

```sh
python3 src/nand2playground/tools/c2c_host.py peek 0     # also poke, burst-write, burst-read, verify
python3 src/nand2playground/tools/c2c_host.py burst-read 0 256 --output readback.bin
```

`verify` only reads. Each exchange has a 2 s default deadline and explicit
status checks; no automatic retry, since a failed exchange may have partly
written. After an incomplete exchange `recover()` (run by the CLI on open)
drains I/O and requires 50 ms of continuous quiet (above the 42 ms node
timeout, so an 89 ms 256-word tail cannot leak into the next request), within
its own deadline of at least 2 s; failure blocks the API.

## Limits

No CRC or retry; one host, one transaction, two nodes; physical pair and
nand2linux integration unverified.
