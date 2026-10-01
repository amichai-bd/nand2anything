# nand2linux migration manifest

> **Historical record (#102 E3).** Moved verbatim from `wiki/src/nand2linux/migration.md`; describes the recorded pre-consolidation execution or transfer record. Not a current specification: the canonical pages are `platform/`, `fpga/` and `rtl-layout.md`. Only relative links were re-resolved.

## Issue #85 display boundary

The [display contract](display/HAS.md) selects the same immutable local donor
`bbc0bfbd83093fdb63f22290c207e64297057056` for VGA lane/layout/scanout reference.
Per-file source hashes and adaptations are in the provenance manifest below.
The donor's `PROVENANCE-n2l_vga.md` at that exact pin has SHA256
`ce54f28f006dab8077dbd5863126c5aa1302d9b407d6f800a4e0a7955184401a`.
It records the owner-authored predecessor implementation's text/font/graphics
and MAX 10 lane ancestry;
its moving `git log` command is not used as an import pin. No additional
ancestor blob or font asset is imported. Owner authorization applies to these
files; the SDRAM Mafia MIT notice does not license unrelated display material.

The destination supplies acknowledged pixel settings, coherent capture and an
original strict host decoder. Donor unlocked sysfs/dump/render helpers are not
imported. The later `9b6eb19b5a45eb863988929bb55b979b7e15dca8` delta leaves
these three RTL sources unchanged; optional PS/2 and donor simulation budgets
do not change this selection. The destination kernel driver/recipe integration,
exact kernel font source/license, scheduled RTL/synthesis gates and physical
evidence remain issue #85 delivery work. The host decoder's synthetic results
do not claim those gates are complete.

## Authority and selected source

[Issue #60](https://gitlab-master.nvidia.com/ncd/ncd-agentic/sara/sara_sv/nand2anything/nand2anything/-/issues/60)
owns the real interactive filesystem-shell outcome. Owner directive
[note70096978](https://gitlab-master.nvidia.com/ncd/ncd-agentic/sara/sara_sv/nand2anything/nand2anything/-/issues/60#note_70096978)
explicitly authorizes copying/adapting owner-authored Linux baseline Linux RTL,
software, tools and build flows into this repository. The firstmate approved
bounded prerequisite integration within that same issue, including replacement
of the former Doom execution dependency. The original shell acceptance and
25 MHz/assertion requirements remain unchanged.

| Source fact | Value |
| --- | --- |
| Repository | owner-authored Linux baseline |
| Selected committed revision | `5254b07f38651d1b61283fe31924c7e6ba97cc52` |
| Transfer method | Read committed Git blobs only; donor checkout remains read-only. |
| Root license | No blanket third-party license is inferred. Owner-authored material is adapted under the explicit #60 permission. |
| Per-file authority and hashes | [Project provenance](../../../../src/nand2linux/cfg/provenance.json) records source path, immutable commit, original SHA-256, destination and adaptation. |
| Third parties | Preserve compatible upstream licenses/notices; no third-party relicensing, vendor IP, or Mafia source is included in #60. |

The earlier #40 inventory used `e8084fb072bef2ffcdcd374b76db0ee9195e82be` and a
rewrite-only policy; #61 separately adapted the CSR access header. Those are
historical baselines, not current mandates to rewrite or share Doom's datapath.
Their earlier manifests remain in Git history. #61's retained software-header
provenance remains in [sw/PROVENANCE.md](../../../../src/nand2linux/sw/PROVENANCE.md).
This page and the platform HAS/MAS supersede the former shared-datapath mandate
for the bounded #60 implementation.

## Replacement and integration boundary

One project-owned `n2l_cpu` replaces `n2l_machine_core` and its dependency on
Doom execution. No duplicate Linux core is retained. The common RV32 register
file remains the storage owner; Linux owns forwarding around it. Doom source,
Doom address policy and Doom architectural behavior are unchanged. The
[cross-project ownership page](../../riscv/ownership.md) continues to own candidate
promotion rules, not a required common whole-core architecture.

| Selected source capability | Destination/action | Verification owner |
| --- | --- | --- |
| Integer pipeline, M unit, A unit, CSR/privilege, Sv32/TLB | Adapt under `src/nand2linux/rtl/`; retain only reachable package declarations; use common assertion/flop vocabulary. | Platform machine and extension vectors. |
| Register file | Common-replace storage; project forwarding adapter. | Common consumer and pipeline dependency checks. |
| SoC/bus, CLINT, PLIC, 16550 | Adapt Linux-only wiring and devices under project RTL; omit packet UART, cache and board branches. | Platform register/interrupt/boot checks. |
| Flat RAM and console observation | New simulation-only public-port wrapper under `dv/platform/`; no legacy testbench framework. | Python image, retire, console and watchdog checks. |
| Reset stub and DTS | Adapt local stub and input template under project software. | Compiler/DTC version, round trip and load-region checks. |
| Buildroot external recipe | Copy exact committed configuration bytes; upstream source/binaries remain external. | Recipe digest and artifact-hash validation. |
| OpenSBI/Buildroot/image tooling | Small project-owned Python implementation of selected pinned build/cache/assembly behavior, not a legacy-builder copy. | Host failure tests and actual local assembly. |

`n2l_checkpoint_top` runs the same core with the former zero reset vector and
1 KiB aperture, preserving bounded machine programs and fault addresses. The
standalone flat-bus and common-consumer tests remain. The
[platform DV mapping](platform/DV.md#checkpoint-reconciliation) accounts for each
superseded M-only/MISA/WARL expectation and preserves architectural coverage.

## Prerequisites and completion gates

Migration orders 3–14 needed for the shell are now bounded implementation
prerequisites inside #60: RV32M/A and CSR/traps, M/S/U/delegation, CLINT,
Sv32/TLB, PLIC, 16550, the memory map/DTS, OpenSBI, Buildroot and early Linux boot.
They are no longer separate rewrite-only blockers. The TLB is part of the
selected core; cache hardware is absent. Independent performance tuning is not
included merely because source exists in the donor.

The delivery gates are focused Python units, retained common/flat-bus and
machine checkpoints, extension/device checks, then the asserted bounded
filesystem shell. Linux must execute `pwd`, `ls`, `mkdir`, `cd`, a second `pwd`
and `ls -la` with independently checked outputs and a stable prompt. Firmware
banners, simulation compilation and historical donor captures do not satisfy
that outcome. The exact commands, scope, failure behavior and time bounds are
owned by [platform DV](platform/DV.md) and the
[software tool specification](../../../tools/n2l-linux/SPEC.md).

## Exclusions and follow-up boundaries

#60 excludes cache hardware, SDRAM, board boot ROM, VGA/PS2, serial packet
transport, vendor IP, Quartus and all physical access. The following separable
proposals are tracked for firstmate issue assignment in #60:

- DE10-Lite memory/boot integration is now owned by #73 and its
  [board profile](../fpga/HAS.md), including the approved 12.5 MHz clock,
  SDRAM/boot-loader/top adaptation, common reset/PHY, constraints and bounded
  Verilator tests. Synthesis and physical execution remain separately
  scheduled gates; this boundary description grants neither.
- VGA/PS2 Linux console: common raster/receiver with project-owned text/pixel
  storage and input policy, tested through deterministic frame/key behavior.
- Cache evaluation: compatible licensed source with retained notices,
  atomics/coherence/byte-lane/FENCE.I tests and asserted shell A/B measurements.

No unassigned proposal expands the shell branch. New issues must establish their
own source/license boundary, consumers, acceptance and resource scheduling.

## Issue #73 source integration

The [source integration contract](https://gitlab-master.nvidia.com/ncd/ncd-agentic/sara/sara_sv/nand2anything/nand2anything/-/issues/73)
selects donor `bbc0bfbd83093fdb63f22290c207e64297057056` for a per-file delta
audit against the #60 pin above. It does not repin unchanged #60 files.
The `issue73_audit` and transferred-file entries in
[provenance.json](../../../../src/nand2linux/cfg/provenance.json) retain exact
old/new source hashes, authority and disposition.

| Capability | Disposition |
| --- | --- |
| Donor memory controller, caches, merging write buffer | Omitted; new cacheless blocking adapter captures ownership and registered completion. |
| BL8 SDRAM controller/package | Adapted with full [Mafia MIT notice](../../../../src/nand2linux/rtl/LICENSE-MAFIA), copyright 2022 Amichai Ben-David. Direct donor pin and transitive `fpga_mafia` upstream `0939fe7586f472942f64003c26048e1bf37e5c85` source/hash chain are retained per file. No blanket root-license authority is inferred. |
| UART PHY | Per-file owner-authorized adaptation; common resettable RX synchronizer and continuous-frame TX completion behavior. |
| Boot ROM, word adapter, N2A1 loader and host preparation | Original destination implementation; no donor runtime imports, compressed protocol or prebuilt donor image. |
| Atomic/MMU changes | Original functional backend-wait reconciliation authorized in #73; no donor timing-only CPU replacement, cache compare retime, P2 or P3 import. |

The pinned cached donor's failed 25 MHz STA and later Verilator-only retiming
are recorded in the [timing disposition](../fpga/MAS.md#timing-disposition).
They establish neither destination timing nor physical success. #85 owns the
destination-produced Linux/SOF and physical UART/VGA delivery; #74 retains
PS/2. Neither optional donor work nor cache performance issue #75 blocks this
source composition. The FPGA specifications own the selected interfaces and
verification; unchanged #60 image pins and halt/output-confinement fixes remain.

The firstmate's later audit through donor
`9b6eb19b5a45eb863988929bb55b979b7e15dca8` found only optional PS/2 integration
and donor-specific SDRAM simulation-budget scaling. Neither is imported:
selected baseline `bbc0bfbd83093fdb63f22290c207e64297057056` is unchanged,
per-file provenance remains authoritative, and destination test bounds and
independent command oracles are not replaced by donor budget/prompt defaults.
The board-only 12.5 MHz exception is a separate explicit owner decision in
issue73, not a new donor pin or inherited destination physical proof.
