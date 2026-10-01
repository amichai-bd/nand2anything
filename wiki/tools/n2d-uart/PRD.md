# nand2doom host UART requirements

The host needs a small native Windows or POSIX Python CLI for the existing
N2D1 debug endpoint: inspect status, halt, inspect or modify bounded memory,
load a generated image, choose its entry point, resume explicitly, and inject
Set-2 events. The existing [wire protocol](../../src/nand2doom/io/MAS.md#version-1-wire-protocol)
and [image/asset contract](../../src/nand2doom/software/HAS.md) remain authoritative.

The tool must validate all arguments and all manifest bytes before opening a
port. Help and dry-run must work without pyserial or hardware. Live use must
select a port explicitly and verify N2D1 identity before any mutation. The
operator must identify the loaded image and hold exclusive bench ownership;
the tool does not discover devices or negotiate ownership by sending packets.

Every transaction is bounded, stop-and-wait, CRC checked, and matched to its
command and sequence. Uncertain writes must never be retried automatically.
Loading must preserve bytes outside segments, report acknowledged progress,
support mandatory full readback for bulk loading, and leave execution stopped unless resume is explicitly
requested and preceding operations succeed. Failure must stop subsequent
commands and produce a nonzero status with finite diagnostics.

The capability-checked [bulk extension](../../src/nand2doom/io/MAS.md#bulk-wire-extension)
reduces USB round trips without changing baud or driver configuration. It adds
CRC32-protected 4..4096-byte aligned SDRAM writes and SDRAM/framebuffer reads;
masked legacy tails preserve adjacent bytes. The CLI remains usable on native
Windows Python and POSIX. Packet integrity never substitutes for stored-data
readback or the separate completed-frame/palette capture handshake.

No GDB, GUI, driver installation, D2XX framework,
asset downloading, board programming, reset-line control, or physical acceptance
are included. A native Windows pyserial host requires no WSL USB passthrough.
Physical acceptance belongs to a separately authorized, coordinated bench run.

The [SPEC](SPEC.md) owns commands, failure semantics, and verification.
