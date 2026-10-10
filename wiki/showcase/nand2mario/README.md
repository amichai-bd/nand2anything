# nand2mario simulation showcase

**Label: Verilator `n2m_system` simulation frame captures. These are not
physical DE10-Lite or DE2-115 board captures, VGA readback or photographs.**
Physical display evidence is tracked separately in
[#356](https://github.com/amichai-bd/nand2anything/issues/356).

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

![n2m_system elaborated hierarchy](system-hierarchy.svg)

`system-hierarchy.svg` is produced by
`python3 -B src/nand2mario/tools/system_diagram_svg.py --output wiki/showcase/nand2mario/system-hierarchy.svg`
from the `system` profile in
[nand2mario-rtl-diagram.json](../../src/nand2mario/rtl-diagram/nand2mario-rtl-diagram.json)
(fresh per `rtl_diagram.py check`). Boxes are elaborated instances; lanes group
by RTL directory; no connections are drawn.

![Regression replay](build-and-tests.svg)

`build-and-tests.svg` replays [regress-level0-summary.json](regress-level0-summary.json),
the summary of one real `python3 tools/build/regress.py run --area mario --level level0`
on the agent box (43/43 PASS, 36.3 s wall), via `src/nand2mario/tools/regress_svg.py`.
Entries are ordered by recorded duration on a compressed timeline.

## Credits and licences

The images show third-party homebrew games, all MIT-licensed; ROM binaries are
not redistributed here (see the qualification manifest for pinned digests).

- **Max Pirate** v1.0 by Marcel Wehrstedt (MIT). Its credits name GibbonGL's
  GB Oracles artwork and beatscribe audio.
- **Square Fall** v0.3 by bjorn_nah (Bjorn) (MIT; licence text added after the
  release, separately pinned).
- **Unstoppable Knight** 2.2.2 by Rafagars (Rafael Garcia) (MIT). Credits
  include an edited Twilight Drive track.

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
