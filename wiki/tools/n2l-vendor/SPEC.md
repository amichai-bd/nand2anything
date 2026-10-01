# Offline source preparation

`python3 src/nand2linux/tools/vendor_inputs.py verify` checks the manifest,
source revisions, complete download set, hashes, sizes and confinement.
`stage --output workdir/<fresh-name>` (canonical recipe; a `--profile` selector is refused as retired) verifies
inputs before creating output, clones local public bundles at their pins,
removes their temporary origin, verifies source, copies original download bytes
and writes the existing input-manifest shape. It invokes no network, compiler,
simulator or device. Git subprocesses are bounded. Failures stop and preserve
the attempt. Existing output, symlink escape, traversal, changed pins,
missing/corrupt inputs and LFS pointer placeholders are rejected. Builds remain
separate under the [Linux build contract](../n2l-linux/SPEC.md).

Checks cover real source staging and synthetic corruption, missing files,
duplicate/traversal outputs and source pin changes. Source availability does
not establish a fresh software build or physical proof.
