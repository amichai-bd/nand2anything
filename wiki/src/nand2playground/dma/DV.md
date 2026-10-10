# DMA playground verification

The focused Verilator test drives 8N1 pin traffic through the real UART PHY and a CPU-free DMA top, then checks the pin-level SDRAM model. A deterministic host scoreboard sends eight 256-byte frames in four back-to-back pairs under the initial two credits, requires distinct completion/credit replies, and reads all ranges from SDRAM. It checks every returned byte and CRC independently of the RTL CRC implementation.

Run at bit periods 25, 13, and 6 with a two-million-cycle watchdog. Negative cases send a corrupted payload CRC and out-of-range or misaligned requests; none may issue an SDRAM write for the rejected frame. A skipped write sequence must latch protocol fault. Count observed UART framing errors and SDRAM line operations. The fixture connects every UART PHY port and asserts that the PHY transmit FIFO never refuses a DMA byte (`a_phy_tx_overflow`), because `n2p_dma` relies on one-byte-per-character pacing instead of backpressure. A passing simulation proves only the modeled controller/PHY composition. The real host adapter, pins, fit timing, and board image are separate future gates.

The divisor-6 (about 2.08 Mbaud) profile repeats the same transfer, then checks a 2 KiB stored-memory CRC128 against an independent Python bitwise calculation. It overwrites one committed 256-byte frame, requires the earlier verified flag to clear, requires the old digest to fail against the new SDRAM bytes, and requires the new digest to pass. The host checks response CRC32 and epoch. This does not exercise the physical UART adapter or establish a full multi-segment boot gate.

```sh
python3 tools/build/build.py test n2p_dma_500k --verilator /path/to/verilator
python3 tools/build/build.py test n2p_dma_961k --verilator /path/to/verilator
python3 tools/build/build.py test n2p_dma_2083k --verilator /path/to/verilator
python3 tools/build/build.py test n2p_dma_board_phase --verilator /path/to/verilator
python3 tools/build/build.py test n2p_dma_bandwidth --verilator /path/to/verilator
python3 tools/build/build.py test n2p_sdram_board_capture --verilator /path/to/verilator
python3 src/nand2playground/tools/dma_poc.py --port TEST-ONLY
python3 -m unittest src.nand2playground.tools.test_dma_poc
python3 src/nand2playground/tools/stage_quartus.py --output workdir/quartus/n2p_dma_2083k_reviewed
# From the printed staged fpga directory, with Quartus Prime Lite 25.1:
quartus_sh --flow compile n2p_dma_de10_lite
```

The board-phase DMA test repeats the divisor-6 write, digest, mutation, and exact-readout flow with the fitted top's read capture 1 and matching SDRAM model phase. The independent board-capture test uses a Python SDRAM device oracle to check the copied controller's pin timing and confirms that capture 2 gives wrong read data under that phase. Neither is a board measurement.

The bandwidth test announces 32 credits, sends 260 distinct frames in bounded bursts across the 8-bit sequence wrap, checks both full stored-SDRAM digest outcomes, reads the data in one 65,520-byte response and one short response, and rejects a bad-CRC frame without mutating SDRAM. Board performance is measured separately using `dma_bandwidth.py` with `--execute` only in an exclusive slot.
