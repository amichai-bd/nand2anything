# Screen showcase

This showcase reserves screen-gallery space for all five FPGA project
destinations. The final gallery requires exactly one VGA
screenshot (PNG) and one GIF per project, with no SVG images. Missing assets
are labelled pending; this policy does not fabricate a fifth card's images.
[Doom's PNG/GIF entry](doom/README.md) is reconstructed from
coherent physical framebuffer readback. [Linux](nand2linux/README.md) leads with
real-time GIFs of its DE2-115 boot and donut demo, read live from VGA text memory
by the hardware bridge and checked against webcam photographs. Its earlier
DE10-Lite character/font-memory samples, webcam still and UART replay remain,
separately labelled.
[Tetris simulation stills and sampled GIF](tetris/README.md) replace the
nand2tetris gallery placeholders with labelled **emulator simulation** media;
the SVG/PNG/GIF placeholders remain documentation assets. [nand2mario simulation stills and sampled GIFs](nand2mario/README.md)
are labelled **Verilator simulation** media; separately labelled
[DE2-115 board frame-store snapshots and a webcam photograph](nand2mario/board/README.md)
are the physical evidence. Its SVG placeholder card remains a documentation asset. All SVGs remain documentation placeholders,
not captured game pixels.
The [architecture overview](../project/architecture.md) remains the owner of
project profiles and implemented checkpoints.
Each product project's page also has an "Architecture and tests"
section: an elaborated hierarchy, a level0 regression replay and a project
stats panel, generated SVGs owned by the [showcase tool](../tools/showcase/SPEC.md).
They are repository data, not screen evidence, and are outside the PNG/GIF
gallery rule.
The separately labelled [Doom webcam photograph](doom/README.md#webcam-photograph)
shows the physical monitor and board; it is not decoded framebuffer data.

## Replacement ownership

| Project | Current media | Real-screen replacement |
| --- | --- | --- |
| nand2tetris | [SVG](nand2tetris-placeholder.svg), [PNG](nand2tetris-placeholder.png), [GIF](nand2tetris-placeholder.gif) placeholders remain documentation; real media is the [emulator simulation stills and sampled GIF](tetris/README.md) | [Simulation provenance](tetris/README.md#provenance); [historical physical webcam photograph](tetris/README.md#historical-webcam-photograph); [DE2-115 webcam photograph tracked in #230](tetris/README.md#de2-115-webcam-photograph-tracked-in-230) |
| nand2mario | [SVG](nand2mario-placeholder.svg), [PNG](nand2mario-placeholder.png), [GIF](nand2mario-placeholder.gif) placeholders remain documentation; real media is the [Verilator simulation stills and sampled GIFs](nand2mario/README.md) | [DE2-115 board snapshots, webcam photograph and provenance](nand2mario/board/README.md) |
| nand2doom | [Three physical framebuffer PNGs and sampled GIF](doom/README.md), plus a separately labelled [webcam photograph](doom/README.md#webcam-photograph); [SVG](nand2doom-placeholder.svg) remains a placeholder | [Framebuffer provenance](doom/README.md#provenance), [webcam provenance](doom/webcam-provenance.json) |
| nand2linux | [DE2-115 boot and donut GIFs read live from VGA text memory](nand2linux/README.md#live-vga-text-readouts-on-the-de2-115) with two matching webcam photographs; earlier DE10-Lite character/font-memory PNG and sampled GIF, webcam still and UART replay | [DE2-115 readout manifest](nand2linux/de2-115-vga-manifest.json); [DE10-Lite capture provenance](nand2linux/linux-vga-text-provenance.json) |
| nand2fabric | No screenshot or GIF; no mesh display implemented | [Mesh architecture owner](../src/nand2fabric/README.md) must define demonstration content and assign capture work before acquisition |

Gallery placement is not evidence
that any project's display or software is ready. No device reservation,
programming, camera access, or publication permission follows from a placeholder.

## Media and captions

Complete each project with a lossless PNG screenshot
and a small GIF showing that project's actual FPGA VGA output, using at least
two distinct captured frames. Reviewed digital display-memory reconstruction
is permitted with its explicit acquisition limits; it is not a physical raster
measurement or photograph. The gallery
uses PNG/GIF only; retained SVG placeholder sources are documentation assets,
not screen evidence. Doom's physical framebuffer
requirement remains stricter than this general gallery rule.
Linux additionally publishes a distinct webcam still and UART replay. Its replay is typeset from retained physical
UART bytes, with labelled editorial cards and time compression, not sampled VGA
frames, and does not satisfy the VGA-GIF requirement. The character/font-memory
samples satisfy it.
The n2f demonstration content must be specified by its architecture owner before
capture; no synthetic mesh screen or new placeholder asset is created here.

Every real-media entry must state whether it comes from **physical hardware**,
**Verilator simulation**, or **emulator simulation**, identify the source
revision/build and acquisition method, and link to its reviewed evidence. A photograph is labeled separately
from a framebuffer readback. Document dimensions, pixel decoding/palette
handling, relevant hashes and asset licenses/notices alongside the curated
entry. Verify the still and each decoded GIF frame against retained source
pixels. Label GIFs **sampled animation**, with explicit frame durations;
do not imply real-time frame rate from intermittent captures.

Only redistributable content may be published. Do not include private machine
details, commercial game assets, or synthetic substitute pixels. Camera
capture and sharing have separate authorization boundaries.

## Source assets and generated output

The four placeholder SVGs are original documentation source, with no imported
game art, embedded bitmap, script, external resource or font dependency beyond
ordinary local font fallback. They are not generated capture evidence.

The [DevOps output policy](../bkm/bkm_devops.md#output-and-evidence) permits
these eight curated PNG/GIF placeholder derivatives alongside their SVG
sources, plus the eight explicitly named [Doom memory-readback assets](doom/README.md)
and the [Tetris emulator-simulation assets](tetris/README.md).
Doom retains its historical set and exactly the dated `2026-10-08` set of
`frame-{041,081,126}.png` and `sampled.gif`, each at most 256 KiB and together
at most 384 KiB (324,257 bytes). Both sets preserve historical README references
and fresh source attribution; this grants no general dated-media exception.
It additionally permits only the `doom/webcam-vga.png` photograph
and its provenance, under the separate authorization and limits documented there.
For Linux it permits only `nand2linux/linux-vga-camera-004.png`,
`nand2linux/nand2linux-uart-replay.gif` and the two DE2-115 webcam stills
`nand2linux/de2-115-webcam-boot.jpg` and `nand2linux/de2-115-webcam-donut.jpg`,
with sanitized provenance and the DejaVu notice. The [Linux entry](nand2linux/README.md) binds exact bytes, captions and
limits. No replay PNG/contact sheet/raw UART log is promoted by this exception.
The [capture publication contract](../tools/n2l-capture/SPEC.md#publication)
and the owning DevOps policy permit the Linux digital PNG/GIF, the DE2-115
readout GIFs, their two webcam stills, sanitized provenance and manifest, and
the applicable font source/license notices.
Raw dumps, logs and temporary renders stay under ignored `workdir/`.
The [root layout](../project/root-layout.md) records the same narrow exception.
Other actual captures need a DevOps policy change and asset notices first.
The Doom placeholder derivatives are decorative, not physical evidence.

## Reproducing placeholder formats

Each PNG is a 640x360 rendering of its same-named SVG. Each GIF loops two
640x360 placeholder frames at 1000 ms each: the accent bar alternates between
38 and 22 pixels tall. Text never changes. This is decorative **placeholder
animation**, not sampled gameplay; it must not be cited as screen evidence.
The four SVG sources are unchanged. No third-party game art is incorporated.

Render from the repository root with ImageMagick 6.9.12-98 and DejaVu Sans
(Debian/Ubuntu fonts-dejavu-core 2.37). The reduced 128-color palette is for
documentation placeholders only, not a real-framebuffer decoding rule.
Both animation frames together use at most 256 colors; verify decoded GIF
pixels against both input PNGs. Outputs must total less than 1 MiB for all
eight PNG/GIF assets. Byte-identical regeneration is required in the recorded
rendering environment; other renderer/font versions may rasterize differently.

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

Validate dimensions, two distinct GIF frames, loop/durations and pixel equality;
inspect every project's labels before promoting only the four `<project>.png`
and four `<project>.gif` outputs to their same-project
`wiki/showcase/<project>-placeholder.png` and `.gif` destinations. Retain
source/render hashes and regeneration checks in the pull-request evidence. Do not
copy the temporary short-bar SVGs/PNGs or logs into the showcase.
