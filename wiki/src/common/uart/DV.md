# Common UART byte-PHY design-verification plan

## Focused loopback smoke

The `common_uart_byte_phy` target instantiates the TX and synchronized RX at
the default `CLKS_PER_BIT=217`, connects the serial output to the serial input,
and drives only public fixture ports. The deterministic cocotb test uses the
repository 25 MHz clock and transmits byte `0xA6`, whose mixed bits make a
reversed ordering visible.

The test proves:

1. reset produces idle-high serial, ready TX, idle RX, and no completion pulse;
2. a ready/valid edge accepts exactly one byte and asserts TX busy;
3. every clock of the start bit is low, all eight data bits last exactly 217
   clocks and match `0xA6` least-significant bit first, and every clock of the
   217-clock stop bit is high;
4. RX emits one valid completion with byte `0xA6` and no framing error; and
5. TX remains busy through the stop bit, then returns to ready and idle high.

The target uses seed `8`, a 2,304-edge logical bound, a 150-microsecond cocotb
timeout, and a 30-second builder timeout. Verilator warnings are failures.
Generated results and logs remain under `workdir/cocotb/common_uart_byte_phy/`.

```text
python3 tools/build/build.py plan common_uart_byte_phy --action test
python3 tools/build/build.py test common_uart_byte_phy --verilator /path/to/verilator
```

## Fractional period

The `common_uart_fractional` target instantiates the same loopback through
`n2a_uart_loopback_frac_fixture` at `CLKS_PER_BIT=8`, `FRAC_NUM=1_000_000`,
`FRAC_DEN=3_000_000`: 3 Mbaud from 25 MHz. Seed `9` sends five back-to-back
bytes with mixed and constant bit patterns. Every clock of every frame must
match bit `k` on `[floor(25k/3), floor(25(k+1)/3))`, each frame must end after
exactly 83 clocks with TX ready, and the receiver must return all five bytes in
order without a framing error. The bound is 1,000 clocks. The nand2doom
streaming target separately drives and samples the same PHY against an
exact-3 Mbaud host on absolute time.

```text
python3 tools/build/build.py test common_uart_fractional --verilator /path/to/verilator
```

False starts, malformed stops, baud mismatch, randomized
streams, and long-run project integration are follow-up coverage rather than
claims of this minimal smoke.
