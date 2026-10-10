# nand2mario on the DE2-115: board captures

**Label: BOARD.** These come from a physical Terasic DE2-115 (EP4CE115F29C7,
JTAG IDCODE `0x020F70DD`) on 2026-10-10. The board ran the receipt-bound SOF
`e709dc42769bb3303d01fca6c746fdf4948c01be93afa0dfbfd7acb0eca601e4`, built
at 25 MHz from source commit `132ea2b93bc38809c6123a0c28fda82ce38a397b` (the
[#397](https://github.com/amichai-bd/nand2anything/pull/397) DE2-115 profile;
all corners met). They are not the Verilator
[simulation media](../README.md) and do not replace it.

The GIF frames are **frame-store snapshots**: the displayed 160x144 frame,
pinned and read back over the UART loader with `n2m_board.py snapshot`
([record format](../../../src/nand2mario/display/HAS.md)). They are the exact
shades the board was showing, not an electrical VGA capture. The picture
freezes for about 0.6 s while each frame is read. Each GIF holds four
snapshots at 1000 ms each; that timing is editorial, not a measured frame
rate. The photograph is an unchanged 1280x720 still from the DV20 USB board
webcam, taken right after the matching snapshot.

Each game was loaded over the UART with full readback verification and
played with the Virtual JTAG keyboard: snapshot the title, tap Start, snapshot,
hold Right for about 2 s, snapshot, release, tap A, snapshot.

| Max Pirate | Square Fall | Unstoppable Knight |
| --- | --- | --- |
| ![Max Pirate on the DE2-115: credits, play room, the pirate walks right](max-pirate.gif) | ![Square Fall on the DE2-115: title, board, cursor moves, A clears a chain](square-fall.gif) | ![Unstoppable Knight on the DE2-115: title, running, then game over](unstoppable-knight.gif) |

| Stackdrop | Springtrail |
| --- | --- |
| ![Stackdrop on the DE2-115: title, falling piece, piece lands, state changes](stackdrop.gif) | ![Springtrail on the DE2-115: title, play, the level scrolls, retry after a fall](springtrail.gif) |

![Webcam photograph of the DE2-115 and its VGA monitor running Square Fall](webcam-square-fall.jpg)

## Results

| Game | Result | Seen on the board |
| --- | --- | --- |
| Max Pirate | PASS | Credits screen, then the play room; Right walks the pirate to the right wall. |
| Square Fall | PASS | Title, then the board; Right moves the cursor; A clears a chain (CHAIN 07, score 7, moves 10 to 09). |
| Unstoppable Knight | PASS | Title, then the auto-running knight collecting coins; holding Right steers into obstacles, hearts drop one by one, then GAME OVER. A second run with a short tap behaved the same, so this is the game, not a fault. |
| Stackdrop | PASS | Title, then a falling piece; it lands while Right is held; A brings the next piece and STATE P0 to P1. |
| Springtrail | PASS | Title, then play with the timer counting down (400 to 386); Right scrolls the level; the courier falls into a pit and RETRY shows. |

The webcam shows the same screen as each snapshot (the camera washes the
lightest grey toward white).

## Credits and licences

The ROMs are not redistributed here. The three homebrew images match the
pins in nand2mario's `tools/n2m/dependencies.json`; their credits and licences
are listed on the [simulation page](../README.md#credits-and-licences).
Stackdrop and Springtrail are original nand2mario games built from
[`src/nand2mario/cfg/sw-games.json`](../../../../src/nand2mario/cfg/sw-games.json).

## Provenance and checks

[provenance.json](provenance.json) records the board, image, receipt hashes,
tools, input sequence, and for every frame its ID, bank, on-screen flags, UTC
read window and raw record SHA-256, plus each GIF's and the photograph's
SHA-256. Every GIF frame was compared with its raw record, decoded
independently of the GIF tool, and matched exactly. Raw records, logs and
other webcam stills stay in ignored `workdir/` output.

To reproduce on a programmed board, from the issue worktree:

```sh
python3 src/nand2mario/tools/n2m_board.py load --board de2_115 --port <tty> --yes <rom>
python3 src/nand2mario/tools/n2m_board.py snapshot --board de2_115 --port <tty> --out workdir/<game>/<step> --yes
python3 src/nand2mario/tools/n2m_board.py joypad --board de2_115 --cable '<cable>' --device '<device>' --yes start
python3 src/nand2mario/tools/frame_snapshot.py gif --durations-ms 1000 1000 1000 1000 \
  --manifests workdir/<game>/{title,play,right,after-a}.json \
  --out workdir/<game>.gif -- workdir/<game>/{title,play,right,after-a}.bin
```
