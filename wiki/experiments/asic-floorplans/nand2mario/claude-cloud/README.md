# nand2mario: claude-cloud

Entrant `claude-cloud` under [#591](https://github.com/amichai-bd/nand2anything/issues/591).
Rules: [shared contract](../../CONTRACT.md); readiness: [project page](../README.md).

Status: **blocked: common baseline not qualified**. The full-chip PoC in
[#585](https://github.com/amichai-bd/nand2anything/issues/585)
(claude-cloud-firstmate) is a candidate baseline, but a separate contract
baseline issue must still qualify its top, closure, constraints and views.

## Readiness inventory

Scouted at `169bf8f`; product facts belong to the
[system owner](../../../../src/nand2mario/system/HAS.md).

| Item | Finding |
| --- | --- |
| Memories | Frame RAM 3 × 32768×2 SDP; VRAM and WRAM 8K×8; OAM 256×8, HRAM 128×8, loader 256×8; cartridge external over SDRAM |
| Clocks | 25 MHz with clock enables, from the FPGA PLL; virtual JTAG asynchronous |
| IO | Cartridge bus or SDRAM, video, joypad, UART loader; #585 owns the pad list |
| Blockers | Project-local `n2m_dual_port_ram` read-during-write semantics need an audit; whether frame RAM and VGA scanout are in the boundary is a baseline decision; PLL and JTAG need neutral replacements |

## claude-cloud physical-design plan

**Proposal only; nothing is measured.**

- **Size and shape:** square core sized by VRAM/WRAM and frame-RAM macros,
  utilization 0.55.
- **Hierarchy:** flat.
- **Macros:** VRAM and frame RAM next to the PPU; WRAM next to the CPU;
  OAM/HRAM as flops unless the baseline maps them.
- **IO:** cartridge bus on one side, video beside the PPU, joypad/UART on the
  rest.
- **PDN and CTS:** IHP template grid with macro rings; default CTS.
- **Order:** adopt the qualified baseline, floorplan, then full chip through
  route.

## Evidence

None yet. Planned per the [result record](../../CONTRACT.md#required-result-record).
