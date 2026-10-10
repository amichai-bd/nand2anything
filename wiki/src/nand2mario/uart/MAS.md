# nand2mario UART loader microarchitecture

## Blocks

- [`n2m_loader_pkg`](../../../../src/nand2mario/rtl/uart/n2m_loader_pkg.sv):
  the sync byte, command and status encodings, the address-field layout,
  the payload bound, the sequencer state enum `loader_state_t` and the
  pure helpers `crc16_byte` (one byte through
  CRC-16/CCITT-FALSE), `is_known_command`, `has_payload`, `needs_address`,
  `needs_hold` (WRITE or READ), `reads_payload` (READ or SNAP_READ) and
  `address_valid` (reserved bits clear and `offset + length` inside the
  selected store). No logic.
  The snapshot record facts, the snapshot port types and
  `snapshot_range_valid` (`address + length` within the record) are the
  [snapshot package's](../display/MAS.md#decomposition), which the loader
  target compiles without the display package.
- [`n2m_uart_loader`](../../../../src/nand2mario/rtl/uart/n2m_uart_loader.sv):
  the frame parser, the executor and the response sequencer around one
  `n2a_uart_rx`, one `n2a_uart_tx` and a 256-byte `n2m_dual_port_ram`
  payload buffer.

## State machine

One `state_q` register of the package's `loader_state_t` and one
`always_comb` next-state block:

| State | Role |
| --- | --- |
| `IDLE` | Wait for `$A5`; every other byte is ignored. Entering `CMD` seeds the request CRC. |
| `CMD`, `ADDR0`-`ADDR2`, `LEN` | One header byte each into `cmd_q`, `addr_q[23:0]`, `len_q`, accumulating `crc_q`. After `LEN`: `PAYLOAD` if `has_payload(cmd_q)`, else `CRC_LO`. |
| `PAYLOAD` | `len_q + 1` bytes into the buffer (port A, address `index_q`), accumulating the CRC. |
| `CRC_LO`, `CRC_HI` | The received CRC; `crc_match_q` records the comparison. |
| `DECIDE` | One clock: `status_code` from the CRC, command, arguments, hold, pin, address and frame checks in that order; HOLD/RELEASE take effect, and an accepted SNAP_PIN or SNAP_RELEASE raises `snapshot_pin_o` or `snapshot_release_o` for this clock (the display applies it at the same edge, from the same registered pin and display-valid levels the decision used); the status byte is latched with the current flags, which then clear; `COMMIT_READ` for an accepted WRITE, else `RESPOND_HEADER`. |
| `COMMIT_READ`, `COMMIT_REQUEST`, `COMMIT_WAIT` | Per byte: read the buffer (port B), present the load write with `addr_q[20:0] + index_q` until accepted, wait for the completion; after the last byte, `RESPOND_HEADER`. |
| `RESPOND_HEADER` | Seven bytes (`$A5`, status, command, address, length - 1) through the transmitter, accumulating the response CRC from the status on; then `RESPOND_READ_REQUEST` for an accepted READ or SNAP_READ, else `RESPOND_CRC_LO`. |
| `RESPOND_READ_REQUEST`, `RESPOND_READ_WAIT`, `RESPOND_READ_BYTE` | Per byte: a load read (READ) or a snapshot request at record offset `addr_q + index_q` (SNAP_READ), wait for the data, transmit it and fold it into the CRC. For SNAP_READ a low `snapshot_pinned_i` in the request or wait state takes `$00` as the byte instead (the display reset under the request and will not answer). |
| `RESPOND_CRC_LO`, `RESPOND_CRC_HI` | The response CRC, then `IDLE`. |

Receiving states are `CMD` through `CRC_HI`; the rest after `IDLE` are
executing states. A framing-error pulse or `timed_out` in a receiving state
overrides the transition to `IDLE`; `timeout_count_q` counts clocks without
a byte while receiving and compares with `RX_TIMEOUT_CLOCKS`
(`N2A_ASSERT_PARAM` requires at least ten bit periods). A byte pulse in an
executing state sets `overrun_q`; the framing pulse sets `framing_q` in any
state.

Registers (all `N2A_DFF_RST`, system reset): the frame fields, `crc_q`,
`crc_lo_q`, `crc_match_q`, the 9-bit `index_q` (payload, commit and read
index), `resp_index_q`, `resp_crc_q`, `status_q`, `read_byte_q`, `hold_q`,
the three flags, `tx_pending_q`/`tx_byte_q` and the timeout counter.
Transmit handshake: the sequencer loads `tx_byte_q` and raises
`tx_pending_q` only while it is low; the PHY accepts on `byte_ready_o` and
the pending flag clears. `load_request_o` is combinational from the state:
valid in `COMMIT_REQUEST` (write, data from the buffer's port-B register)
and `RESPOND_READ_REQUEST` of a READ, `ram` the address field's bit 21.
`snapshot_request_o` is valid in `RESPOND_READ_REQUEST` of a SNAP_READ while
pinned; `load_busy_o` covers only load-port states.

Assertions (simulation only, fatal): a load response arrives only in the two
waiting states; a snapshot response arrives only while a SNAP_READ waits;
the buffer word is valid when a commit request starts; the load response,
the load ready, the snapshot ready and response and the receive line are
known.

## Sizing

The payload buffer is a 256 x 8 inferred RAM; everything else is flops
(about 130 bits of frame and status state). The snapshot commands add a
13-bit offset adder, the request and escape decode and no register. The loader adds no latency to
the console: it only drives the core reset level and the backing's load
port.

## Provenance boundary

The reference UART stack (`n2m_uart*`, license code `N`) evidences that a
host loads images and holds the core over a packetized UART; the frame
format, the commands, the status flags, the buffered commit and every line
rule here are this project's own design, and the byte PHY is the common
rewrite. The reference snapshot exchange is behavior evidence only: the
three snapshot commands, their status codes and the record format are this
project's own. No reference code or constant is copied.

## Source ownership

- [Package](../../../../src/nand2mario/rtl/uart/n2m_loader_pkg.sv) and
  [loader](../../../../src/nand2mario/rtl/uart/n2m_uart_loader.sv)
- [Protocol model](../../../../src/nand2mario/dv/uart/loader_model.py),
  [fixture](../../../../src/nand2mario/dv/uart/n2m_uart_loader_fixture.sv)
  and [test](../../../../src/nand2mario/dv/uart/test_uart_loader.py)
- [Host tool](../../../../src/nand2mario/tools/cart_loader.py) and its
  [unit test](../../../../src/nand2mario/tools/tests/test_cart_loader.py)
- [Project target registry](../../../../src/nand2mario/cfg/targets.json)
