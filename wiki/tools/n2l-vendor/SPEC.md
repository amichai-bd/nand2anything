# Offline source preparation

`python3 src/nand2linux/tools/vendor_inputs.py verify` checks the manifest,
source revisions, complete download set, hashes, sizes and confinement.
`stage --output workdir/<fresh-name>` (canonical recipe; a `--profile` selector is refused) verifies
inputs before creating output, clones local public bundles at their pins,
removes their temporary origin, recreates the pinned release tag (`tag` in
`src/nand2linux/cfg/platform.json`) as an annotated tag at the pinned commit,
dated with that commit's committer stamp, and requires `git describe` to print it,
verifies source, copies original download bytes
and writes the existing input-manifest shape. It invokes no network, compiler,
simulator or device. Git subprocesses are bounded. Failures stop and preserve
the attempt. Existing output, symlink escape, traversal, changed pins,
missing/corrupt inputs and malformed or mismatched LFS pointers are rejected.
A canonical LFS pointer whose SHA256 and size match the manifest resolves to
the object in `LocalMediaDir` reported by `git lfs env` for that checkout.
The resolved object must be a regular, non-symlink file beneath that store;
its size and SHA256 are checked exactly as for materialized input bytes.
Verification and staging read the shared object without materializing the
worktree or fetching over the network. Staging clones the resolved bundles
and copies the resolved downloads, with the existing output hash check.
Missing objects require `git lfs fetch`; materializing the worktree with
`git lfs checkout src/nand2linux/sw/third_party` is optional. Builds remain
separate under the [Linux build contract](../n2l-linux/SPEC.md).

The bundles carry only `HEAD` (no tags, no parent objects). Buildroot's
`setlocalversion` and OpenSBI's Makefile derive their version from a plain
`git describe`, so without the tag a rebuild embeds `Buildroot -g<commit>` and
`OpenSBI v1.3` instead of `2025.02.18` and `v1.3.1`. The Linux build's private
local clone of the staged source keeps the tag.

Checks cover real source staging and synthetic corruption, missing files,
duplicate/traversal outputs, source pin changes, and shared-store pointer
resolution with absent, corrupt, mismatched and symlinked objects. Source availability does
not establish a fresh software build or physical proof.
