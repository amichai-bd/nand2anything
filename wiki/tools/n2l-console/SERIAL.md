# Console serial adapter and helpers

Serial-transport, VGA text helper, program upload and UART qualification contracts of the [console](SPEC.md).

<!-- wiki-budget: owns the private serial adapter opcodes plus the shell-transfer helpers that use them; every bound is cited by adapter tests -->

## Text memory and helper

The [memory map](../../../src/nand2linux/cfg/memory_map.yaml) owns the text
address `0x30001000`: 2400 cells / 600 little-endian words, 80x30 row-major
(legacy `0x20001000` not selected). The helper maps one 4096-byte page
`PROT_READ`, reads 600 volatile `uint32_t`, unmaps and closes (both
attempted); no writes or font reads. It emits `VGA-TEXT-BEGIN 600`, exactly
600 `0x%08X` lines, `VGA-TEXT-END`; acquisition errors emit no frame; truncated
output is rejected. `grid_hex` keeps every code (cell `4i+k` is bits
`8k..8k+7` of word `i`), `sha256` covers 2400 bytes, `rows_grid` shows `·`
per nonprintable, `rows_escaped` keeps `\xNN`. A sequential sample, not atomic
capture, font or raster proof; only mmap is validated (not `/dev/mem`
read/dd).

UART shell output and VGA memory can differ: inittab requests `script -qfc
"/bin/sh -l" /dev/tty1` but falls back to a serial-only shell if PTY/script
setup fails; kernel messages on VGA do not prove mirroring. Firstmate
establishes the image's inittab/PTY/script applicability and witnesses a
harmless command in actual cells. No exporter or rootfs rebuild is needed.

### Text output profiles

`Session.readtext(helper, budget=20, *, text_output='stdout')`; CLI and TUI
expose `--text-output {stdout,uart-ttyS0}` (unknown refused before I/O; CLI
`readtext` only, TUI `/readtext` and `/refresh`); results keep `text_output`.
`stdout` on a VGA-mirrored script PTY pollutes later samples. `uart-ttyS0`
runs exactly:

```sh
test -c /dev/ttyS0 && test -w /dev/ttyS0 && /tmp/NAME/vga_text_read > /dev/ttyS0
```

The guards fail the checked command for an absent, non-character or
unwritable node; the status marker stays outside the redirection; echo,
stderr, status and prompt use the PTY. No termios, reader, ELF or kernel
change. Current-platform profile, not discovery: the DTB selects
serial0/ns16550a at `0x10000000` (8250 ttyS0, major 4, minor 64). BusyBox
script makes the UART raw, so the frame may use LF while echo/status keep CRLF.
Payload overtaking echo, nonzero status, missing prompt or timeout faults
without retry; a malformed frame after a successful exchange rejects the
sample (TUI keeps its grid, stops refresh). Echo/status still alter VGA.

### Helper build and upload

No helper is distributed or deployed automatically; `readtext` never builds,
uploads or chooses one. `upload HELPER_ELF APPROVED_SHA256`
(`Session.upload_helper(data, expected_sha256)`) accepts only an independently
reviewed VGA helper. Before opening a port the CLI reads ≤ 32769 bytes and
checks the approved SHA-256 and static ELF32 LE RV32 ILP32: flags 0, bounded
tables, executable aligned entry, no dynamic segment, interpreter or writable
executable segment, 4096-byte load alignment, non-executable stack,
uncompressed code, the exact reviewed Clang RV32IMA/Zicsr/Zifencei/16-byte-stack
attributes. It keeps `helper.elf` and `helper-provenance.json` (source path,
size, SHA-256, entry, profile, chunk count, destination); invalid artifacts
exit 2 unopened; Session revalidates the bytes.

The [build document](../../../src/nand2linux/sw/vga_text/README.md) owns tool
hashes, command, ABI sources and ELF checks: pinned local Clang/LLD with a
freestanding backend (no libc, sysroot or `riscv64-unknown-elf-gcc`), matching
the [defconfig](../../../src/nand2linux/sw/linux/buildroot/configs/nand2linux_defconfig)
RV32IMA, ILP32, no RVC or FP, static; RV32 mmap2 takes `0x30001` pages, libc
mmap `0x30001000`; short writes complete with bounded progress; compiler
commands ≤ 30 s. ABI reference: load001 recipe
`a0478285106edccd33c9292e45f33a6a458541fc31e5ed575fea9ae2b8043ad7`, rootfs
`cffd240ebd742c3e6a962104eb8c4723b4e6e8bcc01bd225c60aeb3d7eece1ac`, BusyBox
`4dc4f0b1025c0d14da9b39a5a17f657676786b6d29d230925b96dfd46c477af3` (ELF32 LE
RISC-V machine 243, flags 0).

**Upload** uses a healthy verified Session and a fresh `/tmp/n2l87-NONCE` (an
existing directory refuses). Three checked commands verify BusyBox `base64`,
`sha256sum`, `wc`, then `mkdir -m 700 ... && : > .../helper.b64`; ≤ 32768
bytes in ≤ 171 chunks of 192 bytes (≤ 256 base64 characters), each a checked
`printf '%s' 'BASE64' >> .../helper.b64` with a unique marker and ≤ 15 s;
decode to `helper.part`, exact `wc -c` and `sha256sum`, separately checked
`chmod 500` and rename to `vga_text_read`: at most 171 + 8 = 179 commands (180
with CLI sync), whole ≤ 2700 s; excess refuses the plan. One operation holds
the lock throughout; `exec`, `input` and `upload_helper` recheck verified mode
after locking and before any event or I/O (a change refuses and faults). Any
unexpected body or status, mismatch, transport error, deadline or cancel
faults and stops writes; partial files remain; no retry, resume, execution or
cleanup.

```sh
python3 -B src/nand2linux/tools/n2l_console.py \
  --windows-python "$WINDOWS_PYTHON" --port COM7 \
  --prompt 'Pe10911fa> ' --nonce 87ca0102 --mode linux \
  --output workdir/console-helper-87ca0102 \
  upload "$HELPER_ELF" "$APPROVED_SHA256"
```

## Small Linux program profile

`program_plan(op, data, sha, guest, argv=(), budget=30)` is offline. Profile
`rv32-clang-static-v1` reuses the reviewed Clang ELF checks of
`validate_helper_elf` (not a general ELF parser): static ELF32 LE RV32IMA
ILP32 EXEC, exact supported Clang attributes, non-executable stack, no
interpreter, dynamic, WX or RVC; additionally disjoint load pages within
virtual `0x10000..0x10000000` (below RV32 Linux 6.12.109 TASK_SIZE
`0x9fc00000`), at most 1 MiB load memory, no unknown program-header types, no
ambiguous executable data. This is a conservative subset, not a RAM map or a
safety proof.

| Item | Contract |
| --- | --- |
| Guest path | Exactly `/tmp/NAME/FILE`, components 1..24 alphanumeric/underscore/hyphen starting alphanumeric; no nesting, dots or shell syntax. Upload checks `/tmp` is a real writable directory and the parent is absent (dangling symlinks included), creates it mode 700 without `-p`, and repeats all checks before publication and run. Never overwrites a parent or final path. |
| Publication | Staging `.program.b64` and `.program.part`; same-directory `ln -T` without force (BusyBox 1.37.0 `coreutils/ln.c`: no directory following, link without unlink), then unlink the part name on success. This atomically refuses an existing file, symlink or directory; no fallback or cleanup after failure. Concurrent privileged guest mutation is out of scope. |
| Upload size | 52..32768 bytes, 192 raw bytes per chunk, at most 171 chunks. |
| Upload commands | Three base64/wc/SHA capability commands, one ancestor/absence/tool check, one mkdir/staging/ln-no-replace probe in the new directory, the chunks, decode, wc, SHA, publish: **chunks + 9**, at most 180 (plus CLI sync). Each command 30 s including paced input, echo and reply (the publish echo needs it); whole upload 2700 s. Impossible plans fail before port open. Exact decoded length and SHA are checked before chmod 500 and publication. No execute, resume or retry. |
| Run | Re-verifies local artifact and profile, all guest components, a regular non-symlink executable, exact length and SHA in the final shell command just before single-quoted argv. At most 16 printable ASCII arguments of ≤ 128 characters; whole command with marker ≤ 1024 bytes. `--run-seconds` (0,60], default 30, must exceed paced transmit time and covers identity checks, execution and status/prompt. Missing or uncertain prompt, nonzero exit, changed bytes or timeout fail with a sticky fault; no interrupt, kill or retry. Terminating text-console programs only. |

`upload_program`/`run_program` require confirmation of the exact plan digest
and recheck Linux mode under the operation lock. CLI `--plan upload-program
ELF SHA GUEST` / `--plan run-program ELF SHA GUEST -- ARG...` reads only the
local artifact; repeat with `--confirm DIGEST` and Linux/port/output options.
TUI `/upload-program ELF SHA GUEST` and `/run-program ELF SHA GUEST [ARG ...]`
(shell-like local quoting) show the plan; `/confirm DIGEST` submits once; any
other command invalidates it. Busy input is refused, never queued. Source bytes
and plan are retained. Confirmation is intent, not eligibility or a safety
certification. The profile does not build the ELF.

```sh
python3 -B src/nand2linux/tools/n2l_console.py --plan \
  upload-program "$PROGRAM_ELF" "$PROGRAM_SHA" /tmp/program87/hello
python3 -B src/nand2linux/tools/n2l_console.py \
  --windows-python "$WINDOWS_PYTHON" --port COM7 --mode linux \
  --prompt 'Pe10911fa> ' --nonce 87ca0601 --output workdir/console/program-upload1 \
  --confirm "$UPLOAD_PLAN_DIGEST" upload-program "$PROGRAM_ELF" "$PROGRAM_SHA" /tmp/program87/hello
python3 -B src/nand2linux/tools/n2l_console.py --plan \
  run-program "$PROGRAM_ELF" "$PROGRAM_SHA" /tmp/program87/hello -- 'hello world'
```

Offline checks: malformed/oversized ELF, maximum-size exact 180-command
success, one-over limits before I/O, existing/symlink destinations,
corruption/truncation, cancel/partial/late transfers, mode races, changed run
identity, quoted argv, strict prompt failure, CLI/TUI dispatch, unchanged
helper/text behavior.

## UART qualification job

`/uart-qual /tmp/NAME/uart_qual SHA256 rx|tx|duplex COUNT SEED` is one
TUI-owned Linux console-path byte job, separate from bridge and Files traffic;
the console daemon stays the sole `ttyS0` reader/writer and forwards through
the foreground PTY. It needs a verified idle shell and an exact 2,000,000-baud
session.

| Phase | Contract |
| --- | --- |
| Identity | Framed SHA check whose normalized reply is exactly digest, two spaces, path, newline. |
| Setup | Helper saves PTY termios, switches raw/no-echo, emits exact `N2Q_READY`. |
| Transfer | 1..65536 seeded bytes. TX and duplex in 32-byte bursts; RX-only ≤ 8 bytes per credit (below the 16-byte RX FIFO). The guest checks every host byte and sends one `0x06` credit per verified burst. Duplex: the guest verifies four incoming bytes and emits exactly the matching four before the host sends the next four (no prequeued burst); its guest-to-host oracle maps each low byte to printable `32 + (byte % 95)` from the same xorshift state, because binary output containing `ESC Z` makes the VT synthesize a terminal-ID reply into the PTY input. TX and RX modes keep the full byte range. |
| Host | One native request per 32-byte burst alternating ≤ 4 TX bytes with ≤ 4 RX bytes; after native Q returns exactly the burst data, the ACK is read and checked separately before the next Q. `host_unsent_guest_bytes` (guest bytes arriving before all host bytes were sent) is a scheduling diagnostic, not proof of simultaneous bit edges. A failed duplex request reports short-send, short-receive and deadline bits, last byte, counts and overlap; the host keeps the accepted TX prefix and exact RX with the first mismatch; nothing is replayed. |
| Bounds | Guest deadline `40 s + 40 ms per byte`; host `45 s + 40 ms per byte` (≤ 2,666.44 s for 65,536 bytes). Q allows 1500 ms for interleaved data and 100 ms for its framed receipt (a first Q once received only 24 of 32 bytes in 500 ms); other native operations keep 500 ms; native read receipts keep their 2 s cap. |
| Completion | Exact `N2Q_DONE` counts/result (only an optional CR before LF), restored tty, checked status and prompt, no retained suffix, 100 ms quiet. Any mismatch, short/late write, missing credit or prompt, cancel or timeout latches a fault and keeps the guest quarantine. |

The job records wire baud, helper digest, per-direction counts, the scheduling
diagnostic, elapsed time and useful bytes/s. It does not expose PHY framing or
16550 overrun counts; those and an induced bad-rate recovery are separate
physical qualification before 2 Mbaud runtime acceptance.

## Private Windows serial adapter

`WindowsSerial` launches one explicitly named native interpreter with literal
argv and one fixed embedded serial loop: no shell, server, socket, daemon,
generic RPC, second Session, or loader/shell protocol in the child. Host and
native adapter come from the same embedded source.

### Native link

The child reaches the UART only through the pyserial COM port: no D2XX
backend, `serial_backend` setting or `--serial-backend` option, and
`ftd2xx.dll` is never loaded.

| Item | Contract |
| --- | --- |
| Old settings | A saved `serial_backend` key still loads and is ignored; on the first `bin/n2l_app` start `setup.retire_serial_backend()` removes it, logging one note naming the value and COM port for `d2xx`, `auto` or unknown (silent for `com`). The Doctor's relaunch drops `--serial-backend VALUE` / `=VALUE` from the recorded argv. |
| Latency timer | The FTDI VCP applies the registry LatencyTimer at every open (default 16 ms, about 15.7 ms per bridge exchange); 1 ms is required and needs admin rights (Device Manager > Ports > COMn > Port Settings > Advanced). The console cannot read or set it through COM; the Doctor reports the registry value read-only. |
| DMA at 1 ms | Supported only with the 20 ms host handoff guard after the hello and after `b` ([`n2l_dma_transfer.py`](../../../src/nand2linux/tools/n2l_dma_transfer.py)); without it sub-millisecond `I`/`B`/`M` gaps lost the first frame. With it, 20/20 cold COM loads passed. |
| VGA at 1 ms | On image v3-009, COM bridge mirrors lost contiguous board-to-host runs of 63–357 bytes (once the last 88 bytes of a frame including `DONE`) while every read drained the queue; the cause lies below `read()` and is unidentified. The mirror tolerates readout loss; a board soak ran 6553 frames, 10 dropped, 0 faults, 60/60 keys in order. |
| Driver queues | After open the child calls kernel32 `SetupComm(handle, 65536, 4096)` through its own ctypes binding (not pyserial 3.5 `set_buffer_size`, which ignores the BOOL), then `GetCommProperties` for `dwCurrentRxQueue`/`dwCurrentTxQueue`; either FALSE fails the open with the Windows error. Read-back sizes are reported, not required (the soak reported `[65536, 0]`). The 64 KiB input queue holds 0.33 s of 2 Mbaud receive. The 4096-byte output queue (firstmate decision) is smaller than every 4116-byte DMA `D` frame, so each chunk write blocks until drained (the second in-flight chunk waits about 20 ms); the 20/20 qualification ran with that pacing, and a larger queue would need its own physical load. |
| OPEN | The child accepts backend `com` and refuses anything else (including `d2xx`, `auto`) unopened; without a backend argument (legacy harness) it replies `OPEN <identity>`. Otherwise `OPEN <identity> com queues=<rx>/<tx>`, parsed strictly by the host (decimal sizes, its own token, nothing else). Any other reply, including removed `d2xx latency=1` and `REFUSED … d2xx …` forms, is an identity mismatch keeping the ownership record. The host records `backend` and `com_queues` in the `native-owner` event and logs "Serial link: COM port, driver queues rx N / tx M bytes". |

[`test_n2l_console_com.py`](../../../src/nand2linux/tools/tests/test_n2l_console_com.py)
covers: no D2XX code, setting, key or flag; `SetupComm` 65536/4096, FALSE
failing and closing, read-back in the reply; COM without a DLL, refusal of
other backends unopened, failed opens sending no reply, the 4096-byte `R`
bound; host refusal of non-COM forms keeping the record; settings retirement
(note once for `d2xx`/`auto`/unknown, other values kept, keyless file
untouched, no serial-link radio, COM from every entry point); the Doctor
relaunch dropping the flag. Simulated host evidence only.

### Adapter loop

| Request | Contract |
| --- | --- |
| Normal | At most 256 RX bytes or exactly one checked-mode TX byte. |
| `R` | Reply `R` (admitted), `D` (driver read returned), u16 length, 0..256 bytes; every stage uses the caller's one absolute deadline. Live Pump issues one nonblocking `R/256` at a time with one 2.0 s IPC budget for admission, marker and reply, clamped to its lease or STOP/END authority (direct-serial Pump reads keep 1.0 s); a timeout is unknown target state, latches the no-replay fault and records one `live-read-fault` event with timing and the previous successful read. Timeout errors name the phase and count partial bytes; a zero-time readiness check is diagnostic only; a full body after the deadline goes to the caller, which keeps and faults it. The 2.0 s bound matches the non-Y cap and extends no lease. |
| `X` (live) | 1..256 bytes, completion budget ≤ 500 ms, returns the u16 count; requests 0.5 ms gaps between bytes; no retry of short writes. Per-byte write bound `min(0.1 s, remaining)`, assigned to pyserial `write_timeout` only when it changes (each assignment reconfigures the port). Pacing changes spacing only, not the 128-byte frame, 85-byte fragment, one-credit policy, timeouts or no-replay. |
| `L`, `S` | Loader writes and baud ([native support](LOADER.md#explicit-session-loader-operations)). |
| `D`, `T`, `F`, `Q` | DMA pieces and drain ([DMA](LOADER.md#boot-dma-transfer)); echo-credit windows ([echo credit](SPEC.md#session-ownership-parsing-and-failure)); duplex qualification ([UART job](#uart-qualification-job)). |
| `Y` | Console-frame writes ([live](LIVE.md#live-linux-terminal-and-vga-mirror)): a maximum 2 s combined pipe admission/receipt allowance plus the unchanged 500 ms + 20 ms per encoded A5 wire budget; admission cannot consume the wire interval; the host receipt deadline is capped by the six-second lease; both budgets must fit the remaining lease with 5.06 s headroom plus 50 ms dispatch margin. A missing, truncated or late receipt leaves delivery unknown; a full count with the fault flag is rejected; nothing is replayed. |
| `P` (mailbox) | Below. |

**`P` packet batch.** One ordered host-bridge packet sequence per exchange:
`P`, u16 length (24..4096), u16 budget (1..1500 ms), 1..64 items. Each item
is one CRC-valid 16-byte READ, WRITE, READ_BURST (1..64 words) or version-2
WRITE_BURST header (followed by its CRC-valid payload), then big-endian u32
mask and u32 expected. The child validates the whole request before writing
(malformed exits the child: unknown ownership). Items run in order, each header
or payload one driver write, each phase its own immutable 1 s deadline capped
by the budget. The child reads RX with the host splitter's framing and escape
rules, takes the first reply with the item's sequence number (discarding
others; late replies not accepted), and requires status OK, same address,
burst 0 (READ_BURST: the requested burst), WRITE's echoed data; WRITE_BURST
sends its payload only after exact BULK_READY (status `0C`, same address,
burst 0, byte_en 15) and then needs an OK completion. After each item
`data & mask == expected`. Reply: u16 completed count, u8 code, every RX byte
read (≤ 16384, console text included).

| Code | Meaning | Item at the completed count |
| --- | --- | --- |
| 0 | All completed. | None. |
| 1 | Mask condition not met; stopped. | Sent and answered. |
| 2 | Reply refused or mismatched. | Sent and answered. |
| 3 | No reply before the phase deadline. | Sent; outcome unknown. |
| 4 | Short or late write. | Partly sent; close-only wire fault. |
| 5 | RX bound reached before the reply. | Sent; outcome unknown. |

Nothing after the stopping item is sent or retried. The host allows 100 ms
beyond the budget, rejects a count above the items, an unknown code or a code
0 without a full count (unknown ownership), keeps all RX, rechecks every reply
with its own splitter, logs only sent bytes and returns unsent sequence
numbers. Codes 3–5 and any host/native disagreement fault without replay.
[`test_n2l_mailbox_batch.py`](../../../src/nand2linux/tools/tests/test_n2l_mailbox_batch.py)
runs the source against the bridge packet model and the full embedded script
once for framing.

### Rates, pipes and ownership

TUI and CLI open at 2000000 8N1 by default: the selected N2DMA image
identifies, loads, runs Linux and serves the host bridge at exact 2 Mbaud.
`--baud 500000` or `--baud 115200` selects a legacy N2L1/PMON rate; nothing
discovers or negotiates. Frozen N2L1 and the qualified PMON 500 kbaud profile
are explicit rollback inputs needing their own SOF, ROM and images; a failed
high-rate exchange never falls back. Opening the 2 Mbaud-only DMA fit at a
wrong rate, or any failed identification, leaves the handoff in sticky
`FAILED` (no reply, engine never released); recovery is a remote SOF reprogram
through `pipeline.program` then a fresh 2 Mbaud `I` (no KEY0 or power cycle),
stated in the `/dma-load` plan's `recovery` field and the failed status note.
After strict sync the same 2 Mbaud session may enter bridge and Files modes,
each with its checked claim, bounded operation, checked release and no replay.

Shared with direct serial: DTR/RTS false before open, zero read timeout,
0.1 s write timeout; POSIX requests exclusive open, Windows uses the driver's
exclusive handle. Pipe I/O is nonblocking with a 2 s exchange and 5 s startup
bound. A write response is emitted only after pyserial returns its count.

Startup returns the Windows PID, `GetProcessTimes` creation time and a
per-launch random token, recorded in a per-COM exclusive ownership file under
the shared ignored `workdir/n2l-console-owners` (so another worktree cannot
bypass it); evidence stays in the active worktree. Close sends a private
request and requires `CLOSED` with the same identity, emitted after native
`Serial.close()` returns, then bounded child/proxy exit; only then is the
guard released. A WSL interop PID, its exit or a kill is not release evidence.
Missing startup, I/O timeout, wrong identity, missing acknowledgement or exit
timeout leave ownership unknown and the record intact; later invocations
refuse to launch. EOF encourages exit but clears nothing; there is no
automatic native kill. Only firstmate's native PID/start-time and port-release
verification resolves a record.
