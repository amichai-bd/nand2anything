# DMA playground verification

## Strategy

8N1 pin traffic drives the real UART PHY and DMA top against the pin-level
SDRAM model; a deterministic host scoreboard checks bytes, CRC32 and CRC128
independently of the RTL. The fixture asserts the PHY transmit FIFO never
refuses a byte (`a_phy_tx_overflow`), since `n2p_dma` relies on character
pacing. Two-million-cycle watchdog. This proves only the modeled composition.

## Test map

| Target | Checks |
| --- | --- |
| `n2p_dma_500k`, `n2p_dma_961k`, `n2p_dma_2083k` (divisors 25, 13, 6) | Eight 256-byte frames in four back-to-back pairs under two credits, distinct completion/credit replies, all ranges read back; corrupted payload CRC and out-of-range or misaligned requests issue no SDRAM write; a skipped sequence latches the fault; framing errors and line operations counted |
| `n2p_dma_2083k` (also) | 2 KiB stored CRC128 against a Python bitwise model; overwriting one frame clears `verified`, the old digest fails and the new passes; response CRC32 and epoch checked |
| `n2p_dma_board_phase` | The divisor-6 write, digest, mutation and exact readout with read capture 1 and the board model phase |
| `n2p_sdram_board_capture` | Python SDRAM device oracle checks controller pin timing; capture 2 returns wrong data under that phase |
| `n2p_dma_bandwidth` | 32 credits; 260 distinct frames in bounded bursts across the sequence wrap; both stored-digest outcomes; one 65,520-byte and one short read; a bad-CRC frame leaves SDRAM unchanged |
| `test_dma_poc` | Host tool unit tests |

```sh
python3 tools/build/build.py test <target> --verilator /path/to/verilator   # each target above
python3 src/nand2playground/tools/dma_poc.py --port TEST-ONLY
python3 -m unittest src.nand2playground.tools.test_dma_poc
python3 src/nand2playground/tools/stage_quartus.py --output workdir/quartus/n2p_dma_2083k_reviewed
# From the printed staged fpga directory, with Quartus Prime Lite 25.1:
quartus_sh --flow compile n2p_dma_de10_lite
```

## Gaps

No test exercises the physical UART adapter or a multi-segment boot gate.
Board throughput is measured separately with `dma_bandwidth.py --execute` only
in an exclusive slot.
