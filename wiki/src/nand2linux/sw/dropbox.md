# Console drop box (`src/nand2linux/sw/dropbox/`)

This is the fixed Host destination and browsing root for the console's
[two-pane Files workspace](../../../tools/n2l-console/FILES.md). The user may
browse real subdirectories, check several files or folders, and **Copy to FPGA
→** into the fixed writable FPGA Inbox. **← Copy to Host** puts selected FPGA
items back at this root. An existing name triggers reviewed Replace, Rename or
Skip; a copy never deletes or runs a file. `/host` is internal staging, not the
visible destination. The [PRD](../../../tools/n2l-console/SPEC.md) owns product
intent and the [directory README](../../../../src/nand2linux/sw/dropbox/README.md)
is the operator note.

Small owner-authored `hello.c` and `hello.txt` are examples. Folder copies
include their bounded subtrees. Build output stays in
`workdir/host-builds/<uuid>/`, never next to source. The visible Build tab is
separate from Files.

Files here are part of the repository. Keep committed examples owner-authored
or compatibly licensed with attribution; do not commit proprietary or
unredistributable material. Session-only drop-box contents need not be
committed.

Settings show this root read-only. A legacy `host_directory` setting is ignored
and dropped on save. `n2l_console_app.py --host-directory DIR` redirects the
root for scripts and tests; browsing remains confined below that root.
[Workspace tests](../../../../src/nand2linux/tools/tests/test_n2l_files_workspace_ui.py)
cover the visible selection, copying and deletion flows.
