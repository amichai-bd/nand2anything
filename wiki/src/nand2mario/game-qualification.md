# Real game qualification

This is the bounded compatibility contract for six unmodified, licensed
Game Boy programs on this repository's `n2m_system`. It consumes the current
25 MHz system, direct entry at `$0100` with the LCD off, and ROM ONLY cartridge
mapping. It does not import the standalone project's RTL or its test results.

The machine-readable owner of versions, acquisition URLs, author/source,
license notices, SHA256 values and button scenarios is
[`games.json`](../../../src/nand2mario/cfg/games.json). Downloaded binaries,
notices, software-reference frames and Verilator samples stay under `workdir/`.
The fetch command verifies both the binary and its accompanying license before
use. It checks exact image length, DMG compatibility, mapper/ROM/RAM header
bytes and both cartridge checksums. A changed upstream asset fails closed.

| Program | Author | Release | Terms | Scenario purpose |
| --- | --- | --- | --- | --- |
| Max Pirate | Marcel Wehrstedt | v1.0 | MIT | Wait for intro/title; Start enters the first room; Right moves the pirate. |
| Square Fall | bjorn_nah (Bjorn) | v0.3 | MIT | Start enters the puzzle field; Right moves its cursor. |
| Unstoppable Knight | Rafagars (Rafael Garcia) | 2.2.2 | MIT | Start leaves title; Right moves the knight between lanes. |
| Libbet and the Magic Floor | Damian Yerrick (pinobatch) | v0.08 | Zlib | Wait 600 frames past the copyright card to the story/title screen; Start enters play (#453 regression: the background must be clean after the power-on VRAM clear). |
| Airaki | furrtek | gbdev/database pin | GPL-3.0-or-later | Wait 720 frames for the intro to finish before Start is read (#455). |
| GB Wordyl 0.85 (English) | bbbbbr | gbdev/database pin | GPL-3.0-only | Wait 480 frames for PRESS START; the 300-frame play window covers the post-Start load screen (#454). |

Square Fall's license text was added after its release; the separate notice
commit and digest are pinned. Knight's CGB flag is `$80` (enhanced but DMG
compatible); the independent reference must explicitly select **DMG** mode.
Max Pirate's credits name GibbonGL's GB Oracles artwork and beatscribe audio;
Knight credits an edited Twilight Drive track. Preserve upstream credits with
any later presentation; this PR does not publish their images or binaries.

Springtrail and Stackdrop were inspected at standalone main
`d35a51a83eacc871247278843b0b2dc770e587aa`: original assembly/art assets whose
reproducible source builds require that project's tooling. This bounded
qualification instead selects three existing author-release binaries from its
licensed catalog. No original-game test pattern is renamed a playable game.

## Reproduce

Use Verilator 5.052 (its bin directory first in PATH), Python and the pinned
cocotb dependency from `tools/build/requirements-dv.txt`. On the shared WSL
host, obey its standing resource gate before launching a build or simulation.

```sh
python3 src/nand2mario/tools/game_qualification.py fetch square-fall \
  --output workdir/games/square-fall
python3 src/nand2mario/tools/game_qualification.py run square-fall \
  --image workdir/games/square-fall/game.gb --output workdir/qualification-square
```

`run all --output workdir/qualification-all` acquires and runs all
pins sequentially, reusing one compiled model and retaining separate evidence
for every game. A failed game remains failed in the aggregate summary; later
games still run. Output/build paths must be fresh, so a previous result cannot
be overwritten or mistaken for a new qualification.

Run each manifest game with its own evidence output. The one registry target
`n2m_system_games` runs the selected game's scenario on the production system;
its source closure is the ordinary system target's closure. The test does not
patch the ROM, seed game state, accelerate the CPU/PPU, inject pixels, or change
product RTL. RAM begins as seed-42 nonzero garbage, just as the existing system
tests require, and the complete image is loaded through the public direct port
while reset is asserted.

At each named sample retain cumulative cycles/retirements/frame count,
button mask, recent retirements, frame shade histogram and SHA256; retain raw
row-major shade bytes and a lossless PNG. Only a completed 160x144 frame can be
sampled. An LCD-off transition can discard a partial frame, never publish it.
The finite scenario must produce three distinct nonblank samples and CPU
progress, with no CPU fault, illegal-opcode lock or unexpected STOP. Actual
JOYP reads under held Start/Right must reflect the selected active-low lines.

The independent title oracle is **PyBoy 2.7.0**, in DMG mode with shade palette
white/170/85/black, frames 351 through 440 after its built-in boot sequence and
no input. Full-frame raw shade hashes are pinned, including Max Pirate's
blinking prompt phases. No hash is learned from the RTL under test. To reproduce
in a separate environment with `pyboy==2.7.0` and Pillow installed:

```sh
timeout 30 python3 src/nand2mario/tools/game_qualification.py reference square-fall \
  --image workdir/games/square-fall/game.gb --output workdir/reference-square
```

The oracle must reproduce exactly the pinned hash set. Title equality is an
independent pixel check, not proof of every gameplay frame. Later game samples
show visible execution and input under one fixed scenario; they are not full
game rules, audio, cycle-accurate DMG, SDRAM, SOF or physical qualification.

## Hardware handoff to #356

The same three verified `game.gb` files are the hardware input set. No game is
embedded into an alternate RTL image. #356 owns device/wiring/voltage checks,
exclusive board access, current-source Quartus/SOF identity, 25 MHz timing,
programming and actual capture. Load only after verifying those prerequisites.

For each game, the future board agent records its binary digest against the
manifest, uses the existing verified UART load/readback, then follows the
manifest's button order: neutral through title, a Start press and release,
neutral through the transition, Right press and release. Nominal Game Boy
periods in simulation equal `70224 / 4194304` seconds; hardware host scheduling
is not dot-exact, so use the visible title/play observations as checkpoints and
record actual UTC input/capture spans. Max Pirate needs its four-second intro
plus a one-second delay; do not press Start while the credits remain visible.

Existing interfaces, shown here without their action-enabling `--yes`, are:

```sh
python3 src/nand2mario/tools/n2m_board.py load workdir/games/square-fall/game.gb
python3 src/nand2mario/tools/n2m_board.py joypad start --hold 0.1
python3 src/nand2mario/tools/n2m_board.py joypad right --hold 0.2
python3 src/nand2mario/tools/n2m_board.py snapshot --out workdir/board-square/title
```

The board agent supplies verified port/cable/device identifiers and explicit
physical authorization according to the [board runbook](../../tools/n2m-board/SPEC.md).
Capture title, initial play and moved play into fresh stems. Each snapshot pins
the displayed bank and pauses displayed progression during UART readout; raw
160x144 shade readbacks and reconstructed 640x480 VGA images must keep their
correct labels. Preserve receipts, frame identities, hashes and comparison
results. This manifest supplies inputs and expected observations, not board
evidence, README images or permission to copy historical standalone captures.

## Known limits and failed probes

The standalone catalog reports Wyrmhole and Rex Run polling VBlank before
enabling their LCD. This system deliberately resets with LCD off, so those
programs are not selected or claimed compatible; their direct-entry mismatch
is not fixed by changing the accepted reset contract here.

Max Pirate's intro lasts 240 frames plus a 1,000 ms delay; pressing Start
before the credits end does not enter gameplay. The scenario accounts for
that initialization time. PyBoy must be forced to DMG for Knight; automatic
CGB mode is a different pixel oracle despite the cartridge's DMG compatibility.

Libbet, Airaki and GB Wordyl pin their own title frame sets
(`reference_frames` in `games.json`, chosen to cover each scenario's title
sample) and set `reference_dmg_entry`. PyBoy 2.7.0 runs an internal boot ROM
that enters `$0100` with `A = $11` even with `cgb=False`, so a CGB-aware
cartridge such as GB Wordyl (`$0143 = $80`) took its CGB code path in the
earlier reference (the apparent "inverted palette" in #454 is the real DMG
splash, which fades to BGP `$1B`). The reference now presents the DMG value
`A = $01` at the entry point. The pinned hashes are exactly the reference set;
the RTL title sample must be a member, as for every other game.
