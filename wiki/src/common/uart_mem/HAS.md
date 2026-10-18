# UART memory endpoint

`n2a_uart_mem` lets a host hold the CPU, write and verify memory, set the
entry state and release the CPU. It also lets the host read memory while the
CPU keeps running. It is the hardware side of the
[bench endpoint](../../../tools/bench/SPEC.md#uart-memory-endpoint). The host
library is [`tools/bench/uart_mem.py`](../../../../tools/bench/uart_mem.py).

The block sits between the [common PHYs](../uart/HAS.md) and the project's
own UART traffic, and it is a bus master on the project's bus. The project
supplies its map as parameters. Address decode, the meaning of "held" and the
CPU stall per access stay in a thin project adapter.

| Consumer | Adapter | Held means |
| --- | --- | --- |
| nand2doom [`n2d_uart_debug`](../../nand2doom/io/HAS.md#uart-memory-endpoint), all boards | `n2d_uart_mem_port` | Maintained Halt |
| nand2linux [DE2-115 platform](../../nand2linux/platform/HAS.md), integration under #628 | `n2l_uart_mem_link`, `n2l_uart_mem_hold`, `n2l_uart_mem_port`, `n2l_uart_mem_epoch` | Hart stopped, caches cleaned and invalidated, memory traffic drained; the platform owns the separate N2B1 Entry/Release epoch |

<!-- wiki-budget: the wire format, status order, sharing and arbitration rules are a register-level contract for RTL, host library and every adopting project -->

## Reuse

Surveyed before design. Nothing is copied.

| Path | Kept | Not kept |
| --- | --- | --- |
| nand2tetris `hack_uart_bridge` | one CPU stall per accessed word; shared transmitter | no framing or integrity check; data space only |
| nand2doom N2D1, bulk and stream | CRC-8/ATM header and zlib CRC-32 payload; router that claims at a project frame boundary | halt-only access; three protocols |
| nand2mario loader and snapshot | hold/release; read bytes fetched as sent | CRC-16; whole-frame staging buffer |

## Interface

All ports are on `clk_i`, with asynchronous active-high `reset_i`, the PHY
reset domain.

| Group | Ports | Contract |
| --- | --- | --- |
| PHY | `rx_byte_i`, `rx_valid_i`, `rx_error_i`; `tx_byte_o`, `tx_valid_o`, `tx_ready_i` | The common PHY byte handshakes. |
| Project traffic | `down_rx_*_o`; `down_tx_byte_i`, `down_tx_valid_i`, `down_tx_ready_o`; `down_idle_i`; `owner_o` | See [UART sharing](#uart-sharing). |
| Passive lifecycle | `frame_start_o`, `frame_abort_o`, `header_valid_o`, `response_done_o`, `command_o`, `response_status_o` | Start marks a claimed SOF; abort marks discard entry or an incomplete frame returning idle; header-valid marks a CRC-valid header (not necessarily an accepted command). Response-done marks acceptance of the final CRC byte by the PHY, with its command and final status. Physical FIFO/shifter drain is a separate consumer obligation. These outputs do not alter existing effects or framing. |
| CPU control | `hold_o`, `hold_ack_i`, `release_o`, `entry_valid_o`, `entry_addr_o` | `hold_o` is a level. `hold_ack_i` means the CPU is held and memory is coherent for direct access. The other outputs are one-cycle pulses. |
| Bus master | `mem_req_valid_o`, `mem_req_ready_i`, `mem_req_write_o`, `mem_req_addr_o`, `mem_req_wdata_o`; `mem_rsp_valid_i`, `mem_rsp_rdata_i`, `mem_rsp_error_i` | Word aligned, full-word writes, one request outstanding. The project answers every accepted request once. |

| Parameter | Default | Meaning |
| --- | ---: | --- |
| `PROJECT_ID` | 0 | Identify word 1. Four ASCII bytes by convention. |
| `WINDOW_COUNT`, `WINDOWS` | 1, 0 | 1..8 windows. Window `w` is `{attributes, size, base}` at bits `w*96 +: 96`. |
| `ENTRY_ADDR`, `ENTRY_ANY` | 0, 0 | Entry accepts exactly `ENTRY_ADDR`, or with `ENTRY_ANY` any aligned word in a writable window. |
| `MAX_LENGTH` | 4096 | Largest read or write payload in bytes: a multiple of four, 4..32768. |
| `GAP_CYCLES` | 1,000,000 | Longest gap between request bytes, and the quiet time that ends a discard. |
| `HOLD_TIMEOUT_CYCLES` | 1,000,000 | Longest wait for `hold_ack_i`. |
| `MEM_TIMEOUT_CYCLES` | 4096 | Longest wait for one bus request to be accepted and answered. |
| `LIVE_GAP_CYCLES` | 64 | Minimum clocks between accepted bus requests while `hold_ack_i` is low. |
| `HOLD_AT_RESET` | 0 | Reset value of `hold_o`. |

Window attributes: bit 0 write (held only), bit 1 read while held, bit 2
read while running.

## Framing

Little-endian. CRC-8/ATM: polynomial `0x07`, init 0, no reflection, no final
XOR. CRC-32: `zlib.crc32`.

| Request byte | Field | Response byte | Field |
| ---: | --- | ---: | --- |
| 0 | `0xa8` | 0 | `0x8a` |
| 1 | Version `0x01` | 1 | Version `0x01` |
| 2 | Command | 2 | Command OR `0x80` |
| 3 | Sequence | 3 | Sequence |
| 4..7 | Address | 4..5 | Payload length L |
| 8..9 | Length | 6.. | L payload bytes |
| 10 | CRC-8 over bytes 1..9 | 6+L | Status |
| 11.. | Write only: payload, then its CRC-32 | 7+L..10+L | CRC-32 over bytes 1..6+L |

- **Integrity.** The header CRC makes the length trustworthy before any
  effect. A bad header CRC gets no response: the endpoint keeps the link and
  consumes bytes until the line has been quiet for `GAP_CYCLES`. A PHY
  framing error inside a request does the same.
- **Writes are not staged.** Each payload word is written as it completes.
  A payload CRC failure answers checksum. The bytes in the declared range
  are then undefined, and nothing outside it is touched. A host treats this
  like a verify failure.
- **Gap.** A request that stalls for `GAP_CYCLES` between bytes is dropped
  without a response, and the link returns to the project.
- **One frame outstanding.** A byte received before the PHY accepts the
  status byte turns an OK status into overrun. That includes a byte received
  while the status waits for `tx_ready_i`. A byte received on the clock the
  status is accepted, or later, is dropped.

## Commands

Header checks run in this order. The first failure is the status, and a
failed request has no effect. A rejected write still consumes its payload and
CRC.

1. version;
2. command;
3. shape;
4. alignment;
5. window;
6. held state.

| Command | Code | Address, length | Effect and response payload |
| --- | ---: | --- | --- |
| Identify | `0x01` | 0, 0 | [Identity](#identify) words. |
| Hold | `0x02` | 0, 0 | Sets `hold_o`. OK once `hold_ack_i` is high. After `HOLD_TIMEOUT_CYCLES` it answers timeout and `hold_o` stays set. |
| Release | `0x03` | 0, 0 | Clears `hold_o` and pulses `release_o`. Always OK. |
| Entry | `0x04` | entry, 0 | Needs held. Pulses `entry_valid_o` with the address. |
| Write | `0x10` | aligned, 4..`MAX_LENGTH`, multiple of 4 | Needs held and a writable window. Writes words in ascending order. |
| Read | `0x11` | same | Needs a window readable in the current state. Returns L bytes. |

Statuses: OK `0x00`, version `0x01`, command `0x02`, checksum `0x03`,
alignment `0x04`, range `0x05`, length `0x06`, not held `0x07`, timeout
`0x08`, memory `0x09`, overrun `0x0a`.

- **Shape.** Identify, Hold and Release need zero address and length; Entry
  needs zero length.
- **Window.** The whole range `[address, address + length)` lies in one
  window with the needed attribute, using 33-bit end arithmetic, so it never
  wraps. A read of a held-only window while running answers not held. Any
  other miss answers range.
- **Memory errors.** A bus error answers memory; a bus timeout answers
  timeout. No further request is issued for that frame. A read keeps its
  length, and every byte after the failure is zero. An accepted request that
  timed out is an orphan: its late response is dropped, and no new request
  is issued until it arrives. A write word that completes meanwhile answers
  overrun. An unaccepted request is withdrawn at its timeout.

### Identify

The payload is `5 + 3 * WINDOW_COUNT` words:

| Word | Value |
| ---: | --- |
| 0 | `0x4d41324e` (`N2AM`) |
| 1 | `PROJECT_ID` |
| 2 | `MAX_LENGTH` in bits 31:16, window count in bits 15:8, `hold_o` in bit 1, `hold_ack_i` in bit 0 |
| 3 | `ENTRY_ADDR` |
| 4 | `ENTRY_ANY` in bit 16, `LIVE_GAP_CYCLES` in bits 15:0 |
| 5.. | Base, size and attributes of each window, in order |

The endpoint version is response byte 1.

## UART sharing

- **Receive.** While idle, each byte passes to `down_rx_*` unchanged, with
  framing errors. A `0xa8` starts an endpoint frame only when `down_idle_i`
  is high: the project's parser is between frames and owes no response.
  Otherwise it is project data. From the claim until the response's last byte
  leaves (`owner_o`), no byte or error reaches the project.
- **Transmit.** The project's bytes pass through at every byte boundary,
  except during an endpoint response. A response is contiguous on the wire,
  and project bytes wait (`down_tx_ready_o` low).
- **Host.** Before a response's `0x8a`, the host may receive project bytes,
  such as program prints. It separates them from the response by the SOF and
  the response CRC.

## Arbitration

The endpoint issues at most one bus request at a time, and keeps at most two
read words buffered while it transmits. Pacing is decided by `hold_ack_i`
when a request is issued:

- **Held.** Requests are unpaced.
- **Running.** Successive accepted requests are at least `LIVE_GAP_CYCLES`
  clocks apart.

The project states how many CPU stall cycles one endpoint access costs. The
CPU stall bound is that cost per `LIVE_GAP_CYCLES` window. VGA scanout is a
separate port and is never stalled. At 3 Mbaud a word takes 333 clocks on
the wire, so the UART, not the gap, sets the rate.

## Assertions

- No request is presented while another is outstanding.
- No response arrives without an outstanding request.
- No write request is presented while `hold_ack_i` is low.
- No live request is accepted inside the pacing gap.

## Files

| Path | Role |
| --- | --- |
| `src/common/rtl/n2a_uart_mem_pkg.sv` | Wire constants, CRC steps, state record |
| `src/common/rtl/n2a_uart_mem.sv` | Endpoint |
| `src/common/dv/uart_mem/` | Fixture and tests ([DV](DV.md)) |
