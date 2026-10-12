# nand2mario board tools specification

Two standard-library commands own the nand2mario board host flow:
[`n2m_quartus.py`](../../../src/nand2mario/tools/n2m_quartus.py) builds and
gates the image, and [`n2m_board.py`](../../../src/nand2mario/tools/n2m_board.py)
is the operator surface for compile, program and joypad input. The board
contract they serve is the [FPGA HAS](../../src/nand2mario/fpga/HAS.md).
The UART image loader joins this surface with the SDRAM configuration, and
[`frame_snapshot.py`](../../../src/nand2mario/tools/frame_snapshot.py)
captures and decodes [frame snapshots](#frame-snapshot).

## Quartus build

```text
python3 src/nand2mario/tools/n2m_quartus.py --plan
python3 src/nand2mario/tools/n2m_quartus.py [--quartus /path/to/quartus_sh]
python3 src/nand2mario/tools/n2m_quartus.py --verify-only
```

The manifest [`n2m_quartus.json`](../../../src/nand2mario/cfg/n2m_quartus.json)
holds exactly these keys: project, top, family, device, `clock_hz` (must be
25,000,000), `timeout_seconds`, `timing_corners`, top-level `parameters`,
reference port, clock module, the JTAG hub hierarchy and its 21 reviewed
unused outputs, `ram_requirements`, `reviewed_warnings`, headers, sources,
settings fragment, SDC, per-pin I/O standards and pins. Loading rejects any
other key, a clock other than 25 MHz, duplicate or malformed pins, escaping
or missing sources, malformed parameters and nonpositive timeouts.

`--plan` validates and prints the device, parameters, source and pin counts,
timeout and output, without discovering tools or writing files. A build
takes an exclusive `workdir/quartus/n2m_de10_lite.lock`, deletes the previous
project directory, stages every source at its repository path with its
SHA-256 in `inputs.json`, writes the QSF (`SYNTHESIS=1`, the fragment, the
SDC, sources, `set_parameter` per manifest parameter, pins and standards),
runs `quartus_sh --flow compile` and then a `quartus_sta` audit, each in its
own process group bounded by `timeout_seconds` (a recommendation: rerun
with a larger value when a progressing run expires). The audit writes
unconstrained, `check_timing`, ignored-constraint, top setup/hold path,
clock and per-corner Fmax reports. `--verify-only` reruns only the report
gate on an existing build. Tool precedence is `--quartus`, `QUARTUS_SH`,
then `quartus_sh` on PATH; the other executables come from its directory.
`TBB_MALLOC_DISABLE_REPLACEMENT=1` is set for the Quartus processes only.

The gate's acceptance is owned by the
[FPGA MAS](../../src/nand2mario/fpga/HAS.md#timing-and-report-gate). On
success `evidence.json` records resources and the RAM table, every corner's
slack per check and clock, Fmax, clocks, `check_timing` counts, connectivity
rows and the warning set; the command prints LEs, M9Ks and the minimum
slack. Any failed check exits 1 with the reason. Databases, reports and the
SOF stay below `workdir/quartus/n2m_de10_lite/` and are never committed.

## Operator commands

```text
python3 src/nand2mario/tools/n2m_board.py compile [--plan] [--quartus PATH]
python3 src/nand2mario/tools/n2m_board.py program [--sof PATH] [--cable NAME] [--quartus-bin DIR] [--yes]
python3 src/nand2mario/tools/n2m_board.py load IMAGE [--port DEVICE] [--baud 115200] [--dump PATH] [--no-verify] [--yes]
python3 src/nand2mario/tools/n2m_board.py snapshot [--port DEVICE] [--baud 115200] [--out PATH] [--plan-file PATH] [--yes]
python3 src/nand2mario/tools/n2m_board.py joypad BUTTON... [--mode tap|press|release] [--hold S] \
    [--cable NAME --device NAME] [--yes]
```

- `compile` runs the Quartus build above (`--plan` plans only).
- `program` prints JSON with the SOF (default the build's
  `n2m_de10_lite.sof`, which must lie below `workdir/`), whether it exists
  and the exact `quartus_pgm -c CABLE -m jtag -o p;SOF@1` SRAM command.
  Without `--yes` nothing runs. With `--yes` it requires `--cable` and an
  existing SOF and runs the command within `--seconds` (default 120); the
  exit status is the programmer's. Programming the board is a physical
  action that needs owner authorization.
- `load` sends a cartridge image through `cart_loader.py`: HOLD, every
  256-byte WRITE chunk, a readback comparison of every chunk (unless
  `--no-verify`), then RELEASE. Without `--yes` the loader's dump transport
  writes the request frames to `--dump` (default
  `workdir/n2m_board/load_frames.bin`, which must lie below `workdir/`),
  fabricates the responses and opens no port; a dry run cannot verify, so
  it omits the readback. With `--yes` it requires the exact `--port` of the
  3.3 V USB-to-UART adapter on Arduino D0/D1 and loads at `--baud` (default
  115200, the board rate). The board must be programmed first, and every
  programming or KEY0 reset needs a fresh load.
- `snapshot` reads back the displayed frame through `frame_snapshot.py
  capture` (below). Without `--yes` it writes the exact request frames of
  the capture sequence to `--plan-file` (default
  `workdir/n2m_board/snapshot_frames.bin`, below `workdir/`), prints the
  plan and opens no port. With `--yes` it requires the exact `--port` and
  captures into `--out` (default `workdir/n2m_board/snapshot`, below
  `workdir/`); the board must be programmed and a program loaded and
  running.
- `joypad` names buttons (`right left up down a b select start`, any case)
  and maps them through the shared JTAG translation to the keys the board
  decodes (arrows, X, Z, Space, Enter). `tap` (default) makes every button in
  order, holds `--hold` seconds (default 0.1) and breaks them in reverse
  order; `press` and `release` send one half. Without `--yes` it prints each
  step's Set-2 bytes and batches of at most four and opens nothing. With
  `--yes`, `--cable` and `--device` are required and validated by the shared
  `settings`; one transport and session deliver every step within
  `--seconds` (default 20) and the transport is closed.

Exit 0 is success; 1 a programmer failure, a JTAG transfer error, an expired
delivery bound or an unconfirmed close (no replay; button state may be
uncertain); 2 a refusal before any device effect (unknown button, missing
cable/device, SOF, port or image, an SOF or dump outside `workdir/`).
A failed load or snapshot exits 1 with the loader's error.

## Frame snapshot

```text
python3 src/nand2mario/tools/frame_snapshot.py plan [--out PATH]
python3 src/nand2mario/tools/frame_snapshot.py capture --port DEVICE [--baud 115200] [--out PATH] [--deadline S]
python3 src/nand2mario/tools/frame_snapshot.py decode DUMP [--manifest JSON] [--png PATH] [--vga-png PATH]
python3 src/nand2mario/tools/frame_snapshot.py gif DUMP... --durations-ms MS... --out PATH [--vga] [--manifests JSON...]
```

The record, its identity and the pin semantics are the
[display HAS](../../src/nand2mario/display/HAS.md#frame-snapshot); the
commands are the [uart HAS](../../src/nand2mario/uart/HAS.md#frame-snapshot).
The tool uses only the standard library (pyserial for `capture`), and every
output path must lie below the repository's `workdir/`.

- `plan` prints the capture sequence (SNAP_RELEASE, SNAP_PIN, 23 SNAP_READ
  chunks of the 5,768-byte record, the header again, SNAP_RELEASE) and,
  with `--out`, writes its request frames; it opens nothing.
- `capture` opens `--port` (8-N-1, default 115200 baud) and runs that
  sequence through `cart_loader.Session` within `--deadline` seconds
  (default 30; a recommendation). The port has a 1 s read and write
  timeout; during the capture the deadline is checked before every command
  attempt and caps each port read and write to the time left (at least
  50 ms), so a blocked write raises a write timeout instead of hanging. It writes the
  record to `<out>.bin` and a manifest `<out>.json`: schema
  `n2m-frame-snapshot/1`, a `kind` naming the data a raw 160x144 frame-store
  readback over the UART loader, the record length and SHA-256, the frame
  ID, bank and format version, the on-screen flags of the first and the
  closing header (`on_screen_at_pin`, `on_screen_at_end`), the port, baud, UTC start and end and the
  elapsed seconds. Transport retries are the session's bounded,
  idempotent ones; a NO_FRAME or NOT_PINNED answer, a malformed header, a
  final header that differs from the first, a transport error or write
  timeout, or the deadline fails the capture without re-pinning and writes
  no record (an interrupt is re-raised). On every one of these paths one
  SNAP_RELEASE is attempted with a 0.5 s I/O bound outside the deadline, and
  the error says whether the pin was released or may remain (the next
  capture's leading release clears it). The cleanup itself never raises: a
  port that refuses reconfiguration (a timeout setter failing on a
  disconnected adapter) does not skip the release attempt or replace the
  original error; the setter failures are appended to it.
- `decode` validates a record: exactly 5,768 bytes, the magic and version,
  a bank of 0 to 2, a frame ID of at least 1, and with `--manifest` the
  manifest's schema, length, SHA-256, frame ID and bank. It writes a raw
  160x144 RGB PNG (`--png`) and, optionally, a 640x480 reconstruction
  (`--vga-png`) with the display's 3x scaling, the window at (80, 24), the
  black border and the palette (shade 0 to 3 as grey `$FF`, `$AA`, `$55`,
  `$00`). Each PNG carries `tEXt` Title, Description and Source fields that
  name the frame ID and bank and state that the image is decoded from a
  frame-store readback (the reconstruction "not an electrical raster
  capture"). The Description states where the frame was during its read,
  in one of three ways: off screen (the record's flag is low, or the
  manifest's `on_screen_at_end` is false: the last frame displayed before an
  LCD-off blank, not on screen at readout); on screen and frozen there while
  read (flag high and `on_screen_at_end` true); or on screen when pinned
  with the rest unknown (flag high but no manifest or no `on_screen_at_end`,
  since only the closing header shows whether it stayed on screen). A
  manifest claiming on screen at the end for a record off screen at the pin
  is rejected (only a swap revalidates the display, and none happens while
  pinned). It prints the frame ID, bank, on-screen flag, SHA-256
  and the shade histogram.
- `gif` composes validated records, in strictly increasing frame-ID order,
  into one looping GIF (raw 160x144, or 640x480 with `--vga`) with one
  explicit duration per frame (10 to 60,000 ms, multiples of 10) and a
  comment block stating that the frames are sampled snapshots and the
  durations editorial, not a real-time rate, plus one note per frame in the
  same three states as `decode`. `--manifests` (one per record) supplies
  the closing status; each manifest is checked against its record, and the
  printed result lists `on_screen` and `on_screen_at_end` (null when
  unknown) per frame.

Runbook guidance for captions: every pin freezes the visible VGA picture on
the pinned frame for the read (about 0.55 s at 115200 baud) while the game
keeps running and its frames are dropped unseen; frame-ID gaps between
captures count the frames produced in between. A capture series is a
sampled, paused view: captions state the frame IDs and the sampling, never a
frame rate or real-time play.

Exit 0 is success; 1 a failed capture or an invalid record or manifest; 2 a
refusal before any device effect (an output outside `workdir/`, missing
pyserial, bad arguments). Records, manifests and images are generated
output below `workdir/` and are never committed; publication is governed by
the [output policy](../../bkm/bkm_devops.md#output-and-evidence).

## Verification

[`test_n2m_board.py`](../../../src/nand2mario/tools/tests/test_n2m_board.py)
covers manifest validation and structure, staging, confinement and the
commands' dry runs and refusals, including the snapshot plan ([FPGA DV](../../src/nand2mario/fpga/DV.md#structural-and-tool-checks)).
The RTL joypad path is the [board smoke](../../src/nand2mario/fpga/DV.md#board-smoke-n2m_de10_lite).
[`test_frame_snapshot.py`](../../../src/nand2mario/tools/tests/test_frame_snapshot.py)
covers the record codec, the decoder's validation (truncated, padded,
corrupted magic, version, bank and ID, manifest hash and identity
mismatches), the palette and the reconstruction against an independent
pixel oracle, PNG and GIF structure, the capture sequence against a fake
loader (success, NO_FRAME, a lost pin, a changed identity, the deadline,
and the release on every failure path: final status, transport OSError,
interrupt, unconfirmed release, a port whose timeout setters fail after the
error), the I/O bounds (a mock port whose blocked
write raises only when a finite write timeout is set, per-attempt bounds
following the deadline, `open_serial` setting both timeouts), the
three-state GIF and PNG labels (omitted manifest, manifest without the
closing status, closing status false or true, an impossible manifest), and the path
confinement. The RTL path is the
[system snapshot test](../../src/nand2mario/system/DV.md#n2m_system-frame-snapshot).

## Board selection and image identity

Every `n2m_board.py` subcommand accepts `--board de10_lite|de2_115`; the
default stays DE10-Lite. `n2m_quartus.py` accepts the same selector and
rejects a `--config` that differs from the complete maintained selection. The DE2
[electrical profile](../../src/nand2mario/fpga/HAS.md#de2-115-profile) owns wiring and
SDRAM/DAC timing. Both UART profiles retain 115200 baud.

`n2m_quartus.py` and the board tool's `compile`/`program` commands additionally
accept `--library`, only with `--board de2_115`. This explicitly selects the
maintained [menu library profile](../../src/nand2mario/fpga/HAS.md#menu-library-profile),
which adds `CART_LIBRARY=1` and the active-store RAM gate to the ordinary
board facts. Its project/output name is `n2m_de2_115_library`. It accepts no
arbitrary profile override and never infers the selection from a transferred
image. Without this option the wrapper/library path remains disabled.
The complete resolved configuration, including inherited pins, clocks and
constraints, is the package identity. `--config` can name only an exact copy
of that resolved configuration; the small library-profile fragment alone is
not a standalone board configuration.

`program` defaults to the selected board's `workdir/quartus/n2m_<board>/
output_files/n2m_<board>.sof` (with `_library` appended to both project names
when selected). A qualified compile requires committed source
and emits a same-stem `.json` receipt beside the SOF, binding SHA256,
device/project, source SHA, staged input manifest hash, evidence hash and
Quartus version. The four-file transfer package is `name.sof`, `name.json`,
`name.inputs.json`, and `name.evidence.json`; the latter two are exact copies
of the staged input manifest and accepted report evidence. Keep all four
files together in the retained handoff directory.

The receipt must contain exactly the eight named string fields (`schema`,
`project`, `device`, `source_sha`, `quartus_version`, `sha256`, `inputs_sha256`,
`evidence_sha256`), schema `n2m-sof/1`, a 40-digit lowercase hex source SHA,
three 64-digit lowercase hex SHA256 values and nonblank tool version.
Programming validates the selected board and all three file hashes before
invoking the programmer. A missing, malformed, symlinked, incomplete or
mismatched receipt/companion file is refused; the same receipt validation
also runs on a dry run whenever a receipt exists.

The inputs companion must be a JSON object with exactly `config` and `sha256`:
`config` must equal the maintained selected-board profile used by this tool,
and the digest map must cover every staged source, header, settings and
constraints file exactly once with SHA256 values. Run the board tool from the
reviewed profile checkout; an unrelated checkout or altered profile is refused.
`--config` may locate an identical profile copy; a different profile must first
be updated and reviewed in its owning configuration.

The evidence companion uses `n2m-fit-evidence/1` and the selected project/device.
It contains the existing report-gate results plus explicit zero ignored and
unconstrained-path counts and each timing row's TNS. Validation requires the
complete all-corner check/clock coverage, finite nonnegative margins and zero
TNS, consistent minimum/worst margins, at least 25 MHz restricted Fmax,
resource capacity and RAM accounting, exact forwarded-clock relationships,
all required SDRAM/DAC paths, reviewed warnings and their connectivity details.
Missing or contradictory evidence is refused even when its receipt hash matches.
The same validator checks report-gate output before it is written. These are
structural and semantic consistency checks; they do not authenticate the files,
prove a fit was run, or automate independent reviewer approval. An inert plan can name a
not-yet-built default image. This receipt is source identity, not an
independent review verdict or physical wiring authorization.

`joypad` checks an explicitly supplied device name's trailing IDCODE against
the selected profile (DE2 `020F70DD`, DE10 `031050DD`), allowing the documented
Quartus aliases. Exact cable/device selection remains explicit.

Examples (inert):

```sh
python3 src/nand2mario/tools/n2m_board.py compile --board de2_115 --plan
python3 src/nand2mario/tools/n2m_board.py compile --board de2_115 --library --plan
python3 src/nand2mario/tools/n2m_board.py program --board de2_115
python3 src/nand2mario/tools/n2m_board.py program --board de2_115 --library
python3 src/nand2mario/tools/n2m_board.py joypad --board de2_115 start
```
