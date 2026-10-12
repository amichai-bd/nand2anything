# nand2mario menu and cartridge library architecture

The original game-selection menu runs on `n2m_system` with
`CART_LIBRARY=1` (default `0` keeps the ordinary cartridge). Program and
five tile assets are unchanged from donor
`510be34b49f5bc666ad828260ed0e193546736dd`, ported under the intra-owner
permission in the [lineage](../source-lineage.md#original-menu-and-native-library-abi)
([import manifest](../../../../src/nand2mario/cfg/sw-import.json)).

## Software and catalogue

The `dmg-loader-v1` profile builds a 32 KiB image with ROM1 (the snapshot
window) forbidden; local tools reproduce the donor image byte for byte
(SHA-256 `f74293b907517ff7c702be754031c66787eae34ec535f31e7ac9fcdd62a995d1`).

The library backing is at least 1 MiB. Slots 0-15 start at `index * 32768`;
slot 16 (`$80000`) holds the menu; a 64 KiB image spans two slots, so it
starts at 0-14. The catalogue at `$88000` is 17 little-endian 32-byte
entries plus the donor's reserved tagline area, within 1 KiB:

| Bytes | Field |
| --- | --- |
| 0 | Valid: exactly 1 when occupied. |
| 1 | Profile: 1 direct, 2 loader, 3 64 KiB MBC1. |
| 2-3 | Length `[15:0]`. |
| 4-7 | CRC-32/ISO-HDLC of the image (init and final XOR all ones). |
| 8-23 | Header title bytes, verbatim. |
| 24 | Length `[23:16]`. |
| 25-31 | Reserved. |

Profiles 1 and 2 need length 32768, profile 3 65536 (all 24 bits);
catalogue validity is separate from the CRC; the engine ignores titles,
taglines and reserved bytes. The packer zeroes unused bytes and rejects
slot collisions, unknown profiles, a missing menu and wrong lengths.
`game_library.py build` packs only the pinned Springtrail and Stackdrop
builds (slots 0/1) and the menu; tests also use synthetic direct/MBC1
images and the source-built `exit-demo`.

```sh
python3 src/nand2mario/tools/sw_games.py build menu --output workdir/menu
python3 src/nand2mario/tools/game_library.py build --output workdir/library
python3 src/nand2mario/tools/game_library.py run --output workdir/menu-scenario
python3 src/nand2mario/tools/game_library.py run --backing sdram --output workdir/menu-sdram
```

`cart_loader.py` uploads `library.bin` to the library backing (HOLD,
WRITE/readback, RELEASE); the system then boots slot 16. No new host packet
exists.

## Boot splash

The menu draws its donor splash and 17 animation phases before the list;
the independent reference renders them from the original tile assets.

## CPU-visible ABI

| Access | Behavior |
| --- | --- |
| Write `$2000-$3FFF` (profile 2) | Select bank `data & 63` and copy its 16 KiB into the active upper half; `$4000-$7FFF` reads `$FF` during the copy, then a snapshot (later source changes invisible until another bank write). The low half is the fixed menu. |
| Write `$6000-$7FFF` | Select index 0-16; 17-255 inert. |
| Other ROM writes | Ignored. A busy engine ignores bank and select writes. |
| Read `$A000` | `[7]` copy/check/reset busy; `[6]` snapshot ready; `[5]` backing initialized and not host-held; rest 0. |
| Read `$A001` | Window bank, six bits zero-extended. |
| Read `$A002` | Result: 0 none, 1 OK, 2 invalid metadata/slot, 3 CRC mismatch, 4 backing not ready. |
| Read `$A003` | Last accepted index, initially `$FF`. |
| Other cartridge RAM | `$FF`; writes ignored. |

NOT_READY is unreachable here (an uninitialized backing holds the console
in reset). Window completion leaves the result. Invalid metadata keeps
image, window and readiness and records the refused index and result.

A valid selection invalidates the active image, holds the console reset,
copies the whole image into a private 64 KiB active store and checks the CRC
over the copied bytes in ascending order. A match publishes the profile and
OK, then holds reset at least 8192 more clocks (a full VRAM sweep) before
direct-entry execution; a mismatch keeps reset, invalid profile and CRC
mismatch until host recovery. Direct and MBC1 profiles use the existing
mapper on the active store; profile 3 is the donor's 64 KiB no-RAM image,
with metadata setting the mapper's header observations without changing
image bytes. In a game, `$10` written to `$6000-$7FFF` requests slot 16
(keeping the last index; other writes keep their mapper meaning), so the
returned menu skips the splash.

## Native integration and timing

[`n2m_library`](../../../../src/nand2mario/rtl/cartridge/n2m_library.sv)
is a native byte-port rewrite of the menu-required contract reusing the
[cartridge](../cartridge/HAS.md#optional-cartridge-library) mapper and an
inferred active store; the library sits in the on-chip or SDRAM backing.

- System reset and host HOLD invalidate the active image. HOLD stops new source reads, drains an accepted response and never lets a late byte join a later transfer; RELEASE starts a fresh catalogue/CRC check of slot 16; HOLD stays effective through every copy and reset. System reset cancels engine and backing transactions together.
- Transitions hold the console in reset while copying (unlike the donor's pause/resume), so no unverified image executes, and peripherals and VRAM restart through the existing sweep.
- 25 MHz; each byte pays the backing's ready/response latency plus engine sequencing: two clocks per byte on-chip, plus SDRAM read and refresh latency. The donor's 40,000/80,000/120,000-clock bounds are **not** claimed. A nonresponsive backing cannot release an unverified image.
- Not implemented: flash-library boot, KEY1 long-hold return, taglines, host LIBRARY_CONTROL commands, foreign UART framing; HOLD/reload/RELEASE recovers a CRC failure.

The [DE2-115 library profile](../fpga/HAS.md#menu-library-profile) enables it
on the board; ordinary-board captures do not qualify the menu image.

## Verification

| Target | Checks |
| --- | --- |
| `n2m_library` (`level1`) | Independent byte-port test: seeded ready/response stalls, exact copy order, snapshot isolation, busy masking, range/metadata/CRC negatives, direct/MBC1 selection, game exit, interrupted host recovery. |
| `n2m_system_menu` (`level2`) | Unchanged menu on the enabled system; source pixels against the independent layout/font reference: splash and phase change, navigation and refusal, the direct game's bar frame and return, MBC1 bank-2 return. |
| `n2m_system_menu_sdram` (`level2`) | Same oracle on the real SDRAM backing and timing-checking model. The frame wait adds the SDRAM plus byte-copy bound (114688 bytes x 16 clocks x 40 ns = 73.40032 ms) to the five-frame budget; a separate maximum-copy plus reset-dwell watchdog tells a stalled backing from a missing frame (both unit-asserted). UART HOLD/WRITE/readback/RELEASE fills every reached byte; unselected slots stay garbage; nothing is deposited into the model or active store. |
| Reference unit tests | Font lineage, glyphs/CGB titles, layout, splash and phase rules, catalogue bytes, negative pixel checks (the donor's design-preview comparison is omitted, that tool is not imported). |
| Library profile tests | Canonical pins, clocks and closure; altered profiles, malformed receipts, missing or wrong active RAM and missing DAC paths/clocks rejected before a mocked programmer call. |

Run `level2` with `regress.py run --area mario --level level2`; source
ordering is enforced by target unit tests ([system](../system/DV.md#menulibrary-and-games)).

## Files

| Path | Role |
| --- | --- |
| [`rtl/cartridge/n2m_library.sv`](../../../../src/nand2mario/rtl/cartridge/n2m_library.sv), `n2m_library_pkg.sv` | Engine and ABI package |
| [`sw/games/menu/`](../../../../src/nand2mario/sw/games/menu/) | Menu sources |
| [`dv/menu/`](../../../../src/nand2mario/dv/menu/) | Reference and fixture |
| `tools/sw_games.py`, `tools/game_library.py` | Build and scenario commands |
