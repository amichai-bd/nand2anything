# nand2playground

This area holds isolated hardware experiments. It is not a sixth product destination or a board-ready image.

The first experiment is a [CPU-free UART-to-SDRAM DMA](../../wiki/src/nand2playground/dma/HAS.md) with a 16-byte line interface and a pin-level SDRAM model. Its [issue (#223)](https://gitlab-master.nvidia.com/ncd/ncd-agentic/sara/sara_sv/nand2anything/nand2anything/-/issues/223) records the scope and simulation evidence. The simulation accepts two credited 256-byte write frames, reads stored bytes back exactly, and checks a stored-SDRAM CRC128. The 2.08 Mbaud profile is experimental; no board result exists.

```sh
python3 tools/build/build.py test n2p_dma_500k --verilator /path/to/verilator
python3 tools/build/build.py test n2p_dma_961k --verilator /path/to/verilator
python3 tools/build/build.py test n2p_dma_2083k --verilator /path/to/verilator
```
