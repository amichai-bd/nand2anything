# nand2doom play specification

## Command surface

[`n2d_play.py`](../../../src/nand2doom/tools/n2d_play.py) (launcher
`bin/n2d_play`) runs with Python 3.10+ from the checkout. Live use needs
pyserial, `jtagconfig` and `quartus_pgm` (from `--quartus-bin` or `PATH`), and
for JTAG controls `quartus_stp`.

```text
python3 src/nand2doom/tools/n2d_play.py --port PORT --plan
python3 src/nand2doom/tools/n2d_play.py --port PORT
python3 src/nand2doom/tools/n2d_play.py --port PORT --transport jtag
python3 src/nand2doom/tools/n2d_play.py --port PORT --skip-program
python3 src/nand2doom/tools/n2d_play.py --port PORT --skip-load --controls terminal
```

| Option | Meaning |
| --- | --- |
| `--port` | UART port; default `$N2D_UART_PORT`. Required unless `--skip-load` with JTAG controls. |
| `--board` | `de2_115` (IDCODE `020F70DD`, `--baud de2_115` = 3,000,000). |
| `--sof` | SOF to program; default the newest `workdir/quartus/n2d_de2_115/output_files/n2d_de2_115.sof` in this checkout or the main checkout. |
| `--manifest` | Image manifest; default `workdir/software/n2d_doom/manifest.json` of this checkout. |
| `--skip-program` | Keep the FPGA image; Halt, reload and Resume. |
| `--skip-load` | Ping only and reconnect controls to a running game; implies `--skip-program`. |
| `--force-full` | Load every segment; no stored-digest skip. |
| `--controls` | `auto` (Tk window, terminal when Tk is missing), `gui`, `terminal`, or `none` (print the controls command). |
| `--transport` | Controls over `uart` (default) or `jtag`. |
| `--jtag-device` | Exact quartus_stp device name for JTAG controls; default: resolved by the board IDCODE at the board check. |
| `--timeout`, `--budget` | UART transaction seconds (0.01..1) and whole-load seconds (default 900). |
| `--plan`, `--dry-run` | Print the steps, inputs and modelled wire times; open nothing. |

Missing inputs are argument errors (exit 2) before any device action. A device
or tool failure exits 3, a refusal for a busy device 4, an interrupt 130.

## Steps

1. **Exclusive use.** Every `/proc/PID/fd` entry is compared with the port's
   real path, and every process named `quartus_pgm`, `quartus_stp`,
   `quartus_stpw`, `system-console`, `nios2-terminal`, `jtagconfig` or
   `quartus_jli` is a JTAG client. `jtagd` is the shared server, not a holder.
   Any match refuses with the PID and name; nothing is killed. JTAG clients
   are checked only when this run programs or uses JTAG controls.
2. **Board check.** One `jtagconfig` run (20 s bound) must list exactly one
   cable whose chain is exactly the board IDCODE. Skipped with
   `--skip-program` and UART controls. With JTAG controls and no
   `--jtag-device`, the quartus_stp device name is then
   [resolved by IDCODE](../n2d-jtag-keyboard/SPEC.md#device-resolution) on
   that cable; zero or several matches stop the run before programming. The
   step detail prints the device name used.
3. **Program.** `quartus_pgm -c CABLE -m jtag -o p;SOF@1` (180 s bound) must
   exit 0 and report the programmer successful. Programming resets the
   design; SDRAM contents are not preserved.
4. **Ping and Halt.** The port opens at the board rate. The identity Ping is
   tried up to three times on fresh clients, discarding input between tries,
   because a just-configured FPGA can emit a stray byte. Halt follows inside
   the load. `--skip-load` requires the CPU running and sends nothing else.
5. **Stream load** (below).
6. **Reset PC and Resume** at the manifest entry.
7. **Controls.** The UART handle is closed, then
   [`n2d_control`](../n2d-control/SPEC.md) runs in this process with
   `--connect`, the board rate and the selected transport. Its exit status is
   the command's status.

Each step prints `[i/N] name ...` and `ok in S s`; the total time to a running
game is printed before the controls open.

## Stream load with digest skip

One [stream session](../../src/nand2doom/io/HAS.md#streaming-load-session)
covers the load: Hello, then per manifest segment in address order:

- The **program segment** (the one holding the entry) is always loaded: its
  data section changes at run time and it is what a software change replaces.
- With `--force-full` every segment is loaded.
- Otherwise a Digest frame asks for the CRC-32 register of the stored SDRAM
  range with seed `0xFFFFFFFF`. Equal to the manifest bytes' digest: the
  segment is **skipped**. Different: it is loaded. A failed Digest request
  (error status or no reply) is a fallback, not a fault: replies still in
  flight are drained for one window timeout and the segment is loaded.

A loaded segment's frames are streamed as by `n2d_uart.py load --stream`, then
its stored digest is requested again and must equal the manifest digest; a
mismatch or failure here stops the load. End must report at least the number
of frames sent. Each segment prints `skipped`, or `loading` with the reason
(program segment, `--force-full`, digest mismatch with both values, or the
failed request) and then `loaded and verified`, with seconds.

Skipping is safe because a matching digest is the same evidence the full
load's verification gives. After reprogramming, SDRAM refresh stopped while
the FPGA configured, so the digest differs and the segment loads in full
automatically. For the pinned Doom image the program segment is 377,144 bytes
(1.3 s at 3 Mbaud) and the WAD 28,795,076 bytes (97.6 s); a reload that skips
the WAD costs the program transfer plus two device digest scans.

## Failure, interrupt and recovery

A load failure poisons the client, sends no reset-PC or Resume and leaves the
CPU halted. The message names the recovery: wait 2 s (the device closes an
abandoned stream session), then rerun with `--skip-program`; if Ping does not
answer, rerun without it to reprogram.

Ctrl-C (or SIGTERM) during the load stops sending, waits 50 ms so the device
drops any partial frame (40 ms gap), then sends End with its normal bounded
wait, so the link returns to the legacy protocols at once. Whether End was
confirmed is printed with the same recovery command; the CPU stays halted. A
second interrupt abandons End and the device's 2 s idle bound applies. An
interrupt while programming leaves the FPGA configuration undefined; rerun to
reprogram. The serial handle is always closed once. Interrupts inside the
controls release held keys as the controls specify.

## Verification

[test_n2d_play.py](../../../src/nand2doom/tools/tests/test_n2d_play.py) runs
the loader against the independent stream device model of the streaming-load
tests: all non-program segments matching (only program frames sent), all
mismatching, a partial match with one stale byte, a Digest status error and a
silent Digest falling back to a full segment load, a failed program
verification stopping halted, `--force-full` without pre-digests, a post-load
corruption stopping halted, and Ctrl-C ending the session without reset-PC or
Resume. Flow tests use fake `jtagconfig`/`quartus_pgm` runners and openers for
the exact programmer command, step order, refusal without running tools,
`--skip-load` and `--skip-program`, programmer failure before the UART, and the
controls argument vector with the resolved JTAG device, the `--jtag-device`
override skipping the listing, and an unresolved device stopping before
programming. A fake `/proc` tree checks holder detection. The plan test proves
no opener or runner is called; with JTAG controls the plan prints the pending
IDCODE resolution or the override instead of a name.

```text
python3 -B -m unittest discover -s src/nand2doom/tools/tests -p test_n2d_play.py -v
```

Unit tests are not physical evidence; see the [PRD](PRD.md) for acceptance.
