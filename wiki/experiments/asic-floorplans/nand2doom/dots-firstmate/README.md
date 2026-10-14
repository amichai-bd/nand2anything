# nand2doom: dots-firstmate

Partial source delivery under [#603](https://github.com/amichai-bd/nand2anything/issues/603)
and [#589](https://github.com/amichai-bd/nand2anything/issues/589).
The [contract](../../CONTRACT.md) and [candidate baseline](../../BASELINE.md)
own acceptance. These are non-comparable readiness results, without timing
closure, routed completion or signoff.

## Physical source

The [configuration](../../../../../src/nand2doom/asic/openroad/ihp-sg13g2/n2d_asic_soc__dots_firstmate/config.mk)
consumes neutral `inputs.mk` unchanged, without replacement timing constraints.
The full `n2d_asic_soc` includes CPU, caches, predictor, debug/UART, complete
framebuffer/palette storage, video, PS/2, scan, reset/CDC and SDRAM controller.
External SDRAM, clock providers, TAP, pads and DAC remain outside.

- Die: 9200 µm square; core: `(100.32,102.06)–(9099.84,9102.24)` µm.
- 323 SRAMs: 18×18 slots, 480×480.06 µm pitch, alternating MX/R0.
- Exact inventories, master/site/grid and port checks precede placement.
- SDRAM east, VGA north, scan west, controls south; 12/15 µm row-cut halos.
- SRAM VDD!/VDDARRAY!/VSS! connections; TopMetal2 offset 19.6 µm.

[Offline Tcl/Make tests](../../../../../src/nand2doom/tools/tests/test_n2d_asic_floorplan.py)
verify commands and negative guards. Native measurements used separate direct
OpenROAD scripts, not this canonical ORFS recipe.

## Actual readiness

[Physical-stage evidence](https://github.com/amichai-bd/nand2anything/pull/607)
records OpenROAD 26Q2, pinned ORFS views, hashes, attempts and preservation.
Repair003 retains 13,740 sequential cells, 323 SRAMs and 90 port bits in
272,984 instances. Fresh complete VDD/VSS geometry/connectivity passed.

| Scenario | Result |
| --- | --- |
| Repaired ideal clocks, no RC | FAIL: setup WNS/TNS 0/0 ns; hold −0.38/−424.52 ns; fanout 117 versus limit 8 |
| Separate placement-RC diagnostic | Max/min WNS −4.69/−0.33 ns |

Repaired ODB SHA256:
`5448166cdb38e36e6ffe66b888c739ef0856b6be6c50615867a0fd119cdedd80`.
Schema3 preservation receipt SHA256:
`48eea985ee050cc4f5f23496009eeaf84daf17f52a61b9bfe5bad41a3604d6d9`.
Real full-layout/detail images remain outside GitHub; render receipt SHA256:
`41269353c482f161e67a4c80acd67bbf8ac18b845f21f2bdd80aa465b700f936`.
Historical failures remain retained, including corrected PDN intersections and
an exit-137 grid attempt of unconfirmed cause. Rendering retained a Qt diagnostic.

## Unfinished gates

Full baseline qualification (#593), both-product acceptance/image publication
(#603), CTS, routing, extracted timing, deck DRC/LVS and IR/EM (#589) remain
incomplete. Owner-deferred closure does not establish an engineering PASS.

A future canonical run requires independently admitted `N2A_SOC_INPUTS`,
`nand2doom/n2d_asic_soc__dots_firstmate`, `ihp-sg13g2`, 40 ns and the
[pinned environment](../../../../tools/asic/SPEC.md). The recipe is unexecuted;
the runner recreates its output directory, so never target retained evidence.
