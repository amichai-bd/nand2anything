# Console drop box

This is the Host side of the Linux console's Files workspace. Start `bin/n2l_app`,
open Files (`2`), browse below this directory and check files or folders.
**Copy to FPGA →** puts them in the fixed `/tmp/n2l-inbox` directory on Linux. The
opposite **← Copy to Host** action copies checked FPGA entries into this root.
Opening Files and checking rows do not touch the board. **Browse FPGA** explicitly
starts the live service; a busy Linux shell refuses it.

Files are limited to 256 KiB each and 1 MiB per copy. The workspace refuses
links and special files. It shows name collisions for Replace, Rename or Skip
before writing; a copy without collisions starts immediately. Delete is a
separate exact-confirmed action. See the [Files contract](../../../../wiki/tools/n2l-console/FILES.md).

Small C programs and data files belong here; `hello.c` and `hello.txt` are
examples. Keep examples owner-authored or compatibly licensed with attribution.
Subdirectories can be browsed and copied recursively within the workspace
bounds. Build output stays in `workdir/host-builds/<uuid>/`, never beside a
source. Build is a separate tab and never runs a program automatically.

`--host-directory DIR` points the Host pane at another directory for scripts
and tests. Settings show the effective root read-only; the visible pane can
browse only beneath it.

`ascii_aquarium.c` draws an original 76-column, 24-row ASCII aquarium with fish,
rising bubbles and a frame counter. It pauses one second between frames so the
VGA mirror can show each movement. Check this source in Files, use it in Build,
then Build and Copy to FPGA Inbox. Finish Files and return to a verified shell,
then start the VGA mirror and enable its keyboard input. Use the completed copy
receipt's destination and SHA-256 with
`src.nand2linux.tools.n2l_build_run.command(path, sha256, arguments)` to generate
the checked launch line (use an empty arguments string for an indefinite run).
It checks the exact file digest and rejects symlinks before enabling execution.
Type that complete line in the VGA terminal; the TUI CLI can send its returned
bytes through `input.send` as `{"hex": payload.hex()}`. Ctrl+C stops it;
an optional positive frame count (up to 1000000) makes a bounded run.
