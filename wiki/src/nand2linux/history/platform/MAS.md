# nand2linux platform microarchitecture

> **Historical record (#102 E3).** Moved verbatim from `wiki/src/nand2linux/platform/MAS.md`; describes the retained implementation (verification-only under `src/nand2linux/dv/retained/`; its obligations stay listed in `src/nand2linux/cfg/consolidation_map.json` until canonical tests prove retirement). Not a current specification: the canonical pages are `platform/`, `fpga/` and `rtl-layout.md`. Only relative links were re-resolved.

## Composition

`n2l_soc` composes the only Linux pipeline (`n2l_cpu`), `n2l_bus`, CLINT, PLIC
and 16550. The core's decode/execute/control, iterative M unit, atomic unit,
CSR state, Sv32 walker and split TLBs are project-owned adaptations. All live
assertions use common `N2A_` macros. Sequential macros use common definitions;
array updates and hold-history assertions are explicit local sequential logic.

`n2l_regfile` instantiates the common `n2a_rv32_regfile` without modifying it.
Two combinational bypass muxes forward the current non-x0 writeback value when
a source index matches the destination. The common-consumer fixture continues
to prove the unforwarded common storage contract independently.

The source pin and every adapted file's original SHA-256 are in
[provenance.json](../../../../../src/nand2linux/cfg/provenance.json). The selected package
omits unused legacy board/cache declarations. Product RTL has no dependency on
nand2doom source or external donor paths.

## Stage and memory boundary

Fetch uses Q100/Q101, decode/execute Q102, memory Q103 and architectural
writeback Q104. Control qualifies retirement and suppresses effects during
replay, interrupts and traps. Iterative multiplication and division stall until
a result is ready. Privileged CSR serialization preserves counter ordering.

New-fetch readiness and redirect acceptance are separate. While debug halt is
requested but memory is draining, an advancing Q102 redirect updates the fetch
PC and kills the younger word even though no new fetch is admitted. Branch,
trap and refetch redirects are suppressed during pipeline hold, so a frozen
slot redirects once when it advances after resume. Fetch holds its PC whenever
neither an accepted redirect, debug PC reset nor ordinary fetch advance occurs.
An assertion requires every accepted redirect to consume a valid advancing slot.

The default fixed-memory profile ties fetch/data readiness high and memory holds/retry
low. Fetch is a combinational word lookup at the staged word address. Data RAM
reads are registered from the Q103 request and consumed at Q104. Device reads
use the same registered response timing. Byte enables and signedness are
formed by the bus. Physical-access checks occur before issuing the access;
unmapped requests trap rather than modifying RAM or hanging.

The product SoC exposes fetch address/enable, instruction word, data request,
data response-advance enable, host memory request and host read completion.
The DE10-Lite wrapper selects `BLOCKING_MEMORY=1`: instruction-ready comes from
an address-owned response register, and registered backend ownership drives
`backend_wait` plus Q104 memory hold. Default `BLOCKING_MEMORY=0` ignores these
inputs and preserves the fixed-memory profile. Atomic READ/MODIFY and MMU
PTE sequencers hold while waiting, with requests/effects qualified by actual
acceptance rather than held valid. Reset, reservation clear and walker
flush/fetch cancellation retain priority; legacy retry assertions remain.
The [blocking handshake](../../fpga/MAS.md#blocking-handshake-cycles) owns response
lifetime, once-only consumption, cancellation/drain and progress bounds.

`BOOT_MEMORY=1` admits the read-only boot ROM and writable workspace. Physical
decode rejects a ROM store or atomic operation before issuing it. Board UART
uses `FAST_CONSOLE=0` and `UART_PRESCALE=1`; the default simulation console
retains its fast byte interface and prescale 16. The board DT is generated
separately so this difference cannot silently alter the #60 shell image.

The public retire record contains PC/instruction, integer destination effect,
memory effect/address/data/mask, CSR access/write/address/old/new value, trap
cause and executing privilege. Python checks successor PC from the next
retirement; trap values are independently checked through handler CSR reads.
The record is not the old Doom request/response record. No old checkpoint
adapter continues to instantiate a second pipeline.

## Simulation and fixtures

`n2l_sim_top` generates a 40 ns clock, owns a 64 MiB word array, and exposes
all stimulus and observation as top-level ports. `image_path` is a packed
512-byte filename and `image_load` loads word hex only under reset. Runtime
filenames resolve to this worktree's generated output, never a sibling checkout.
Host requests expose byte address/data/mask and NONE/READ/WRITE command, with
IDLE/DONE/ERROR and a raw aligned read word. Writes require reset or acknowledged
halt. A registered console byte/count pair allows event-driven Python collection.
The wrapper captures the last 32 retired PC/instruction pairs for diagnostics.
The public Q104 retirement payload is combinational and commits on the rising
edge. Halt/resume equivalence DV samples it after falling-edge stimulus settles
and before that commit edge, checking each event against the registered retire
count. This includes the first frozen payload committed on resume.

`n2l_checkpoint_top` instantiates that same pipeline with reset PC zero and a
1 KiB RAM aperture to preserve the earlier program/linker and access-fault
fixtures. It changes address policy only. `n2l_flat_memory_bus` remains an
independent common-RAM request/response test fixture; it is not a second Linux
SoC or required by boot.

## Warnings and build behavior

Fatal warnings and assertions are enabled. The cocotb target uses public-depth
one, so VPI exposes only the public wrapper interface. This permits Verilator
to schedule packed internal records by field instead of introducing artificial
combinational cycles through globally public packed structures. Explicit
`unused_record_fields` reductions account for records whose consumers use only
selected fields; there is no global lint suppression. The PLIC claim-range
assertion widens its ID before comparison to retain its invariant without a
constant-width warning. Shared compilation is capped at two jobs.

No cache, SDRAM, physical PHY, reset synchronizer or clock-domain crossing is
instantiated in this single-clock simulation composition. Later board reset/PLL
policy belongs to the FPGA wrapper and must reuse the common primitives.
