# Screen showcase

The screen gallery reserves one card per FPGA destination. Gallery placement
is not evidence that a project's display or software is ready, and grants no
device reservation, programming, camera access or publication permission.
The [architecture overview](../project/architecture.md) owns project status.
Each product page also has an **Architecture and tests** section: hierarchy,
level0 replay and stats SVGs from the [showcase tool](../tools/showcase/SPEC.md).
They are repository data, not screen evidence, and sit outside the PNG/GIF
gallery rule.

## Replacement ownership

| Project | Current media | Provenance and remaining capture |
| --- | --- | --- |
| nand2tetris | [Emulator simulation stills and sampled GIF](tetris/README.md); [SVG](nand2tetris-placeholder.svg), [PNG](nand2tetris-placeholder.png), [GIF](nand2tetris-placeholder.gif) placeholders remain documentation | [Simulation provenance](tetris/README.md#provenance); [historical webcam photograph](tetris/README.md#historical-webcam-photograph); [DE2-115 photograph tracked in #230](tetris/README.md#de2-115-webcam-photograph-tracked-in-230) |
| nand2mario | [Verilator simulation stills and GIFs](nand2mario/README.md); [SVG](nand2mario-placeholder.svg), [PNG](nand2mario-placeholder.png), [GIF](nand2mario-placeholder.gif) placeholders remain documentation | [DE2-115 board snapshots, webcam photograph and provenance](nand2mario/board/README.md) |
| nand2doom | [Physical framebuffer PNGs and sampled GIFs](doom/README.md) and a separate [webcam photograph](doom/README.md#webcam-photograph); [SVG](nand2doom-placeholder.svg) placeholder | [Framebuffer provenance](doom/README.md#provenance), [webcam provenance](doom/webcam-provenance.json) |
| nand2linux | [DE2-115 boot, donut and shell GIFs read live from VGA text memory](nand2linux/README.md#live-vga-text-readouts-on-the-de2-115) with matching webcam photographs; earlier DE10-Lite character/font-memory PNG and GIF, webcam still and UART replay | [DE2-115 readout manifest](nand2linux/de2-115-vga-manifest.json); [DE10-Lite capture provenance](nand2linux/linux-vga-text-provenance.json) |
| nand2fabric | None; no mesh display exists | The [mesh architecture owner](../src/nand2fabric/README.md) defines demonstration content and assigns capture work first; no synthetic screen or new placeholder is made here |

## Media and captions

- Each project's gallery needs a lossless PNG screenshot and a small GIF of
  its actual FPGA VGA output with at least two distinct captured frames.
  PNG/GIF only; SVG placeholders are documentation, not screen evidence.
- Reviewed digital display-memory reconstruction is allowed with its stated
  acquisition limits; it is not a raster measurement or photograph. Doom's
  physical-framebuffer requirement is stricter. Linux's character/font-memory
  samples satisfy the VGA-GIF rule; its UART replay (typeset from retained
  UART bytes, with editorial cards and time compression) does not.
- Every real-media entry states **physical hardware**, **Verilator
  simulation** or **emulator simulation**; names source revision, build and
  acquisition method; and links reviewed evidence. Photographs are labelled
  apart from framebuffer readback.
- Document dimensions, pixel decoding and palette, hashes and asset
  licenses/notices. Verify the still and every decoded GIF frame against
  retained source pixels. Label GIFs **sampled animation** with explicit
  frame durations; never imply real-time frame rate.
- Publish only redistributable content: no private machine details,
  commercial game assets or synthetic substitute pixels. Camera capture and
  sharing have separate authorization boundaries.

The [DevOps output policy](../bkm/bkm_devops.md#output-and-evidence) lists
every publishable file and its size limit; the
[root layout](../project/root-layout.md) points there. Raw dumps, logs and
temporary renders stay in ignored `workdir/`. Other captures need a policy
change and notices first.

## Reproducing placeholder formats

The four placeholder SVGs are original documentation source: no imported game
art, embedded bitmap, script, external resource or font dependency beyond
local font fallback. Each PNG is a 640x360 render of its SVG. Each GIF loops
two 640x360 frames at 1000 ms, the accent bar alternating 38 and 22 pixels
tall with unchanged text: decorative **placeholder animation**, never screen
evidence.

Render from the repository root with ImageMagick 6.9.12-98 and DejaVu Sans
(fonts-dejavu-core 2.37). The 128-color palette is for placeholders only, not
a framebuffer decoding rule. Both frames together use at most 256 colors; all
eight outputs total under 1 MiB. Byte-identical regeneration holds only in
this environment.

```sh
mkdir -p workdir/showcase-placeholders
for project in nand2tetris nand2mario nand2doom nand2linux; do
  source_svg="wiki/showcase/${project}-placeholder.svg"
  frame="workdir/showcase-placeholders/${project}"
  sed 's/height="38"/height="22"/' "$source_svg" > "${frame}-short.svg"
  convert -background '#101827' "$source_svg" -alpha remove -alpha off \
    +dither -colors 128 -strip "PNG8:${frame}.png"
  convert -background '#101827' "${frame}-short.svg" -alpha remove -alpha off \
    +dither -colors 128 -strip "PNG8:${frame}-short.png"
  convert -delay 100 "${frame}.png" -delay 100 "${frame}-short.png" \
    -loop 0 -strip "${frame}.gif"
done
```

Check dimensions, two distinct GIF frames, loop and durations, pixel equality
against both input PNGs and every label; then promote only `<project>.png` and
`<project>.gif` to `wiki/showcase/<project>-placeholder.{png,gif}`. Record
source and render hashes and regeneration checks in the PR; never copy the
short-bar intermediates or logs.
