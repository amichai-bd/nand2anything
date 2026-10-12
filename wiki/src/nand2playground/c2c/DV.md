# c2c bridge verification

## Strategy

Compositions join instances through `n2p_c2c_wires`, a jumper model that
crosses each output to the peer's matching input, delays data 15 ns behind
the request wire, and can make one side absent (pins at pull-up level). Sides
run on independent clocks; random streams and reset points use the recorded
`DV_SEED`. These prove modeled RTL composition; Quartus proves fit and the
stated internal timing; neither proves electrical behavior, jumpers, LEDs or
real recovery ([acceptance amendment](https://github.com/amichai-bd/nand2anything/issues/134#issuecomment-6100758804)).

## Test map

| Target | Checks |
| --- | --- |
| `n2p_c2c_link` | Per clock plan (B equal with phase offset, 3% slower, 4% faster, about 10 MHz vs A 25 MHz): 600 random bytes each way with random gaps and back-pressure, exact; reset B then recovery; B absent keeps the link down; resets of A or B mid-stream or under back-pressure each drop and recover exactly. 130 ns skew makes it fail, proving margin violations are visible. |
| `n2p_c2c_pair` | A (ID 1, host UART 16 clocks/bit, 25 MHz) and B (ID 2, about 24.2 MHz) with pin-level host and memory model: local and hop-1 CR peeks and pokes (only B's LED changes), a 9-word CR burst; 256-word bursts at both memory ends, one-word, local and 12 random bursts; RANGE, BAD_CMD and hops-2 NO_ROUTE each followed by a good request; partial-frame timeout; NO_ROUTE while B is absent, then recovery with B's CRs reset and memory kept; A reset after a hop-1 read whose data mimics a CR write of A's `LED`: `LED` stays zero 40,000 cycles after recovery. |
| `n2p_c2c_board` | Both board tops (217-cycle UART, 2^20 timeout, portable RAM) on 50 and about 48.39 MHz references: remote ID `0xc2c00002`, local ID, LED CR and LED pins including link-up, three 256-word write/readbacks at 0, 768, 0 with 3072 bytes counted each way; disconnect gives NO_ROUTE while local access continues and reconnect keeps memory; remote reset drops the link, clears LEDs, recovers with RAM kept. |
| `test_c2c_frames`, `test_c2c_host` | Fragmented reads, every and unknown status, partial-response timeout, short writes, no retry, explicit recovery (including a 10 ms timeout during an 89 ms response and a transport that never drains), word-by-word verify, file/frame bounds; dry-run opens no port and writes no file. |
| `test_c2c_board` | All pins, direction-dependent pull-ups and current strength, families, sources, exact staging (including the DMA project), clean Verilator lint of both QSF closures with portable RAM. |

```sh
python3 tools/build/build.py test <target>   # n2p_c2c_link, n2p_c2c_pair, n2p_c2c_board
python3 -m unittest src.nand2playground.tools.test_c2c_frames \
  src.nand2playground.tools.test_c2c_host src.nand2playground.tools.test_c2c_board
python3 src/nand2playground/tools/stage_quartus.py --project n2p_c2c_de2_115 \
  --output workdir/quartus/c2c_de2
python3 src/nand2playground/tools/stage_quartus.py --project n2p_c2c_de10_lite \
  --output workdir/quartus/c2c_de10
# In each printed staged fpga directory:
quartus_sh --flow compile n2p_c2c_de2_115
quartus_sh --flow compile n2p_c2c_de10_lite
```

## Quartus acceptance

Each project passes fit and all-corner setup/hold at 25 MHz with no
unconstrained endpoints, verified fitted pins and global-clock routing, M9K
use, and an explicit warning inventory per the
[disposition](HAS.md#native-tool-diagnostic-disposition), recorded with
sources and source SHA. The sole Verilator composition waiver matches the
board reset synchronizer output, whose asynchronous assertion and synchronous
release serve the synchronous node and the asynchronous common UART/CDC.
