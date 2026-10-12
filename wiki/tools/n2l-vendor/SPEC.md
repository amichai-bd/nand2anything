# nand2linux offline source preparation

A complete GitHub checkout with LFS objects supplies the pinned public software
for the Linux recipes with no private checkout or network fetch, preserving
upstream licenses, source identities and profiles; no prebuilt kernel, rootfs
or toolchain is imported. Builds follow the [Linux build contract](../n2l-linux/SPEC.md).

## Command line

| Command | Behavior |
| --- | --- |
| `python3 src/nand2linux/tools/vendor_inputs.py verify` | Checks the manifest, source revisions, complete download set, hashes, sizes, confinement. |
| `stage --output workdir/<fresh-name>` | Canonical recipe (`--profile` refused): verifies inputs before creating output, clones local public bundles at their pins, removes the temporary origin, recreates the pinned release tag (`tag` in `src/nand2linux/cfg/platform.json`) as an annotated tag at the pinned commit dated with its committer stamp (`git describe` must print it), verifies source, copies original download bytes, writes the input-manifest shape. |

No network, compiler, simulator or device; git subprocesses are bounded;
failures stop and keep the attempt. Existing output, symlink escape,
traversal, changed pins, missing or corrupt inputs and malformed or mismatched
LFS pointers are rejected.

**LFS.** A canonical pointer whose SHA-256 and size match the manifest resolves
to the object in `LocalMediaDir` (`git lfs env`), which must be a regular
non-symlink file under that store with exact size and SHA-256; nothing is
materialized or fetched. Missing objects need `git lfs fetch` (`git lfs
checkout src/nand2linux/sw/third_party` is optional).

**Tags.** Bundles carry only `HEAD`. Buildroot's `setlocalversion` uses plain
`git describe`, so the restored annotated tag prevents the `Buildroot
-g<commit>` fallback; the Linux build's private clone keeps it. The tag is
local provenance, not an upstream signature. OpenSBI's pristine source
describes as `v1.3.1`; its patched build copy excludes `.git`, so
`OPENSBI_VERSION_GIT` stays empty and the firmware prints `v1.3`
([release-tag disposition](../n2l-linux/SPEC.md#release-tag-and-banner-disposition)).

## Tests

Both restored tags with commit/tree identities, clean source validation, tag
preservation through the Buildroot clone, identical download bytes, synthetic
corruption, missing files, duplicate/traversal outputs, pin changes, and
shared-store pointer resolution with absent, corrupt, mismatched and symlinked
objects. Source availability is not a fresh build or physical proof.
