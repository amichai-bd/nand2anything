# JTAG keyboard host tool

A host types into an FPGA design over the USB-Blaster JTAG cable: raw PS/2
set-2 scan codes reach the design's keyboard input exactly as from a physical
keyboard, through the common [Virtual JTAG keyboard endpoint](../../src/common/jtag/HAS.md).
Users are the nand2linux console (bridge keyboard, headless `type`) and the
nand2tetris console, and agents driving either.

Requirements: explicit cable/device configuration, never device discovery or
programming; one persistent `quartus_stp` process per session with bounded
operations; exactly-once delivery accounting (a batch is resubmitted only for
its proven refused suffix, never after an uncertain reply); one shared Set-2
translation of host key bytes; a simple "type this text" entry point for
poll-based keyboards (the Hack KBD register); hardware-free unit tests.
Excluded: VGA/UART transport, device programming, project-specific key
semantics beyond translation.
