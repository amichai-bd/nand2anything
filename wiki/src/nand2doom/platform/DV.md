# nand2doom integrated platform verification plan

## Fast integrated target

Target `n2d_integrated_system`, seed 36, preloads only the exact generated
manifest bytes while reset is asserted. It then uses UART Reset-PC/Resume and
runs the owned C image through the real RV32IM core, caches, arbiter, fast
SDRAM, uncached device decoder, framebuffer, palette, VGA, and PS/2 receiver.
It serializes a real PS/2 Set-2 `0x1c` make/release pair and then sends the
identical pair through serial UART `CMD_INPUT` while the CPU runs. Software
consumes all four DATA entries through one translator, records their
deterministic digest in SDRAM, and retains the original first-make framebuffer
effect at pixel zero. The test requires four FIFO pops in exact order and no
debug-memory request from either UART injection.

The test checks the ten-word durable signature using bounded UART Peek,
including system identity and advancing-tick evidence. It modifies the input
word using UART Poke and verifies readback. Real serialized UART commands also
Peek and byte-enable Poke two framebuffer words and one inactive palette entry
through their public ports. The framebuffer update is checked in the displayed
frame. The target requires I/D
cache hits and misses, checks all 64,000 framebuffer bytes, and computes CRC-32
over one actual 800x525 RGB444 frame. After the authorized UART framebuffer
Poke, seed 36 expects framebuffer CRC `0x8f603e6e` and displayed-frame CRC
`0x6f8b57c5`.

## Serial-load target

Target `n2d_c_runtime_system`, seed 35, disables preload and sends the same
manifest in real UART Load packets. It retains maintenance-error timeout,
debug exclusion, automatic retry, coherent signature Peek, and Poke/readback.
It also injects and checks the same physical/UART event sequence and
framebuffer result. Actual
frame geometry remains in the fast target so serial transport cost is not
multiplied by another complete raster.

Both targets use Verilator 5.052, are warning-fatal and bounded to 1,600,000
execution clocks with a 240-second wall timeout. Generated images and logs stay
below `workdir/`. Focused core, cache, memory, UART, PS/2, and video targets
remain independently runnable for failure localization.
Native target `n2d_system_product` warning-clean compiles the synthesizable
top and its source registry is unit-checked to contain neither fast-memory nor
preload sources; `n2d_system.sv` itself contains no `preload` interface.
`n2d_system_product_synthesis` warning-clean compiles that identical complete
closure with `SYNTHESIS` defined, permanently exercising assertion-excluded
elaboration as used by downstream FPGA builds.

## Structure and macro compatibility checks

For a source-layout-only change, compare every moved source byte-for-byte and
validate source lists, header staging, local links and target plans. Module names,
instance hierarchy and public target names are preserved. These checks do not
claim a new hardware run or replace behavioral acceptance for changed logic.

For assignment-level macro adoption, expand the committed common definitions
and compare the resulting token sequence with the pre-conversion product RTL.
Include synchronous and asynchronous processes, array writes, multiple writes
to a destination, and the debug response helper macro. Preserve immediate versus
concurrent assertion sampling and each original default, `$error`, or `$fatal`
failure action. Check assertion-excluded elaboration separately: empty macros
must leave caller semicolons and guards syntactically valid. Compare both normal and `SYNTHESIS` token sequences exactly; do not erase
original diagnostics from the baseline comparison. Assertions without an exact
shared form retain their original syntax and synthesis visibility.

Use the smallest scheduled asserted compile/elaboration checks covering the
board closure and retained teaching/cache-only compositions. The firstmate
assigns each heavy check with a wall limit no greater than 30 seconds; timeout
is incomplete evidence. Full Doom execution, firmware rebuild, and Quartus are
not required solely to revalidate path relocation. Macro primitive behavior is
covered by the [common DV owner](../../common/clock_reset/DV.md); any changed
functional behavior still requires its own focused consumer test.
