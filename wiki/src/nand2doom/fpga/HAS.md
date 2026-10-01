# nand2doom DE10-Lite hardware architecture

## Board contract

[`n2d_de10_lite`](../../../../src/nand2doom/rtl/other/n2d_de10_lite.sv) binds the
portable [platform](../platform/HAS.md) to the Terasic DE10-Lite,
device **10M50DAF484C7G**. It contains the RV32IM platform, both 16 KiB caches,
the framebuffer, and the three-master SDRAM controller. No fast-memory,
preload, or fault-injection module belongs to the hardware source closure.

The 50 MHz oscillator feeds a MAX 10 PLL at divide-by-two. The resulting
25 MHz clock drives the system, VGA, and SDRAM controller. SDRAM receives
the inverted system clock, giving command/write data half a cycle to settle
and allowing read capture after CAS-two plus device output delay. Reset from
KEY0 or loss of PLL lock asserts asynchronously through the common reset
synchronizer and releases on a 25 MHz edge. SDRAM then initializes for at
least 200 microseconds; the platform remains reset until initialization
completes. UART loading starts with the CPU halted at PC zero.

LEDR bits are: 0 PLL locked, 1 SDRAM initialized, 2 CPU halted, 3 platform
reset. VGA retains RGB444 and the existing 800x525 raster. Cache geometry,
address map, palette semantics, serial protocol, and unified Set-2 FIFO retain
their subsystem contracts. There is one framebuffer.

## Electrical interfaces

[`src/nand2doom/cfg/n2d_quartus.json`](../../../../src/nand2doom/cfg/n2d_quartus.json) owns every top-level
pin and the source manifest. UART RX/TX use Arduino D0/D1 (AB5/AB6); PS/2
clock/data use GPIO0/1 (V10/W10). These are **3.3 V logic** interfaces;
a 5 V keyboard requires suitable level conversion. The board has no native
PS/2 connector or USB-to-UART adapter. RX and PS/2 inputs have weak pull-ups.
KEY0 uses the board's Schmitt-trigger standard; other used pins use
3.3-V LVTTL. SDRAM and VGA outputs use 8 mA drive; UART TX and LEDs use
4 mA. This bounds drive for the single SDRAM load and VGA resistor DAC while
avoiding excessive drive on status/serial pins. Unused pins are inputs.

Pin/device facts follow the Terasic DE10-Lite User Manual, tables 3-2, 3-3,
3-5, 3-7, 3-8, 3-10, and 3-12
([manufacturer manual hosted by TI](https://e2e.ti.com/cfs-file/__key/communityserver-discussions-components-files/73/DE10_2D00_Lite_5F00_User_5F00_Manual.pdf)).
The owner-authored Linux baseline and nand2mario board references were inspected read-only for
cross-checking. No product RTL or build-tool code is imported from them.

## Acceptance

The [Quartus command](../../../tools/build/SPEC.md#quartus-hardware-build)
must complete analysis/synthesis, fitting, timing, and assembly. All generated
projects, inputs, databases, reports, and images stay under `workdir/`.
Acceptance requires M9K mapping of cache data/tags, framebuffer and the 4096-byte
bulk UART staging buffer, resource
fit, nonnegative setup/hold/recovery/removal timing, and no unexplained
unconstrained clocks or I/O. Warning ownership belongs to the [MAS](MAS.md).

Verilator requires no vendor libraries. The portable clock model checks board
wiring/reset/division; fitted PLL and timing reports establish hardware clock
evidence. Simulation and compilation do not claim physical operation.
Programming requires separate authorization.

The [bulk UART](../io/MAS.md#bulk-wire-extension) retains the same pins and
1 Mbaud, requires no driver latency change and uses no external staging memory.
Every RTL change requires a new fitted source closure and SOF; an older retained
image is not bulk support evidence. Compile workers are capped at two.

- [Microarchitecture](MAS.md)
- [Verification](DV.md)
