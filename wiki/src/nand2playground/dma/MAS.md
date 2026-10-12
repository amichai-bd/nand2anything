# DMA playground microarchitecture

## Baseline composition

The first simulation composes [n2p_dma](../../../../src/nand2playground/rtl/dma/n2p_dma.sv), the existing nand2linux [UART PHY](../../../../src/nand2linux/rtl/other/n2l_uart_phy.sv), an adapted [SDRAM controller](../../../../src/nand2playground/rtl/sdram/n2p_sdram_ctrl.sv), and a pin-level [SDRAM model](../../../../src/nand2playground/dv/dma/n2p_sdram_model.sv). The DMA has no CPU, cache, TLB, or operating system. The controller and model are owner-authored local adaptations of the same-revision nand2linux files, retaining the 16-byte, eight-beat command contract; no external copy-license notice is retained. The UART PHY remains shared as an existing real consumer; its source is unchanged.

The **12.5 MHz** clock is an explicit comparison profile matching the nand2linux CPU/SDRAM domain, rather than a repository default. The copied controller keeps conservative 5,000-cycle initialization. The baseline simulation uses read capture 2 with its matching memory-model delay; the fitted board top uses read capture 1. A separate end-to-end simulation uses capture 1 and the board read phase, and an independent board-pin SDRAM device test distinguishes capture 1 from incorrect capture 2. The fixture requests refresh every 62 clocks with a 97-clock deadline, retaining the Linux board profile's 35-clock margin. These model checks do not establish physical SDRAM timing.

## Receive and commit

The slot count is a power-of-two design parameter: two 256-byte slots in the compatibility fixture, 32 slots (8 KiB total) in the bandwidth board. One simple dual-port RAM supports simultaneous receive-byte write and commit-byte read. A credit reserves one slot before the `W` header is accepted. Allocation, SDRAM commit, and replies advance through independent ring pointers in arrival order. The receive parser checks sequential `seq` values and CRC32 over header fields and data. Only a complete valid frame becomes pending for commit. A bad CRC or invalid address returns `N` and one credit without a memory request; skipped sequence or unauthorized traffic sets a sticky fault.

The receive, commit and transmit phases and the slot-independent state are one packed register of type `n2p_dma_pkg::dma_state_t`. The per-slot fields (slot index pointers and the free, pending, reply, sequence and address vectors) are separate registers in `n2p_dma`, because their widths follow `SLOT_COUNT`; only the free vector resets to all ones.

The commit engine reads one byte per two clocks from the synchronous RAM, assembles 16 bytes into a 128-bit line, offers it through valid/ready, and waits for the SDRAM command engine to return idle before the next line. Completion after all sixteen lines raises `A seq 01` and releases the slot. The UART output engine paces response bytes one character apart. The host may keep later slots filling during commit.

## Readout and counters

One `R` may be active after all write slots are free and replies are drained. It fetches each 16-byte line from the SDRAM controller response, streams up to 65,520 bytes over UART without another host request, and computes the response CRC from those returned bytes. In this cache-free playground, the pin-level model supplies backing-SDRAM bytes. This is distinct from nand2linux's current CPU/cache-visible `R` behavior; the current [image-verification discussion](../../nand2linux/perf/decisions.md#directions) cannot treat the two as equivalent without an ownership/coherence design.

The fixture exposes committed frames, line writes, line reads, SDRAM wait cycles, UART framing errors, and the sticky protocol fault. Benchmarks report 12.5 MHz cycles for 2,048 payload bytes in each direction. These counters separate UART time from SDRAM waiting; they do not assert actual board throughput.

The first verification milestone deliberately returns every byte from backing SDRAM. `V` reuses the same controller read side after all writes complete. It consumes each 16-byte returned line at one byte per clock into a 128-bit CRC accumulator and compares the final digest in hardware. The expected digest arrives in a CRC32-protected request; a short result returns the observed digest, pass/fail, and the completed-frame epoch. It does not store an entire image manifest or gate a CPU. Its latency and collision properties are measured separately from exact readout.

The DE10-Lite fit wrapper adapts the reviewed nand2linux PLL into a two-output 12.5 MHz logic/180-degree SDRAM clock source, and reuses the board reset synchronizer, UART PHY, and SDRAM pin profile. It contains no CPU, ROM, or Linux software. `READ_CAPTURE=1` follows the board SDRAM device timing and has a matching board-phase pin-level simulation model; the legacy compatibility fixture retains capture 2 with its corresponding model phase. Fitting cannot prove adapter or SDRAM data behavior on the board.

The SDRAM clock reaches its board pin through non-dedicated routing, as in the Linux board path; Quartus flags its jitter dependence. A physical qualification must verify the actual adapter's generated baud, 3.3 V wiring, repeated write/digest/read cycles, and reset recovery. The standalone wrapper never programs the board or changes the live Linux profile.
