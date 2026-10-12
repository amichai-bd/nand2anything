# nand2mario simulation showcase

**Label: Verilator `n2m_system` simulation frame captures. These are not
physical DE10-Lite or DE2-115 board captures, VGA readback or photographs.**
Physical DE2-115 board captures are on the separately labelled
[board page](board/README.md).

The frames are the 160x144 four-shade framebuffer samples written by the
pinned game qualification (`src.nand2mario.dv.system.test_system_games`,
[#395](https://github.com/amichai-bd/nand2anything/issues/395)), seed 42,
scaled 2x nearest-neighbour. Each game is sampled at five scripted input
steps: title, Start pressed, Start released, play, Right pressed. GIFs show
those samples at 1000 ms each (identical consecutive samples merged); this is
an editorial loop, not measured frame rate.

![Title screens of Max Pirate, Square Fall and Unstoppable Knight in Verilator simulation](games-title-strip.png)

| Max Pirate | Square Fall | Unstoppable Knight |
| --- | --- | --- |
| ![Max Pirate simulation samples](max-pirate.gif) | ![Square Fall simulation samples](square-fall.gif) | ![Unstoppable Knight simulation samples](unstoppable-knight.gif) |

## Architecture and tests

**Repository data, not board evidence.** The three panels are rendered by the
shared [showcase tool](../../tools/showcase/SPEC.md) from simulation, tooling
and synthesis records; `python3 -B tools/showcase/showcase.py check` fails when
one no longer matches its inputs.

![n2m_system elaborated hierarchy](system-hierarchy.svg)

`system-hierarchy.svg` draws the `system` profile of
[nand2mario-rtl-diagram.json](../../src/nand2mario/rtl-diagram/nand2mario-rtl-diagram.json)
(fresh per `rtl_diagram.py check`). Boxes are elaborated instances; lanes group
by RTL directory; no connections are drawn.

![Regression replay](build-and-tests.svg)

`build-and-tests.svg` replays [regress-level0-summary.json](regress-level0-summary.json),
the summary of one real `python3 tools/build/regress.py run --area mario --level level0 --jobs 2`
at main commit `6749097` in the cloud agent container (56/56 PASS, 196.7 s wall).
Entries are ordered by recorded duration on a compressed timeline.

![nand2mario project stats](project-stats.svg)

`project-stats.svg` counts code and tests at commit `6749097` by the
[counting rules](../../tools/showcase/SPEC.md#counting-rules). Hardware size is
the same diagram profile; the FPGA fit is the DE10-Lite
[fitted results](../../src/nand2mario/fpga/HAS.md#fitted-results) recorded at
source `2c669dc` ([#529](https://github.com/amichai-bd/nand2anything/pull/529)).
No fit was run for this panel.

## Games gallery (all pinned ROM-only homebrew)

![Seven homebrew games on n2m_system in Verilator simulation](games-gallery.png)

Candidates are the 32 KiB ROM-only homebrew pins in nand2mario's
`tools/n2m/dependencies.json`, each SHA-256 and licence-notice checked by
`game_qualification.py fetch`. ROMs stay in untracked `workdir/`. The four
extra games use a showcase-only generic scenario (title 320 periods, Start,
play, Right, release) with the independent title-hash check skipped; that is
**not** #395 qualification.

| Game | LCD on in sim | Showcase run result | Gallery frame |
| --- | --- | --- | --- |
| Max Pirate, Square Fall, Unstoppable Knight | yes | #395 scenario PASS | play |
| Libbet and the Magic Floor | yes | PASS; **title and play frames show a garbled background** (story screen is clean): likely RTL discrepancy, to investigate | release (story screen) |
| Alien Invasion | yes | PASS | play |
| Airaki | yes | renders intro; generic scenario FAIL (title/play/right identical: still on intro) | release |
| GB Wordyl | yes | renders title; generic scenario FAIL (no Start read in the window) | release |
| Wyrmhole 1.1 | **no** | FAIL: no completed frame in 320 periods; CPU ran (2.1 M retirements), hot loop at PC 0x6370, LCD never on (expected per nand2mario) | — |
| Rex Run v1.0 | **no** | FAIL: no completed frame in 320 periods; CPU ran (2.25 M retirements), hot loop at PC 0x117A, LCD never on (expected per nand2mario) | — |

PostBot (MBC1, 64 KiB) is outside this ROM-only runner and was not run.

## Credits and licences

The images show third-party homebrew games under their own licences; ROM binaries are
not redistributed here (see the qualification manifest for pinned digests).

- **Max Pirate** v1.0 by Marcel Wehrstedt (MIT). Its credits name GibbonGL's
  GB Oracles artwork and beatscribe audio.
- **Square Fall** v0.3 by bjorn_nah (Bjorn) (MIT; licence text added after the
  release, separately pinned).
- **Unstoppable Knight** 2.2.2 by Rafagars (Rafael Garcia) (MIT). Credits
  include an edited Twilight Drive track.
- **Libbet and the Magic Floor** v0.08 by Damian Yerrick (pinobatch) (Zlib).
- **Alien Invasion** v1.0.0 by NiliusJulius (GPL-3.0-only).
- **Airaki** by furrtek (GPL-3.0-or-later).
- **GB Wordyl** 0.85 by bbbbbr (GPL-3.0-only).

Licence texts are the pinned notices fetched beside each ROM; see the upstream
sources linked from nand2mario's `tools/n2m/dependencies.json`.

## Reconstructing the media

Run the game qualification, then:

```sh
python3 -B src/nand2mario/tools/sim_showcase_render.py \
  --results <qualification workdir>/results \
  --output wiki/showcase/nand2mario --source-commit <qualified commit>
```

The tool verifies each GIF frame pixel-for-pixel against its PNG.

## Provenance

[provenance.json](provenance.json) records the source revision (qualification
commit `20972c0`, the #395 branch at capture time), seed, ROM image SHA-256,
and SHA-256 of every source and output frame.
