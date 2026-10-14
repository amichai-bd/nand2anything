# nand2linux: claude-cloud

Entrant `claude-cloud` under [#591](https://github.com/amichai-bd/nand2anything/issues/591).
Rules: [shared contract](../../CONTRACT.md); readiness: [project page](../README.md).

Status: **blocked: common baseline not qualified**. The neutral full-SoC
boundary `n2l_asic_core` is in progress in
[#593](https://github.com/amichai-bd/nand2anything/issues/593) /
[PR #596](https://github.com/amichai-bd/nand2anything/pull/596) and is not
merged or qualified. This entry adopts that frozen top; it defines no top of
its own. Planned physical key: `n2l_asic_core__claude_cloud`, if #596 freezes
that name.

<!-- wiki-budget: full-SoC entry needs inventory, plan and evidence plan in one page -->

## Readiness inventory

Measured at `169bf8f` with Yosys 0.62 + yosys-slang under the
[cfg/asic.json](../../../../../cfg/asic.json) pins, using port-only stubs for
the PLL and virtual JTAG. It is entrant scouting, not baseline evidence; the
full tables are in the [#591 inventory comment](https://github.com/amichai-bd/nand2anything/issues/591#issuecomment-6157555805).
Product facts belong to the [platform](../../../../src/nand2linux/platform/HAS.md)
and [DE2-115](../../../../src/nand2linux/fpga/DE2-115.md) owners.

| Item | Finding |
| --- | --- |
| Boundary | `n2l_soc` excludes the console PHY, boot-DMA engine and boot UART handoff, which live in the board top and are product logic |
| Synthesis | 0 elaboration errors; IHP-mapped 218.7k cells, 4.06 mm² std-cell, 43,194 flops (≈ 16k are small inferred arrays) |
| Memories | 1.53 Mbit: I$ data 4096×128 SDP (largest), I$ tags 512×159, D$ data 1024×128 and tags 256×92, host window 4 × 16384×8 TDP, VGA 8 × 1024×8 bus copies and 8 × 1024×8 dual-clock pixel copies, boot-DMA 8192×8, boot ROM 256×128 |
| Macro area | ≈ 8.7 mm² (1P where proofs hold) to ≈ 12.2 mm² (2P for SDP) |
| Clocks | clk_cpu 25 MHz; clk_mem 100 MHz, rising-aligned 4:1; sdram_clk 100 MHz at −3 ns; pixel and DAC 25 MHz as an asynchronous group; JTAG TCK |
| IO | ≈ 92 signals: x32 SDRAM at CL2/BL4, RGB444 + sync, console/boot UART, PS/2; plus 9 JTAG scan signals |

Blockers, owned by #593 or the common memory work in
[#584](https://github.com/amichai-bd/nand2anything/issues/584):

- yosys-slang silently drops `$readmemh`, so the boot ROM needs an ASIC
  backend with a frozen image hash.
- No open IHP PLL: the four clocks and the DRAM phase come from outside the
  core, and the Cyclone SDRAM capture margins must be re-derived.
- The 64 KiB TDP host window and the dual-clock VGA RAM have no 1P mapping;
  pinned ORFS lacks 2P views.
- The Quartus product multicycles on the 4:1 crossing and DQ capture must be
  carried into the reference SDC; agent exceptions are forbidden.

## claude-cloud physical-design plan

**Proposal only; nothing below is measured or qualified.** Primary platform
IHP SG13G2 with the product clocks; sky130hd and asap7 stay logic-only
estimates.

| Choice | Proposal | Rationale |
| --- | --- | --- |
| Core size | 18–23 mm², square (4.3–4.8 mm side) | Macros × 1.25 plus 4.1 mm² logic at 0.55 density |
| Aspect ratio | 1:1, revisit 4:3 if the SDRAM edge needs more pins | ≈ 92 signals fit one side per interface group |
| Utilization | 0.50–0.55 std-cell | 220k cells need buffering room for 100 MHz paths |
| Hierarchy | Three partitions reconnected at one top: CPU + MMU + caches (clk_cpu); SDRAM PHY + 4:1 crossing (clk_mem, at the pad edge); VGA + host window (clk_cpu/pixel). Flat as the control run | Separates the 10 ns domain so it closes locally; cross-boundary STA and connectivity checked at the top |
| Macros | I$ data and host window as edge columns; caches next to the CPU; VGA RAMs near the VGA pins; boot-DMA RAM near the UART | Largest macros on the periphery leave a central logic region |
| IO and pins | SDRAM side holds the 100 MHz IO registers and crossing; VGA side holds pixel/DAC logic; UART/PS/2/JTAG on the rest | Keeps 10 ns capture paths and the forwarded DRAM clock short |
| PDN | IHP template rings plus upper-metal straps; denser straps over the clk_mem partition | Highest switching activity sits at 100 MHz |
| CTS and placement | Separate CTS trees per domain with skew balanced between clk_cpu and clk_mem (they are synchronous); timing-driven placement; halos ≥ 20 µm | The 4:1 crossing relies on aligned rising edges |

Milestones, in order:

1. Adopt the qualified #596 boundary, closure, ROM image and reference SDC.
2. Floorplan only: partitions, macros and PDN, with areas recorded.
3. CPU + MMU + caches block place and route (milestone, not completion).
4. SDRAM PHY partition closed at 100 MHz against the reference IO budgets.
5. Integrated SoC through route with every memory, cross-partition setup/hold
   per clock and connectivity checks; flat control run alongside.
6. Density or seed sweep, recording every point.

## Evidence

None yet. Planned per the [result record](../../CONTRACT.md#required-result-record):
provenance, correctness and memory checks, completion stage, setup/hold per
clock and partition boundary, unconstrained endpoints, std-cell/macro/core/die
area, route and deck DRC with connectivity, per-stage runtime and host
resources, and tradeoffs.
