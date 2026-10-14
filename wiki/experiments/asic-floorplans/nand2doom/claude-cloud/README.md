# nand2doom: claude-cloud

Entrant `claude-cloud` under [#591](https://github.com/amichai-bd/nand2anything/issues/591).
Rules: [shared contract](../../CONTRACT.md); readiness: [project page](../README.md).

Status: **blocked: common baseline not qualified**. The neutral full-SoC
boundary `n2d_asic_soc` is in progress in
[#593](https://github.com/amichai-bd/nand2anything/issues/593) /
[PR #596](https://github.com/amichai-bd/nand2anything/pull/596) and is not
merged or qualified. This entry adopts that frozen top; it defines no top of
its own. Planned physical key: `n2d_asic_soc__claude_cloud`, if #596 freezes
that name.

<!-- wiki-budget: full-SoC entry needs inventory, plan and evidence plan in one page -->

## Readiness inventory

Measured at `169bf8f` with Yosys 0.62 + yosys-slang under the
[cfg/asic.json](../../../../../cfg/asic.json) pins, using port-only stubs for
Intel primitives. It is entrant scouting, not baseline evidence; the full
tables are in the [#591 inventory comment](https://github.com/amichai-bd/nand2anything/issues/591#issuecomment-6157555805).
Product facts belong to the [platform](../../../../src/nand2doom/platform/HAS.md)
and [memory](../../../../src/nand2doom/memory/HAS.md) owners.

| Item | Finding |
| --- | --- |
| Boundary | `n2d_system` excludes the SDRAM controller; the full SoC is the DE2-115 profile (full-width framebuffer, 4-way D$, prefetch 2) plus `n2d_memory_controller` and reset sync |
| Synthesis | 0 elaboration errors; IHP-mapped 81.7k cells, 1.26 mm² std-cell, 11,870 flops (memories kept as arrays) |
| Memories | 2.63 Mbit in 29 arrays, all at 25 MHz: framebuffer 16 × 16384×8, D$ data 4 × 512×128 SDP, I$ 2 × 512×141, BTB 1024×36, debug staging and payload, TDP palette |
| Macro area | ≈ 10.8 mm² if 1P write-through proofs hold; ≈ 17.0 mm² with same-clock SDP on 2P; framebuffer alone 7.9–12.4 mm² |
| Clocks | One 25 MHz domain; DRAM_CLK and VGA_CLK are the inverted clock; JTAG TCK asynchronous |
| IO | ≈ 64 signals: x16 SDRAM, RGB444 + sync, UART, PS/2; plus 9 JTAG scan signals |

Blockers, all owned by #593 or the common memory work in
[#584](https://github.com/amichai-bd/nand2anything/issues/584):

- No ASIC backend for SDP, TDP or dual-clock RAM; pinned ORFS ships IHP 1P
  (write-through) macros only, so read-first SDP needs proofs or 2P views.
- The FPGA PLL and `sld_virtual_jtag` need a neutral replacement; the portable
  TAP ties TCK low and would let synthesis delete the keyboard endpoint.
- The SDRAM and VGA IO budgets must be frozen for the ASIC boundary.

## claude-cloud physical-design plan

**Proposal only; nothing below is measured or qualified.** Primary platform
IHP SG13G2 at 25 MHz; sky130hd and asap7 have no comparable SRAM views, so
they stay logic-only estimates.

| Choice | Proposal | Rationale |
| --- | --- | --- |
| Core size | 16–24 mm², square (4.0–4.9 mm side) | Macros × 1.25 for halos and channels plus logic at 0.55 density; macro-dominated |
| Aspect ratio | 1:1 | Framebuffer columns and cache ring both fit a square; no pad-limited edge |
| Utilization | 0.50–0.55 std-cell in the free region | Room for buffering long macro-to-scanout nets |
| Hierarchy | Flat first | ≈ 82k cells is tractable on 4 cores; fall back to a framebuffer + scanout partition beside a CPU/cache/MC partition if CTS or routing struggles |
| Macros | Framebuffer macros in two columns on one edge, scanout logic between them and the VGA pins; I$/D$/BTB macros around the CPU; staging/payload near the debug UART | Keeps the largest bus fan-out short and leaves a central channel for the CPU |
| IO and pins | SDRAM pins and their IO registers on one side, VGA on the framebuffer side, UART/PS/2/JTAG on the remaining side | Shortest forwarded-clock and capture paths |
| PDN | IHP template rings plus straps on the upper metals; macro rings with straps over macro rows | Framebuffer macros draw the bulk of the current |
| CTS and placement | Default ORFS CTS with buffer limits checked on the inverted DRAM/VGA clock outputs; timing-driven global placement; macro halos ≥ 20 µm | Keep the two forwarded clocks balanced against their IO budgets |

Milestones, in order:

1. Adopt the qualified #596 boundary, closure and reference SDC.
2. Floorplan only: macro placement and PDN, with die/core area recorded.
3. CPU + caches block place and route (milestone, not completion).
4. Full flat SoC through route, setup and hold per clock, with all memories.
5. Seed or density sweep, recording every point.

## Evidence

None yet. Planned per the [result record](../../CONTRACT.md#required-result-record):
provenance, correctness and memory checks, completion stage, setup/hold per
clock, unconstrained endpoints, std-cell/macro/core/die area, route and deck
DRC with connectivity, per-stage runtime and host resources, and tradeoffs.
