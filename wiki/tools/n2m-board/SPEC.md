# nand2mario board tools

Standard-library commands for the nand2mario board host flow, serving the
[FPGA HAS](../../src/nand2mario/fpga/HAS.md):
[`n2m_quartus.py`](../../../src/nand2mario/tools/n2m_quartus.py) builds and
gates the image; [`n2m_board.py`](../../../src/nand2mario/tools/n2m_board.py)
compiles, programs, loads, snapshots and sends joypad input;
[`frame_snapshot.py`](../../../src/nand2mario/tools/frame_snapshot.py)
captures and decodes [frame snapshots](#frame-snapshot). Programming and every
`--yes` device action are physical and need owner authorization.

## Board selection

Every command takes `--board de10_lite|de2_115` (default DE10-Lite); both UART
profiles use 115200 baud. The DE2 [electrical profile](../../src/nand2mario/fpga/HAS.md#de2-115-profile)
owns wiring and SDRAM/DAC timing. `--library` (only with `de2_115`, on
`n2m_quartus.py`, `compile` and `program`) selects the
[menu library profile](../../src/nand2mario/fpga/HAS.md#menu-library-profile):
`CART_LIBRARY=1` plus the active-store RAM gate, project `n2m_de2_115_library`.
It is never inferred from an image; without it the library path is disabled.
The complete resolved configuration (inherited pins, clocks, constraints) is
the package identity: `--config` may only name an exact copy of it, and the
library fragment alone is not a configuration.

## Quartus build

```text
python3 src/nand2mario/tools/n2m_quartus.py --plan
python3 src/nand2mario/tools/n2m_quartus.py [--quartus /path/to/quartus_sh]
python3 src/nand2mario/tools/n2m_quartus.py --verify-only
```

The manifest [`n2m_quartus.json`](../../../src/nand2mario/cfg/n2m_quartus.json)
holds exactly: project, top, family, device, `clock_hz` (must be 25,000,000),
`timeout_seconds`, `timing_corners`, `parameters`, reference port, clock
module, JTAG hub hierarchy and its 21 reviewed unused outputs,
`ram_requirements`, `reviewed_warnings`, headers, sources, settings fragment,
SDC, per-pin I/O standards, pins. Any other key, another clock, duplicate or
malformed pins, escaping or missing sources, malformed parameters or
nonpositive timeouts are rejected.

| Mode | Behavior |
| --- | --- |
| `--plan` | Validates; prints device, parameters, source and pin counts, timeout, output; discovers and writes nothing. |
| build | Exclusive `workdir/quartus/n2m_de10_lite.lock`; deletes the previous project; stages sources at their repository paths with SHA-256 in `inputs.json`; writes the QSF (`SYNTHESIS=1`, fragment, SDC, sources, `set_parameter` per parameter, pins, standards); runs `quartus_sh --flow compile` then a `quartus_sta` audit (unconstrained, `check_timing`, ignored constraints, top setup/hold paths, clocks, per-corner Fmax), each in its own process group bounded by `timeout_seconds` (a recommendation: rerun larger when a progressing run expires). |
| `--verify-only` | Reruns the report gate on an existing build. |

Tools: `--quartus`, `QUARTUS_SH`, then `quartus_sh` on PATH, siblings from its
directory; `TBB_MALLOC_DISABLE_REPLACEMENT=1` for Quartus processes only. The
gate's acceptance is the [FPGA HAS](../../src/nand2mario/fpga/HAS.md#timing-and-report-gate).
On success `evidence.json` records resources, the RAM table, every corner's
slack per check and clock, Fmax, clocks, `check_timing` counts, connectivity
rows and warnings; the command prints LEs, M9Ks and minimum slack. Any failed
check exits 1 with the reason. Outputs stay below
`workdir/quartus/n2m_<board>/`.

### Image identity

A qualified compile requires committed source and writes a four-file package
beside the SOF; keep all four together in the handoff directory.

| File | Contract |
| --- | --- |
| `name.sof` | Default `workdir/quartus/n2m_<board>/output_files/n2m_<board>.sof` (`_library` appended to both names when selected). |
| `name.json` | Receipt with exactly `schema` (`n2m-sof/1`), `project`, `device`, `source_sha` (40 lowercase hex), `quartus_version` (nonblank), `sha256`, `inputs_sha256`, `evidence_sha256` (64 lowercase hex). |
| `name.inputs.json` | Exactly `config` (equal to the maintained selected-board profile) and `sha256` covering every staged source, header, settings and constraints file once. |
| `name.evidence.json` | `n2m-fit-evidence/1` for the project/device: report-gate results, zero ignored and unconstrained-path counts, each timing row's TNS. Requires complete all-corner check/clock coverage, finite nonnegative margins and zero TNS, consistent minimum/worst margins, ≥ 25 MHz restricted Fmax, resource and RAM accounting, exact forwarded-clock relationships, all required SDRAM/DAC paths, reviewed warnings and connectivity. The report gate validates the same before writing. |

`program` validates the board and all three hashes before the programmer; a
missing, malformed, symlinked, incomplete or mismatched file is refused, also
on a dry run when a receipt exists. Run from the reviewed profile checkout.
These are structural and semantic checks, not authentication, proof a fit was
run, review approval or wiring authorization; an inert plan may name a
not-yet-built image.

## Operator commands

```text
python3 src/nand2mario/tools/n2m_board.py compile [--plan] [--quartus PATH]
python3 src/nand2mario/tools/n2m_board.py program [--sof PATH] [--cable NAME] [--quartus-bin DIR] [--yes]
python3 src/nand2mario/tools/n2m_board.py load IMAGE [--port DEVICE] [--baud 115200] [--dump PATH] [--no-verify] [--yes]
python3 src/nand2mario/tools/n2m_board.py snapshot [--port DEVICE] [--baud 115200] [--out PATH] [--plan-file PATH] [--yes]
python3 src/nand2mario/tools/n2m_board.py joypad BUTTON... [--mode tap|press|release] [--hold S] \
    [--cable NAME --device NAME] [--yes]
```

| Command | Without `--yes` | With `--yes` |
| --- | --- | --- |
| `compile` | Quartus build above (`--plan` plans only). | — |
| `program` | Prints JSON: SOF (must be below `workdir/`), whether it exists, the exact `quartus_pgm -c CABLE -m jtag -o p;SOF@1` SRAM command. | Requires `--cable` and an existing SOF; runs within `--seconds` (default 120); exit is the programmer's. |
| `load` | Through `cart_loader.py`, the dump transport writes request frames to `--dump` (default `workdir/n2m_board/load_frames.bin`), fabricates responses, opens no port, omits readback. | Requires the exact `--port` of the 3.3 V USB-UART on Arduino D0/D1; HOLD, every 256-byte WRITE, readback of every chunk (unless `--no-verify`), RELEASE at `--baud` (115200). The board must be programmed; every program or KEY0 reset needs a fresh load. |
| `snapshot` | Writes the capture request frames to `--plan-file` (default `workdir/n2m_board/snapshot_frames.bin`), prints the plan. | Requires `--port`; `frame_snapshot.py capture` into `--out` (default `workdir/n2m_board/snapshot`); a program must be loaded and running. |
| `joypad` | Buttons `right left up down a b select start` (any case) map through the shared JTAG translation to arrows, X, Z, Space, Enter. Prints each step's Set-2 bytes in batches of at most four. | Requires `--cable` and `--device` (validated by the shared `settings`; an explicit device's trailing IDCODE must match the board, DE2 `020F70DD`, DE10 `031050DD`, documented Quartus aliases allowed); one transport and session deliver every step within `--seconds` (default 20), then close. |

`tap` (default) makes every button in order, holds `--hold` (default 0.1 s)
and breaks in reverse; `press` and `release` send one half. Exit: 0 success;
1 programmer failure, JTAG transfer error, expired bound or unconfirmed close
(no replay; button state may be uncertain), or failed load or snapshot with
the loader's error; 2 refusal before any device effect (unknown button,
missing cable/device/SOF/port/image, SOF or dump outside `workdir/`).

```sh
python3 src/nand2mario/tools/n2m_board.py compile --board de2_115 --library --plan
python3 src/nand2mario/tools/n2m_board.py program --board de2_115
python3 src/nand2mario/tools/n2m_board.py joypad --board de2_115 start
```

## Frame snapshot

```text
python3 src/nand2mario/tools/frame_snapshot.py plan [--out PATH]
python3 src/nand2mario/tools/frame_snapshot.py capture --port DEVICE [--baud 115200] [--out PATH] [--deadline S]
python3 src/nand2mario/tools/frame_snapshot.py decode DUMP [--manifest JSON] [--png PATH] [--vga-png PATH]
python3 src/nand2mario/tools/frame_snapshot.py gif DUMP... --durations-ms MS... --out PATH [--vga] [--manifests JSON...]
```

The record, identity and pin semantics are the
[display HAS](../../src/nand2mario/display/HAS.md#frame-snapshot); the
commands the [uart HAS](../../src/nand2mario/uart/HAS.md#frame-snapshot).
Standard library only (pyserial for `capture`); every output below
`workdir/`, never committed
([output policy](../../bkm/bkm_devops.md#output-and-evidence)).

| Command | Contract |
| --- | --- |
| `plan` | Prints SNAP_RELEASE, SNAP_PIN, 23 SNAP_READ chunks of the 5,768-byte record, the header again, SNAP_RELEASE; `--out` writes the request frames; opens nothing. |
| `capture` | Opens `--port` 8-N-1 (115200) and runs the sequence through `cart_loader.Session` within `--deadline` (default 30 s, a recommendation). Port read/write timeouts 1 s; the deadline is checked before every attempt and caps each read and write to the time left (at least 50 ms), so a blocked write times out. Writes `<out>.bin` and `<out>.json` (below). Retries are the session's bounded idempotent ones. NO_FRAME or NOT_PINNED, a malformed header, a final header differing from the first, a transport error, write timeout or deadline fails without re-pinning or writing a record (interrupts re-raised). On every failure one SNAP_RELEASE is attempted with a 0.5 s bound outside the deadline, and the error says whether the pin was released (the next capture's leading release clears it). Cleanup never raises: failing timeout setters on a disconnected adapter do not skip the release or replace the error; they are appended. |
| `decode` | Validates exactly 5,768 bytes, magic and version, bank 0..2, frame ID ≥ 1, and with `--manifest` its schema, length, SHA-256, frame ID and bank. Writes a raw 160x144 RGB PNG (`--png`) and optionally a 640x480 reconstruction (`--vga-png`): 3x scaling, window at (80, 24), black border, shades 0..3 as grey `$FF`, `$AA`, `$55`, `$00`. Prints frame ID, bank, on-screen flag, SHA-256, shade histogram. |
| `gif` | Validated records in strictly increasing frame-ID order into one looping GIF (raw, or 640x480 with `--vga`), one duration per frame (10..60,000 ms, multiples of 10), a comment stating sampled snapshots and editorial durations, and one note per frame. `--manifests` (one per record, checked against it) supplies the closing status; the result lists `on_screen` and `on_screen_at_end` (null when unknown). |

Manifest: schema `n2m-frame-snapshot/1`, `kind` naming a raw 160x144
frame-store readback over the UART loader, record length and SHA-256, frame
ID, bank, format version, `on_screen_at_pin` and `on_screen_at_end` (first
and closing header flags), port, baud, UTC start and end, elapsed seconds.

PNG `tEXt` Title, Description and Source name the frame ID and bank and say
the image is decoded from a frame-store readback (the reconstruction "not an
electrical raster capture"). The Description, and each GIF note, states one
of: off screen (flag low, or `on_screen_at_end` false: the last frame before
an LCD-off blank); on screen and frozen while read (flag high and
`on_screen_at_end` true); on screen when pinned, rest unknown (no manifest or
no closing status). A manifest claiming on screen at the end for a record off
screen at the pin is rejected (only a swap revalidates the display, and none
happens while pinned).

Captions: every pin freezes the visible VGA picture on the pinned frame for
the read (about 0.55 s at 115200 baud) while the game runs and its frames are
dropped; frame-ID gaps count frames produced between captures. A series is a
sampled, paused view: captions state frame IDs and sampling, never a rate.

Exit: 0 success; 1 failed capture or invalid record or manifest; 2 refusal
before any device effect (output outside `workdir/`, missing pyserial, bad
arguments).

## Tests

| Test | Coverage |
| --- | --- |
| [`test_n2m_board.py`](../../../src/nand2mario/tools/tests/test_n2m_board.py) | Manifest validation and structure, staging, confinement, dry runs and refusals, snapshot plan ([FPGA DV](../../src/nand2mario/fpga/DV.md#structural-and-tool-checks)). |
| [`test_frame_snapshot.py`](../../../src/nand2mario/tools/tests/test_frame_snapshot.py) | Record codec; decoder validation (truncated, padded, corrupted magic, version, bank, ID, manifest hash and identity); palette and reconstruction against an independent pixel oracle; PNG and GIF structure; capture against a fake loader (success, NO_FRAME, lost pin, changed identity, deadline, release on every failure: final status, transport OSError, interrupt, unconfirmed release, failing timeout setters); I/O bounds (a mock port whose blocked write raises only with a finite timeout, per-attempt bounds following the deadline, `open_serial` setting both); three-state labels (no manifest, no closing status, false, true, impossible); confinement. |
| RTL | [Board smoke](../../src/nand2mario/fpga/DV.md#board-smoke-n2m_de10_lite) (joypad), [system snapshot test](../../src/nand2mario/system/DV.md#n2m_system-frame-snapshot). |
