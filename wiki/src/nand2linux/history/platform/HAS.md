# nand2linux platform high-level architecture

> **Historical record (#102 E3).** Moved verbatim from `wiki/src/nand2linux/platform/HAS.md`; describes the retained implementation (verification-only under `src/nand2linux/dv/retained/`; its obligations stay listed in `src/nand2linux/cfg/consolidation_map.json` until canonical tests prove retirement). Not a current specification: the canonical pages are `platform/`, `fpga/` and `rtl-layout.md`. Only relative links were re-resolved.

The contracts below own the retained #60 flat/#73 cacheless platform.
Issue #85 now selects the coherent [cached board profile](../../platform/HAS.md),
with an exclusive source list and separately reviewed pipeline interfaces.

## Purpose and ownership

One project-owned RV32IMA/Zicsr/Zifencei pipeline boots pinned OpenSBI and Linux
into an interactive filesystem shell. The [migration manifest](../migration.md)
and [source provenance](../../../../../src/nand2linux/cfg/provenance.json) record the
owner-authorized adaptation. #60 replaces the former Doom execution dependency;
Doom's implementation and behavior are unchanged. The
[cross-project boundary](../../../riscv/ownership.md) remains a candidate contract,
not a requirement to impose Doom's pipeline timing on Linux.

The common RV32 register file owns architectural storage. Linux adds
writeback forwarding around it. There is no second Linux core. The isolated
flat-bus and common-register-file fixtures remain compatibility proofs.

## Functional contract

One synchronous active-high reset governs the platform. The fixed-memory
profile uses a 25 MHz functional clock; the [DE10-Lite board profile](../../fpga/HAS.md)
uses the owner-approved 12.5 MHz clock. All 32 integer registers reset to zero;
x0 remains zero. Reset starts
in M mode at RAM base in the fixed-memory profile, or synchronous ROM at
`0x00010000` in the [DE10-Lite profile](../../fpga/HAS.md). In-order retirement reports committed integer, memory,
CSR, privilege and precise trap effects. Stalls and squashed slots do not
retire. Reset does not retire. Register-file forwarding is project-owned.

A debug halt request stops new fetches immediately and drains in-flight memory
operations before acknowledgement. Younger instructions that advance during
drain retain every architectural effect, including a redirect exactly once.
Acknowledged halt freezes pipeline progress and retirement. Resume continues
the same architectural instruction/effect sequence as uninterrupted execution;
elapsed-time counters and independently running devices may advance while halted.

The ISA is RV32IMA with Zicsr, Zifencei and M/S/U privilege. There is no compressed,
floating-point or vector execution. All eight M operations obey architectural
signedness, divide-by-zero and overflow rules. Natural alignment is required.
LR/SC and the nine word AMOs preserve atomic memory effects; an unsuccessful SC
returns nonzero without a store. A trap has no ordinary register/memory effect.

CSRs implement the Linux/OpenSBI machine and supervisor state, delegation,
interrupt enables/pending state, counters, `satp`, trap vectors and returns.
`misa=0x40141101` reports RV32IMA/S/U and is fixed WARL: writes succeed without
changing the value. Read-only ID and counter-alias writes trap. CSRRS/CSRRC
suppress writes for encoded x0, not a nonzero register containing zero; immediate
forms use their encoded operand. Unknown or insufficient-privilege CSR accesses
trap. The retained checkpoint CSR tests derive expectations from these rules.

`mstatus` resets to zero. MPP supports U/S/M, with reserved encoding 2 legalized
to U. Trap entry saves current privilege in MPP, saves MIE in MPIE, and clears
MIE. MRET restores privilege from MPP, MIE from MPIE, sets MPIE and clears MPP;
it clears MPRV when returning below M. `mtvec` supports direct and vectored mode;
bit 1 is zero. Exception PCs are four-byte aligned. SRET and WFI are legal
privileged operations subject to privilege and TSR/TW policy, rather than the
former M-only checkpoint's blanket illegal-instruction behavior.

Sv32 translates instruction/data requests, with split eight-entry TLBs and a
shared walker. Permissions honor U/S, SUM/MXR/MPRV. Unsupported physical upper
bits, invalid leaf/PTE permissions, superpage alignment and absent A/D bits
produce faults; software sets A/D. `satp` writes and SFENCE.VMA invalidate
translations. Cache hardware is absent. FENCE.I serializes older stores and
flushes pipeline fetch state before subsequent execution.

CLINT provides one clock-driven 64-bit `mtime`, `mtimecmp` and `msip`. Its timebase
is exactly 25 MHz. PLIC provides seven sources and M/S contexts, with UART on
source 1. Priority, enable, threshold, claim and completion own external
interrupt delivery. The 16550 register/FIFO/interrupt model supports Linux's
8250 driver; simulation exposes bytes directly. No physical UART operation is
part of this target.

## Memory, boot and software

[Platform configuration](../../../../../src/nand2linux/cfg/platform.json) owns the
64 MiB flat-RAM capacity, reset/load addresses, clock and external pins. The
RAM capacity fits the DE10-Lite device; actual SDRAM timing and synthesis are
separate work. RAM starts at `0x80000000`, OpenSBI at `0x80200000`, Linux at
`0x80400000`, and the DTB at `0x83ff0000`. The bus admits CLINT at `0x02000000`,
PLIC at `0x0c000000`, and 16550 at `0x10000000`; other addresses fault. Device
windows cannot be fetched. Byte lanes preserve subword stores and load extension.

The simulation wrapper owns RAM and explicit image loading. Product RTL exposes
the memory boundary; it does not contain a simulator RAM or vendor model. The
maintenance port is a DV service; memory writes require reset or acknowledged
halt. Reset does not erase preloaded RAM. An image load requires reset. No
source, build helper or runtime import requires the donor repository.

A reset stub publishes hart ID in a0 and DTB address in a1, then enters OpenSBI.
OpenSBI hands off in supervisor mode to Linux with embedded initramfs and BusyBox.
The [software tool contract](../../../../tools/n2l-linux/SPEC.md) owns fetch, checked
cache import, assembly and executable commands. Upstream sources, images and
compiler output stay under `workdir/`.

## Acceptance

The Python oracle observes ordered firmware/kernel markers and a shell prompt,
then executes `pwd`, `ls`, `mkdir /tmp/n2a`, `ls /tmp`, `cd /tmp/n2a`, `pwd`, and
`ls -la`. It proves creation is visible, cwd changes to `/tmp/n2a`, and the empty
new directory contains exactly `.` and `..`, followed by a stable prompt. Missing,
duplicated, reordered or timed-out checkpoints fail. Assertions remain enabled;
a timeout preserves the console log and last 32 retired PC/instruction pairs.

The heavy tier is bounded at 200 million cycles and 1800 seconds. Focused tests
precede it. [DV](DV.md) maps the superseded checkpoint expectations explicitly.
No shell claim follows from a banner or successful compilation alone.

## Exclusions

The fixed-memory shell composition includes no cache hardware, SDRAM controller,
board boot ROM, VGA, PS/2, packet host transport, vendor IP, Quartus action or
physical FPGA operation. Issue #73 composes the same CPU with a blocking memory
adapter and the separately specified [board memory/boot profile](../../fpga/MAS.md).
It preserves the fixed-memory profile's default behavior and halt/drain contract.
DE10-Lite compatibility here means synthesizable functional RTL, a compatible
memory capacity and 25 MHz contract, not timing closure or board evidence.
