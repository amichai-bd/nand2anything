# UART–SDRAM DMA playground

This is an experimental, CPU-free throughput testbed. The first baseline reuses the nand2linux UART PHY and adapts a copy of its SDRAM command engine at 12.5 MHz so its 16-byte line behavior can be compared with Linux. No nand2linux source or live UART profile changes. Divergent controllers may be evaluated later against the same line contract. The baseline source and MIT provenance are recorded in [MAS](MAS.md).

## Memory boundary

One request transfers one 16-byte line: valid/ready, read or write, 26-bit SDRAM byte offset aligned to 16, 128-bit data and 16-bit byte-write mask. A read returns valid plus 128-bit data. The baseline controller converts a line into an eight-beat 16-bit SDRAM burst and retains its initialization and refresh rules. The first protocol accepts only whole lines and a bounded 64 MiB device offset.

## UART protocol, version 1

UART is 8N1. The 12.5 MHz simulation profiles use fixed bit-clock divisors 25 (500000 baud), 13 (about 961538 baud), and 6 (about 2083333 baud), selected at elaboration, not negotiated on the wire. Divisor 6 is the new experiment target, not a qualified board rate. All multibyte fields are little-endian.

- After SDRAM initialization the device sends `C count:u8`, granting one credit per 256-byte receive slot. The compatibility fixture has two slots and sends `C 02`; the bandwidth board has 32 slots and sends `C 20`. Credits are returned only after the reserved frame has committed or been rejected and its reply has been transmitted. The host may send up to the announced count without waiting for replies.
- `W seq:u8 offset:u32 data[256] crc32:u32` writes one 256-byte, 16-line frame. The CRC covers `seq || offset || data`. Offset must be 256-byte aligned and inside 64 MiB. Each credit reserves one full receive buffer until verification and SDRAM commit. The host may send up to the announced credit count without awaiting replies. Sequence values must increase modulo 256; duplicates or gaps are errors.
- Once every line reaches the SDRAM command engine and the engine returns idle, the device sends `A seq 01`, returning one credit. A bad CRC or address sends `N seq 01` and returns the credit without committing that frame. The host must stop on `N`; there is no automatic retry or rollback of earlier frames.
- `R seq:u8 offset:u32 count:u16 crc32:u32` requests a previously written, 16-byte-aligned range of 16..65520 bytes, a multiple of 16. Request CRC covers `seq || offset || count`. Reads are admitted only after outstanding write frames commit. Response is `D seq count:u16 data[count] crc32:u32`; CRC covers `seq || count || data`. A long response streams continuously; the host must bound its receive time and check every byte and the terminal CRC32.
- `V seq:u8 offset:u32 count:u32 expected_crc128[16] crc32:u32` starts a stored-SDRAM scan after outstanding writes and replies drain. Its CRC32 covers every request byte after the opcode. Offset and count are 16-byte aligned, count is at least 16, and the range must remain inside 64 MiB. The engine reads every 16-byte line from SDRAM and computes CRC128-N2P in increasing byte-address order. Response is `v seq status:u8 epoch:u32 actual_crc128[16] crc32:u32`, with response CRC32 over bytes after the opcode. Status 1 means actual equals expected, 0 means mismatch. The epoch is the count of completed 256-byte write frames since reset; the host must reject an earlier result after any later write or reset. The `verified` output represents only the most recent checked range, not an entire multi-segment image manifest. A write, new `V`, fault, or reset clears it. No boot release is implemented.
- The host never sends a write frame without credit. A UART framing error, frame sent without credit, invalid command or sequence, or unserviceable read request raises a sticky protocol fault and stops accepting new frames until reset. Previously accepted frames may finish committing. All commands have bounded lengths; no CPU boot or `G` command exists.

The RX frame buffers are independent of the SDRAM engine. The host may fill later slots while earlier slots commit. Frame allocation, commit, and acknowledgment proceed in sequence order modulo 256. A frame is committed only after its CRC passes, so a failed frame cannot partially mutate SDRAM. Output is paced by the UART character time; a transmit FIFO cannot silently drop a reply. `V` is exclusive with writes and byte readout; its SDRAM reads therefore add post-load latency without slowing the normal upload.

## Measurement and limits

Expose committed frame counts, line-write/read counts, UART framing errors, protocol fault, and SDRAM wait cycles in the simulation fixture. The host records payload and wire bytes, elapsed simulated cycles, and exact byte comparisons. At 8N1 the UART raw-payload ceiling is baud/10; packet overhead lowers useful payload rate. Simulation results do not assert Quartus fit or board behavior.

## Stored-image verification and recovery policy

CRC128-N2P uses polynomial `x^128+x^7+x^2+x+1`, initial value zero, non-reflected input/output, and no final xor. Bytes of the 128-bit result travel least significant byte first. It is an accidental-error detector with collision risk, not authentication or exact byte equality. It reads **stored SDRAM**, never only incoming UART data. Exact SDRAM readout remains the diagnostic reference.

For a full image, the host would write every declared segment (including zero fill), then request a final `V` for each segment. Results must share one unchanged epoch. On mismatch, the host can request 4 KiB `V` ranges, rewrite failed ranges, and repeat the final segment scans. The host must query status after an uncertain reply, rather than blindly replaying a write. The present prototype has neither a hardware manifest register nor a boot gate; multi-segment verified state and CPU-cache ownership are separate integration work.
