# nand2mario simulation showcase

**Label: Verilator `n2m_system` simulation frames**, not DE10-Lite or DE2-115
board captures, VGA readback or photographs. Physical DE2-115 captures are on
the [board page](board/README.md).

Frames are the 160x144 four-shade framebuffer samples written by the pinned
game qualification (`src.nand2mario.dv.system.test_system_games`,
[#395](https://github.com/amichai-bd/nand2anything/issues/395)), seed 42,
scaled 2x nearest-neighbour, at five scripted steps: title, Start pressed,
Start released, play, Right pressed. GIFs show them at 1000 ms each
(identical consecutive samples merged): an editorial loop, not frame rate.

![Title screens of Max Pirate, Square Fall and Unstoppable Knight in Verilator simulation](games-title-strip.png)

| Max Pirate | Square Fall | Unstoppable Knight |
| --- | --- | --- |
| ![Max Pirate simulation samples](max-pirate.gif) | ![Square Fall simulation samples](square-fall.gif) | ![Unstoppable Knight simulation samples](unstoppable-knight.gif) |

## Architecture and tests

[Panels explained](../README.md#architecture-and-tests-panels): repository data, not board evidence.

![n2m_system elaborated hierarchy](system-hierarchy.svg)
![Regression replay](build-and-tests.svg)
![nand2mario project stats](project-stats.svg)

| Panel | Data |
| --- | --- |
| Hierarchy | `system` profile of [nand2mario-rtl-diagram.json](../../src/nand2mario/rtl-diagram/nand2mario-rtl-diagram.json) (fresh per `rtl_diagram.py check`), lanes by RTL directory |
| Regression | [regress-level0-summary.json](regress-level0-summary.json): `--area mario`, main `6749097`, cloud agent container, 56/56 PASS, 196.7 s wall |
| Stats | commit `6749097`; fit from the DE10-Lite [fitted results](../../src/nand2mario/fpga/HAS.md#fitted-results) at source `2c669dc` ([#529](https://github.com/amichai-bd/nand2anything/pull/529)) |

## Games gallery (all pinned ROM-only homebrew)

![Seven homebrew games on n2m_system in Verilator simulation](games-gallery.png)

Candidates are the 32 KiB ROM-only homebrew pins in nand2mario's
`tools/n2m/dependencies.json`, each SHA-256 and licence-notice checked by
`game_qualification.py fetch`; ROMs stay in untracked `workdir/`. The four
extra games use a showcase-only generic scenario (title 320 periods, Start,
play, Right, release) without the independent title-hash check: **not** #395
qualification.

| Game | LCD on in sim | Showcase run result | Gallery frame |
| --- | --- | --- | --- |
| Max Pirate, Square Fall, Unstoppable Knight | yes | #395 scenario PASS | play |
| Libbet and the Magic Floor | yes | PASS; **title and play frames show a garbled background** (story screen clean): likely RTL discrepancy, to investigate | release (story screen) |
| Alien Invasion | yes | PASS | play |
| Airaki | yes | renders intro; generic scenario FAIL (title/play/right identical: still on intro) | release |
| GB Wordyl | yes | renders title; generic scenario FAIL (no Start read in the window) | release |
| Wyrmhole 1.1 | **no** | FAIL: no completed frame in 320 periods; CPU ran (2.1 M retirements), hot loop at PC 0x6370, LCD never on (expected per nand2mario) | — |
| Rex Run v1.0 | **no** | FAIL: no completed frame in 320 periods; CPU ran (2.25 M retirements), hot loop at PC 0x117A, LCD never on (expected per nand2mario) | — |

PostBot (MBC1, 64 KiB) is outside this ROM-only runner and was not run.

## ASIC layouts

**Label: post-route layout, not fabricated.** KLayout batch renders of the
ORFS 26Q2 `6_final.gds` of the [n2m ASIC chip](../../src/nand2mario/chip/HAS.md#estimates)
reference baseline (claude-cloud): no photograph, no silicon, no timing
signoff. `asic.py render` draws fixed layer colours into palette PNGs
without metadata, so the same GDS gives byte-identical files; commits, GDS
and image SHA-256 are in [asic-provenance.json](asic-provenance.json).

| Image | Platform, design | View |
| --- | --- | --- |
| ![IHP full chip](asic-n2m_chip-ihp-sg13g2.png) | IHP SG13G2, `n2m_chip`, commit `cf9dd62` | Whole die: pad ring, VRAM and WRAM macros, logic, power grid |
| ![IHP SRAM corner](asic-n2m_chip-ihp-sg13g2-corner.png) | IHP SG13G2, `n2m_chip`, commit `cf9dd62` | 240 x 160 um at the top-left corner of the lowest SRAM macro |
| ![sky130hd core](asic-n2m_chip_core-sky130hd.png) | sky130hd, `n2m_chip_core` (core only, memories mocked), commit `83660db` | Whole core |
| ![ASAP7 core](asic-n2m_chip_core-asap7.png) | ASAP7 (predictive), `n2m_chip_core` (core only, memories mocked), commit `bc21f58` | Whole core |

## Credits and licences

Third-party homebrew under their own licences; ROMs are not redistributed
(the qualification manifest pins digests; licence texts are the pinned
notices fetched beside each ROM, with upstream sources linked from
`tools/n2m/dependencies.json`).

| Game | Author | Licence |
| --- | --- | --- |
| Max Pirate v1.0 | Marcel Wehrstedt; credits GibbonGL's GB Oracles artwork and beatscribe audio | MIT |
| Square Fall v0.3 | bjorn_nah (Bjorn) | MIT (licence text added after the release, separately pinned) |
| Unstoppable Knight 2.2.2 | Rafagars (Rafael Garcia); credits an edited Twilight Drive track | MIT |
| Libbet and the Magic Floor v0.08 | Damian Yerrick (pinobatch) | Zlib |
| Alien Invasion v1.0.0 | NiliusJulius | GPL-3.0-only |
| Airaki | furrtek | GPL-3.0-or-later |
| GB Wordyl 0.85 | bbbbbr | GPL-3.0-only |

## Reconstructing the media

Run the game qualification, then (the tool verifies each GIF frame
pixel-for-pixel against its PNG):

```sh
python3 -B src/nand2mario/tools/sim_showcase_render.py \
  --results <qualification workdir>/results \
  --output wiki/showcase/nand2mario --source-commit <qualified commit>
```

## Provenance

[provenance.json](provenance.json) records the source revision (qualification
commit `20972c0`, the #395 branch at capture time), seed, ROM SHA-256 and the
SHA-256 of every source and output frame.
