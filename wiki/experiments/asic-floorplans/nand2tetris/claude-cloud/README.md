# nand2tetris: claude-cloud

Entrant `claude-cloud` under [#591](https://github.com/amichai-bd/nand2anything/issues/591).
Rules: [shared contract](../../CONTRACT.md); readiness: [project page](../README.md).

Status: **blocked: common baseline not qualified**. The full-chip PoC in
[#584](https://github.com/amichai-bd/nand2anything/issues/584)
(claude-cloud-firstmate) is a candidate baseline, but a separate contract
baseline issue must still qualify its top, closure, constraints and views.
The existing `hack_cpu` ORFS inputs are a block, not the full computer.

## Readiness inventory

Scouted at `169bf8f`; product facts belong to the
[system owner](../../../../src/nand2tetris/system/HAS.md).

| Item | Finding |
| --- | --- |
| Memories | ROM 32K×16 (`n2a_rom`, image init), RAM 16K×16 single-port, screen 8K×16 TDP |
| Clocks | One 25 MHz domain from the FPGA PLL; virtual JTAG asynchronous |
| IO | Small: VGA, keyboard, debug; #584 owns the pad list |
| Blockers | yosys-slang drops `$readmemh` (ROM); 1P IHP macros are write-through, so the RAM needs a consumer proof; TDP screen needs 2P or flops; PLL and JTAG need neutral replacements |

## claude-cloud physical-design plan

**Proposal only; nothing is measured.**

- **Size and shape:** square core sized by the RAM/ROM macros, utilization
  0.55; small enough to stay pad-limited if a padring is in scope.
- **Hierarchy:** flat.
- **Macros:** RAM and screen macros on one edge, ROM opposite; CPU central.
- **IO:** VGA beside the screen macro, keyboard/debug on the remaining sides.
- **PDN and CTS:** IHP template grid with macro rings; default CTS.
- **Order:** adopt the qualified baseline, floorplan, then full chip through
  route.

## Evidence

None yet. Planned per the [result record](../../CONTRACT.md#required-result-record).
