# Common UART byte-PHY verification

## Strategy

Loopback fixtures connect TX to the synchronized RX and drive only public
ports at 25 MHz. Verilator warnings are failures; output stays under
`workdir/cocotb/<target>/`.

## Test map

| Target | Configuration | Checks |
| --- | --- | --- |
| `common_uart_byte_phy` | `CLKS_PER_BIT=217`; seed 8; 2,304 edges; 150 us cocotb, 30 s builder | Reset gives idle-high serial, ready TX, idle RX, no pulse; one ready/valid edge accepts one byte and raises busy; byte `0xA6`: every start clock low, eight 217-clock data bits LSB first, every stop clock high; one RX valid with `0xA6`, no framing error; TX busy through stop, then ready and idle high |
| `common_uart_fractional` | `n2a_uart_loopback_frac_fixture`, `CLKS_PER_BIT=8`, `FRAC_NUM=1_000_000`, `FRAC_DEN=3_000_000` (3 Mbaud); seed 9; 1,000 clocks | Five back-to-back bytes, mixed and constant patterns: every clock matches bit `k` on `[floor(25k/3), floor(25(k+1)/3))`, each frame ends after exactly 83 clocks with TX ready, RX returns all five in order without framing error |

The nand2doom streaming target separately checks the PHY against an
exact-3 Mbaud host on absolute time.

```text
python3 tools/build/build.py plan common_uart_byte_phy --action test
python3 tools/build/build.py test common_uart_byte_phy --verilator /path/to/verilator
python3 tools/build/build.py test common_uart_fractional --verilator /path/to/verilator
```

## Gaps

False starts, malformed stops, baud mismatch, randomized streams and long-run
integration are not covered.
