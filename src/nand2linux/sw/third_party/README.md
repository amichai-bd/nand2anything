# Pinned public Linux software

These are source inputs, not a prebuilt OS or new board evidence. Development,
adaptations and recipes belong to this GitHub repository. Upstream copyright and
license notices remain intact. No adjacent private checkout is required.

| Input | Identity | License location |
| --- | --- | --- |
| Buildroot | 2025.02.18, `d030e36bbc9669230c015be971b14b6e062cfdde` | [buildroot-LICENSE](buildroot-LICENSE), full source bundle |
| OpenSBI | v1.3.1, `057eb10b6d523540012e6947d5c9f63e95244e94` | [opensbi-LICENSE](opensbi-LICENSE), full source bundle |
| Linux | 6.12.109 | [licenses/linux](licenses/linux), archive `LICENSES/` and per-file notices |
| BusyBox | 1.37.0 | [licenses/busybox](licenses/busybox), archive notices |
| musl | 1.2.6 | [licenses/musl](licenses/musl), archive notices |
| Build tools and libraries | Exact 20-file input set | [licenses](licenses), complete notices within each archive |

The [manifest](manifest.json) pins every byte, size and source commit. Bundles
contain the pinned public source commit and its complete tree, without importing
upstream history into this project's development history. Archive hashes match
the pinned Buildroot package records. Original public source URLs remain in them.

Large inputs use Git LFS **on this GitHub repository**, retaining the 5 MiB regular
Git-file limit. Install Git LFS, then run `git lfs pull`. Pointer text is not
usable source and is rejected by the verifier.

From the repository root:

```sh
python3 src/nand2linux/tools/vendor_inputs.py verify
python3 src/nand2linux/tools/vendor_inputs.py stage --output workdir/linux-local-inputs
python3 src/nand2linux/tools/linux_software.py plan --output workdir/linux-local-inputs
```

Staging uses only local inputs, imports no compiled output, and refuses an
existing destination. Build separately using the owning
[Linux tool contract](../../../../wiki/tools/n2l-linux/SPEC.md) and `--offline`.
There is one canonical recipe; `--profile` selectors are refused as retired (#102).
Installed host tools (Python, make, cpio, compiler prerequisites, DTC, bare-metal
GCC, Verilator, Quartus) are not bundled installations.

Archives retain source notices and build scripts. Local adaptations/configuration
live alongside them under `sw/`, not hidden inside altered upstream archives.
License summaries do not replace per-file terms.
