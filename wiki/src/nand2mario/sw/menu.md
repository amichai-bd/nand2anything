# Menu and cartridge library

The original game-selection menu runs on the native `n2m_system` with
`CART_LIBRARY=1`. The default (`0`) retains the ordinary cartridge path.
The program and its five linked tile assets are unchanged from owner-authored
nand2mario commit `510be34b49f5bc666ad828260ed0e193546736dd`. The
[import manifest](../../../../src/nand2mario/cfg/sw-import.json) records source
hashes and the exact adaptation of each imported file. The donor has no
repository-wide license grant; the intra-owner permission recorded in
[#418](https://github.com/amichai-bd/nand2anything/issues/418) and its explicit
[#495](https://github.com/amichai-bd/nand2anything/issues/495) follow-up authorize
this port. No third-party PPU, commercial game, font or asset is imported.

## Software and catalogue

The `dmg-loader-v1` software profile produces a 32 KiB image whose ROM1
placement is forbidden: `$4000–$7FFF` is the runtime snapshot window. The
local assembler, linker, asset encoder and packager reproduce the donor image
byte for byte. The menu's recorded SHA-256 is
`f74293b907517ff7c702be754031c66787eae34ec535f31e7ac9fcdd62a995d1`.
The linker rejects ROM1 sections before writing output. It does not patch the
menu's instructions, constants, glyphs or timing loops.

The complete library backing is at least 1 MiB. Slots 0–15 each begin at
`index * 32768`; slot 16 (`$80000`) holds the menu. A 64 KiB image occupies two
adjacent game slots, so it can start only at indices 0–14. The catalogue starts
at `$88000`: 17 entries of 32 bytes followed by the donor's reserved tagline
area, all within a 1 KiB region. Each entry is little-endian:

- Byte 0: valid, exactly 1 for an occupied slot
- Byte 1: profile, 1 direct, 2 loader, 3 64 KiB MBC1
- Bytes 2–3: image length bits 15:0
- Bytes 4–7: CRC-32/ISO-HDLC of the complete image, initial/final XOR all ones
- Bytes 8–23: the image header's 16 title bytes, verbatim
- Byte 24: image length bits 23:16
- Bytes 25–31: reserved

Profiles 1 and 2 require length 32768; profile 3 requires 65536. The length
check uses all 24 bits. Catalogue validity is separate from the image CRC.
The engine does not interpret titles, taglines or reserved bytes. The menu
interprets title bytes using its original glyph/CGB-flag rules. The native
packer writes unused slots and reserved bytes as zero and rejects slot
collisions, unknown profiles, missing loader menu, and incorrect lengths.

`game_library.py build` includes only the already authorized original
Springtrail and Stackdrop builds in slots 0/1 and the menu in slot 16. Each
image must match its pinned build hash. It neither searches for nor includes
private/commercial ROMs. The test fixture separately uses the owner's original
synthetic direct/MBC1 images and the source-built `exit-demo`; those are
verification programs, not claims that the shipped games implement an exit
button.

```sh
python3 src/nand2mario/tools/sw_games.py build menu --output workdir/menu
python3 src/nand2mario/tools/game_library.py build --output workdir/library
python3 src/nand2mario/tools/game_library.py run --output workdir/menu-scenario
python3 src/nand2mario/tools/game_library.py run --backing sdram --output workdir/menu-sdram
```

The two scenarios are the regression entries `registry:n2m_system_menu:test`
and `registry:n2m_system_menu_sdram:test`. Each takes several minutes, so both
sit in mario `level2` (`regress.py run --area mario --level level2`); the
engine-only `registry:n2m_library:test` is in `level1`.

All output remains in `workdir`. The existing UART `cart_loader.py` can upload
`library.bin` with HOLD, WRITE/readback and RELEASE. It addresses the library
backing, not the active cartridge. The enabled consumer boots slot 16 after
release. No new host packet or donor host-register namespace is introduced.

## Boot splash

The unchanged menu draws its donor splash and 17 animation phases before the
game list. The independent reference renders the original linked tile assets;
the system scenario checks the complete 160 × 144 pixel raster for every sampled
phase, navigation, refused empty selection, switch, and return to the menu.

## CPU-visible ABI

In loader profile 2, the low ROM half is the fixed active menu. A write to
`$2000–$3FFF` selects bank `data & 63` and copies its 16 KiB into the active
ROM upper half. Reads of `$4000–$7FFF` return `$FF` during that copy. Once
complete, the window is a snapshot: subsequent host-source changes are not
visible until another bank write. A busy engine ignores new bank/select
writes. Other ROM writes are ignored.

A write to `$6000–$7FFF` selects an index 0–16. Values 17–255 are inert. The
four read-only status bytes are:

- `$A000`: bit 7 copy/check/reset busy; bit 6 snapshot ready; bit 5 backing
  initialized and not host-held; remaining bits zero
- `$A001`: six-bit window bank, zero extended
- `$A002`: result 0 none, 1 OK, 2 invalid metadata/slot, 3 CRC mismatch,
  4 backing not ready
- `$A003`: last accepted selection index, initially `$FF`

Other cartridge RAM reads return `$FF`; writes are ignored. The NOT_READY result retains its donor encoding, but is generally unreachable
from the CPU here: uninitialized backing holds the entire console in reset.
Window fill completion does not change the result. Invalid metadata leaves the existing
image, window and its readiness intact, and records the refused index/result.
This lets the menu display an error and accept another choice without reset.

A valid selection invalidates the active image, holds the console reset,
copies the entire image to a private 64 KiB active cartridge store, and
checks CRC over the exact copied bytes in ascending order. A matching CRC
publishes the catalogue profile and result OK. The core stays reset for at
least 8192 more system clocks, covering a complete VRAM initialization sweep,
then begins normal direct-entry execution. A mismatch keeps the core reset,
profile invalid and result CRC mismatch until explicit host recovery.

The direct and MBC1 profiles use the existing cartridge mapper against the
active store. Profile 3 supports the donor's 64 KiB, no-cartridge-RAM image;
profile metadata sets mapper header observations without changing the actual
image bytes. A write of `$10` to `$6000–$7FFF` in a game requests slot 16,
retaining the last selected index. Other writes retain the ordinary mapper
meaning. The returned menu therefore skips the first-boot splash.

## Native integration and timing

[n2m_library](../../../../src/nand2mario/rtl/cartridge/n2m_library.sv) is a
native byte-port implementation of the donor's menu-required contract, not a
copy of its line-based SDRAM/UART engine. It reuses the existing cartridge
mapper and inferred dual-port active store. The whole-library backing uses
the existing on-chip or SDRAM implementation; the CPU reads the independent
active store while a snapshot bank is copied.

The system reset and host HOLD invalidate the active image. HOLD prevents new
source reads, drains any already accepted response and never lets that late
byte become a byte of a later transfer. RELEASE begins a fresh catalogue/CRC
check of slot 16. Host HOLD remains effective through every copy and reset.
System reset cancels both the engine and backing transactions together. The
old cartridge path is untouched when the library option is disabled.

Unlike the donor pause/resume protocol, native image transitions hold the
console in reset while copying; no unverified image may execute. This also
restarts peripheral state and clears VRAM using the existing reset sweep.

All logic uses 25 MHz. Each source byte incurs the existing backing's
ready/response latency, plus engine request/response sequencing. This is
slower than the donor's line/burst copier: its 40,000/80,000/120,000-clock bounds
are **not** claimed. With an on-chip one-edge response a copy takes two
clocks per byte; the SDRAM byte backing adds its documented read and refresh
latency. Tests bound complete operations and inject additional response/ready
stalls. A nonresponsive backing cannot release an unverified image.

This bounded port does not implement the donor's flash-library boot image,
KEY1 long-hold return, taglines, host LIBRARY_CONTROL/status register commands,
or foreign UART framing. These are outside the menu's CPU-required ABI. The
existing native host HOLD/reload/RELEASE path recovers CRC failure and returns
to the menu without relying on a physical button.

## Enabled board consumer

The maintained [DE2-115 profile](../fpga/DE2-115.md#menu-library-profile)
selects this engine explicitly with `--board de2_115 --library`, using the
existing wrapper and SDRAM transport delivered by
[#396 / PR #397](https://github.com/amichai-bd/nand2anything/pull/397).
The separate `n2m_de2_115_library` project sets `CART_LIBRARY=1`; the ordinary
board profile leaves the wrapper's default `0`. Pins, clocks, SDRAM/DAC
constraints and source selection are inherited from the canonical board
profile. Its extra 64 KiB active store must pass the fitted RAM gate.

The enabled system/SDRAM scenario below exercises the same library and
backing configuration. Full native synthesis separately qualifies the board
wrapper, Intel memories/PLL/JTAG, all pins, and all-corner timing. Existing
ordinary-board physical captures do not qualify the menu-enabled image;
simulation and fit are not physical-board evidence.

## Verification

- `n2m_library`: independent byte-port test, seeded ready/response stalls,
  exact copy ordering, snapshot isolation, busy masking, range/metadata/CRC
  negatives, direct/MBC1 selection, game exit, and interrupted host recovery
- `n2m_system_menu`: unchanged source-built menu on the enabled real system;
  source pixels checked against the independent ported layout/font reference,
  splash and automatic phase change, controlled navigation/refusal, the
  source-built direct game's bar frame and return, MBC1 bank-2 return
- `n2m_system_menu_sdram`: the identical pixel oracle and complete scenario on
  the enabled system's real SDRAM backing/controller and owned timing-checking
  device model. Its frame wait adds the documented SDRAM ready/response plus
  engine byte-copy bound (114688 bytes × 16 clocks × 40 ns = 73.40032 ms)
  to the same five-frame software budget. A separate maximum-image-copy plus
  reset-dwell watchdog distinguishes a stalled backing from a missing frame.
  Both calculations have unit assertions; exact pixel/order/reset-count checks
  are identical. Public UART HOLD/WRITE/readback/RELEASE populates every byte
  reached by the menu and its selected images; unselected slots remain seeded
  garbage. The source is never deposited into the model or active store.
- Menu reference unit tests preserve font lineage, glyphs/CGB titles, complete
  layout, splash and phase rules, catalogue bytes and negative pixel checking;
  only the donor's design-preview renderer comparison is omitted because that
  non-runtime design tool is not imported
- Existing n2m level0/level1 and ordinary cartridge/system consumers remain
  compatibility gates
- The maintained library profile tests require canonical pins, clocks and
  source closure; opposite/altered profiles, malformed receipts, missing or
  wrong active RAM, and missing DAC paths/clocks are rejected before a mocked
  programmer invocation. The enabled DE2 fit uses the complete inherited
  report gate and extra active-store RAM geometry requirement
