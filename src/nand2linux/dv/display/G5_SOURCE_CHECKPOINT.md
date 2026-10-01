# Canonical VGA G5 source checkpoint

This is preparation for scheduled verification, **not an executed RTL PASS**.
The integration registers the nine scenarios and owning platform MAS/DV; actual
execution still requires firstmate scheduling. No product source or retained
display is changed.

## Public oracle and limits

`n2l_vga_scanout_fixture` exposes the actual canonical device's public MMIO
request and VGA pins. The host port stays idle. Both actual memories receive
all4096 initialized bytes by MMIO; checked scanout has no concurrent RAM
writes, avoiding the specified mixed-clock collision ambiguity. No memory or
counter hierarchy is read or forced. The requested control reset is1 and
color reset0x70, unlike the retained display's enable reset0.

The independent text/font pattern and explicit IRGB table retain
`test_display.py`'s reference, not its obsolete mailbox/epoch architecture.
For visible(x,y), cell=80*(y//16)+x//8, fontbyte=16*text[cell]+y%16,
bit=x%8 (bit0leftmost); foreground/background are the high/low color nibbles.
Outside640x480, RGB is black. Timing is800x525, HS low656..751 and VS
low490..491,25MHz. All pixels, not just selected coordinates, are checked.

Output falling VSYNC is the sole alignment event, labelled x0,y490 by that
contract. Its interpretation is checked by HS edges656/752 clocks later,
VS rising1600 clocks later and period420000; no subsequent edge re-aligns
the oracle. RGB is compared on those same output samples, without an extra
fitted pixel shift. Distinct glyph bits at adjacent cells/rows and blanking
edges therefore detect relative sync/RGB latency errors. This validates the
specified two-read pipeline's externally observable alignment, not an
internal flop count or metastability property.

Settings cross through two sampling stages and commit at raw frame start.
Boundary writes use a1us margin around the **output** frame start derived
from VSYNC+28000 pixel clocks. Maximum80ns bus acceptance delay remains well
inside that margin, which also exceeds the two-stage crossing and pixel tail.
The test checks old/new visible frames and holds requested settings stable;
it does not claim arbitrary rapidly toggling multi-bit settings are atomic.
No request readback is called an active-settings acknowledgement. There is
no canonical epoch/mailbox/frame-count witness to import from retained tests.

## Finite target matrix (registered; execution pending)

All targets: kind=cocotb; top=`n2l_vga_scanout_fixture` (structural-disabled uses
the public-port `n2l_vga_scanout_disabled_fixture` wrapper with parameter0);
module=`src.nand2linux.dv.display.test_vga_scanout`; seed85;
clock_hz25000000; max_cycles2000000; timeout_seconds120; public_depth1.
Each target selects exactly one testcase, not all tests in the module.
Cocotb additionally has an80ms simulated-time deadline and the monitor counts
every pixel edge including reset, initialization, alignment and settling.

| Proposed target | Testcase | SCANOUT_ENABLE | Obligation |
| --- | --- | --- | --- |
| n2l_vga_scanout | canonical_raster | 1 | Two full frames, color0xe1, real text/font pipeline |
| n2l_vga_palette | canonical_palette | 1 | Two full frames, alternate existing color0x2d |
| n2l_vga_runtime_disabled | canonical_runtime_disabled | 1 | Two black frames with exact running sync |
| n2l_vga_structural_disabled | canonical_structural_disabled | 0 | Black/high sync despite requested enable; MMIO remains reachable |
| n2l_vga_color_before7 | canonical_color_before_7 | 1 | Stable color written before boundary, phase7ns |
| n2l_vga_color_after19 | canonical_color_after_19 | 1 | Stable color written after boundary, phase19ns |
| n2l_vga_disable_before19 | canonical_disable_before_19 | 1 | Disable at next boundary; sync remains live |
| n2l_vga_enable_after7 | canonical_enable_after_7 | 1 | Re-enable at following boundary; current frame stays black |
| n2l_vga_reset_reacquire | canonical_reset_reacquire | 1 | Second reset, public-pin fresh alignment, retained RAM contents |

Worst ordinary raster: initialization<10000 clocks + alignment<=420001 +
settling420000 + checking840000, total<1690002. Boundary adds28000 clocks,
total<1718002. Reset case omits the extra settling frame and stays below
two alignments+two complete frames+initialization/reset, under1691000.
These are static conservative budgets; actual execution must report counts.

## Proposed source closure

In this order:

1. `src/nand2linux/dv/other/n2l_unit_lint.v`
2. `src/nand2linux/rtl/core/n2l_pkg.sv`
3. `src/common/rtl/n2a_sync_ram.sv`
4. `src/common/rtl/n2a_sync_ram_held.sv`
5. `src/common/rtl/n2a_sdp_ram_dc_portable.sv`
6. `src/nand2linux/rtl/other/n2l_vga_ram.sv`
7. `src/nand2linux/rtl/other/n2l_vga_sync_gen.sv`
8. `src/nand2linux/rtl/other/n2l_vga_engine.sv`
9. `src/nand2linux/rtl/other/n2l_vga.sv`
10. `src/nand2linux/dv/display/n2l_vga_scanout_fixture.sv`

The first entry's existing exact package diagnostics need explicit owning-DV
and source-list test integration; no exemption is added here. Any new
engine/fixture/static-disabled diagnostic requires review, not blanket waiver.
No claim is made that this not-yet-compiled closure is warning-clean.

Fast host check:

```sh
python3 -B -Werror -m unittest src.nand2linux.dv.display.test_vga_scanout_oracle -v
python3 tools/style/rtl_style.py check --project nand2linux
```

Host checks only sanity-check the independent oracle. A warning-clean actual
Verilator run at the integrated exact head remains the G5 acceptance gate.
Native RAM inference, fitted CDC timing, software snapshot coherence and
physical VGA remain separate obligations.
