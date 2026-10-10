# nand2playground

This area holds isolated hardware experiments. It is not a sixth product destination or a board-ready image.

The first experiment is a [CPU-free UART-to-SDRAM DMA](../../wiki/src/nand2playground/dma/HAS.md) with a 16-byte line interface and a pin-level SDRAM model. The simulation accepts two credited 256-byte write frames, reads stored bytes back exactly, and checks a stored-SDRAM CRC128. The 2.08 Mbaud profile is experimental; no board result exists.

The second experiment is a [chip-to-chip GPIO bridge](../../wiki/src/nand2playground/c2c/HAS.md) between a DE2-115 and a DE10-Lite. The same node runs on both boards; a host on the UART peeks, pokes and bursts words in the local node or, one hop over the link, in the far node. Its board wrappers and host tool are qualified by Verilator and Quartus; physical inter-board behavior remains unverified. See the c2c DV plan for the exact qualification commands.

```sh
python3 tools/build/build.py test n2p_c2c_link --verilator /path/to/verilator
python3 tools/build/build.py test n2p_c2c_pair --verilator /path/to/verilator
python3 tools/build/build.py test n2p_dma_500k --verilator /path/to/verilator
python3 tools/build/build.py test n2p_dma_961k --verilator /path/to/verilator
python3 tools/build/build.py test n2p_dma_2083k --verilator /path/to/verilator
```
