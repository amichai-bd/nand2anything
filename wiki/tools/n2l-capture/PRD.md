# Linux digital-state capture (#79)

Provide a small read-only acquisition artifact and exact offline renderer for
the current canonical VGA text/font hardware. The output is a **sequential
memory-derived digital reconstruction, not an atomic raster or photograph**.
Cells alone and an assumed font/palette are insufficient evidence.

The fixed helper samples controls, visible cells and all font bytes twice.
Host validation rejects unstable/incomplete samples and mismatched qualified
font references. A PNG and exactly two distinct sampled GIF frames must decode
to the exact reconstructed pixels. No private text, invented glyphs, substituted
fonts, lossy colors or real-time FPS claims are permitted.

Reuse existing single-owner Files/child execution or the checked ordinary
console Session path for explicit deployment, capture and retrieval. The latter
requires observed helper exit0, raw-reply-validated base64, exact13120 decoded bytes and guest/host SHA256
equality; it does not waive source, font, loaded-image or publication gates.
No new UART protocol, MMIO server, automatic capture loop or device discovery
belongs here. Neither path substitutes for #108 Files throughput/input acceptance.
Existing cells-only readtext remains unchanged. Helper compilation, target
execution, image identity, capture authorization and tracked-media publication
are separate gates. Issue #79 remains open until actual captures, provenance,
redistribution policy and independent acceptance are complete.

The [SPEC](SPEC.md) owns the binary artifact and rendering contract.
