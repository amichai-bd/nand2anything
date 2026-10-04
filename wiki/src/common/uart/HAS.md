# Common UART byte-PHY architecture

## Purpose and ownership

The common UART byte PHY provides reusable 8-N-1 serialization and reception
without packet, FIFO, register-file, address-map, console, loader, or debug
policy. This page owns observable behavior and interfaces. The [MAS](MAS.md)
owns implementation timing and the [DV plan](DV.md) owns verification.

The initial consumers are the nand2mario debug/loader, nand2doom debug, and
nand2linux console paths. Each project owns its protocol and buffering above
this byte boundary. The RTL is an independent implementation of this contract;
reference UARTs provide behavior evidence only and are not copied.

## Common configuration

Both modules use one functional clock and active-high reset. The repository
default is 25 MHz. The serial bit period is `CLKS_PER_BIT + FRAC_NUM / FRAC_DEN`
clock cycles. `CLKS_PER_BIT` defaults to 217 for approximately 115200 baud at
25 MHz and must be at least two. The optional fraction defaults to zero
(`FRAC_NUM=0`, `FRAC_DEN=1`), which is the plain integer divisor;
`FRAC_NUM < FRAC_DEN` is required. A nonzero fraction gives an exact average
rate whose individual bits are `CLKS_PER_BIT` or `CLKS_PER_BIT + 1` clocks, for
example 3 Mbaud from 25 MHz as `CLKS_PER_BIT=8`, `FRAC_NUM=1_000_000`,
`FRAC_DEN=3_000_000`. A consumer may pass the clock remainder and baud
directly. TX and RX instances communicating on one link use the same
configured values.

Frames contain one low start bit, eight data bits least-significant bit first,
no parity, and one high stop bit. The serial line is high while idle.

## Transmitter interface

[`n2a_uart_tx`](../../../../src/common/rtl/n2a_uart_tx.sv) accepts a byte when
`byte_valid_i && byte_ready_o` is true at a rising edge.

| Port | Direction | Width | Contract |
| --- | --- | ---: | --- |
| `clk_i` | input | 1 | Functional clock. |
| `reset_i` | input | 1 | Asynchronous active-high state reset; deassertion is synchronous to `clk_i`. |
| `byte_valid_i` | input | 1 | Request to send `byte_i`. |
| `byte_ready_o` | output | 1 | High only when a byte can be accepted. |
| `byte_i` | input | 8 | Byte captured on an accepted request. |
| `busy_o` | output | 1 | High throughout start, data, and stop bits. |
| `tx_o` | output | 1 | 8-N-1 serial output, high while idle/reset. |

After acceptance, input changes do not affect the active frame. The
transmitter does not accept another byte until the complete stop bit has
finished and `byte_ready_o` returns high. `busy_o` is the complement of
`byte_ready_o`.

## Receiver interface

[`n2a_uart_rx`](../../../../src/common/rtl/n2a_uart_rx.sv) synchronizes `rx_i`
into `clk_i`, validates the start level near its center, and samples each data
and stop bit near its center.

| Port | Direction | Width | Contract |
| --- | --- | ---: | --- |
| `clk_i` | input | 1 | Functional clock. |
| `reset_i` | input | 1 | Asynchronous active-high state reset; deassertion is synchronous to `clk_i`; initializes the input synchronizer to idle high. |
| `rx_i` | input | 1 | Asynchronous 8-N-1 serial input. |
| `byte_o` | output | 8 | Most recently completed valid byte. |
| `byte_valid_o` | output | 1 | One-clock pulse when a frame ends with a high stop bit. |
| `busy_o` | output | 1 | High while validating or receiving a frame. |
| `framing_error_o` | output | 1 | One-clock pulse instead of valid when the sampled stop bit is low. |

A low pulse that is high again at the start-center check is rejected without a
byte or error pulse. Reset clears receiver state, output data, and pulses.
`byte_valid_o` and `framing_error_o` are mutually exclusive.

## Exclusions and compatibility

This contract has no flow control, oversampling vote, autobaud, runtime rate
selection, parity,
multiple stop bits, FIFO, packet, interrupt, register bus, DMA, or host command
behavior. Project wrappers may add those policies without changing the byte
PHY. Any change to frame format, handshake, pulse timing, or error treatment
requires all affected consumer specifications and regressions to change.
