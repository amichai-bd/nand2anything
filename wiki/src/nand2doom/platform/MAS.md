# nand2doom integrated platform microarchitecture

## Composition and decode

`n2d_system` is a single-clock 25 MHz composition. Instruction
traffic always enters the I-cache. Data addresses select exactly one of SDRAM
through the D-cache, framebuffer, palette, system/video control, or PS/2.
One registered owner routes the single outstanding data response back to the
core; a request accepted on the edge that samples the current response takes
ownership on that edge, so the pipelined core can issue back-to-back data
accesses across devices. Unmapped requests return an access error without a
side effect. The core's instruction and data transactions may be outstanding
together; the line arbiter serializes their misses.

The I-cache, D-cache, and halted UART SDRAM adapter leave the product top on a
three-master line boundary. Framebuffer and palette debug transactions pass
through a second proven atomic staging adapter and a line-to-word bridge into
their published uncached ports. Thus an aborted multiword device command has
no side effect, while commit snapshots original lines before publication and
retains rollback behavior. VGA scanout uses the framebuffer's independent read
port, and the unified Set-2 FIFO connects through its public MMIO channel. The
physical PS/2 receiver, UART `CMD_INPUT` ready/valid path and JTAG keyboard
byte stream meet only at that FIFO; input injection never enters either debug-memory adapter or cache-
maintenance control.

## Debug and boot

Reset holds the core halted. UART Reset-PC and Resume retain the specified boot
flow. A Halt first reaches the core's precise boundary, then invalidates the
I-cache and writes back/invalidates the D-cache. Debug memory opens only after
both complete without error. Failed D-cache maintenance is retried and cannot
expose incoherent memory.

`n2d_c_runtime_system` connects the product memory boundary to the ordinary
fast model for serial loading. The simulation-only `n2d_integrated_system`
wrapper adds a 256-byte burst preload path to that model. It is wholly excluded
under `SYNTHESIS`, accepts preload requests only with product reset asserted,
and writes the same modeled storage addressed by ordinary line traffic.
Both wrappers execute the same generated RV32IM/ILP32 image after reset.

## Uncached registers

System offsets are identity `0x000`, completion `0x004`, tick `0x008`, and
halt/maintenance status `0x00c`. Completion supports byte strobes; the other
system words are read-only. Video-control offset `0x000` accepts a lane-zero
commit bit and offset `0x004` reports active palette bank, pending commit, and
frame sequence. Palette entries remain in their dedicated aperture.

Local assertions enforce one-hot decode, framebuffer bounds, debug exclusion
after maintenance failure, and reset-only use in the simulation wrapper.
