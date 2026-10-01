# Linux on the DE10-Lite

## Current character/font-memory captures

![Linux sequential memory-derived digital reconstruction](linux-vga-text.png)

![Two actual sampled Linux memory-derived reconstructions](linux-vga-text-sampled.gif)

Sequential memory-derived digital reconstruction; not an atomic raster or photograph.

These two actual DE10-Lite captures use the qualified image003 Linux6.12.109
and programmed SOF `aa76a737…e4325d`. Each pass reads2400 character bytes,
4096 actual font bytes and controls. The helper's two stable samples are
64.010240ms and69.504160ms acquisition spans; STATUS may vary and is not a
raster-frame identifier. The two captures differ in890 cells. Genuine console
command/status text and the second capture's `ls /` listing are preserved;
there are no host overlays or substituted glyphs.

The reviewed helper exits0, metadata/hash checks and strict raw-body base64
retrieval each completed below their prospective30s bounds. Font memory matches
the actual loaded image's bit-reversed Linux VGA8x16 font. Independent review
compared every decoded PNG/GIF pixel against the raw samples. Both assets are
640x480 and total17756 bytes; the GIF has exactly two1000ms editorial samples,
looping indefinitely, not measured physical FPS. Digital IRGB is mapped exactly
to RGB8 without smoothing or monitor-color calibration.

[Sanitized capture provenance](linux-vga-text-provenance.json) records exact
source, loaded-artifact, raw-capture, operation-timing, font, RGB and media hashes.
[Linux font source and GPL notice](LINUX-FONT-NOTICE.md) accompany these assets.
The [capture contract](../../tools/n2l-capture/SPEC.md) retains quiet-writer,
sequential/ABA/tearing and cross-clock limitations. Successful decoding does not
prove atomic raster sampling or physical refresh behavior and does not replace
#108 throughput/input acceptance. Earlier failed attempts and wrapper results
remain failures; separate actual artifact and receipt reviews qualify these captures.

## Historical webcam and UART evidence (#85)

The following unchanged evidence concerns the earlier deployment, not image003.
Destination-built nand2linux booted Linux6.12.109 on the real DE10-Lite with the
cached CPU/MMU/TLB/SDRAM/VGA composition. The requested filesystem command
sequence was demonstrated over UART. These historical images do not supply
ASCII text-memory evidence; the current captures above supply that separate result.

## Webcam photograph

![Actual Linux VGA monitor, one webcam still](linux-vga-camera-004.png)

One owner-authorized, no-audio webcam frame after the final checked command.
The dim, oblique photograph shows the monitor's Linux console, including the
file contents, listing and final directory/prompt. Original640x360 PNG bytes
are unchanged: no crop, enhancement or reconstruction. It is qualitative
physical-display evidence, not an atomic text-memory or framebuffer capture.
Root inspected privacy and legibility before approving promotion.

## UART replay

![UART transcript replay, time compressed, not VGA recording](nand2linux-uart-replay.gif)

This is a typeset replay of selected retained UART receive bytes from the actual
boot and commands, not a VGA recording, framebuffer image or real-time display
rate. All12 frames say UART REPLAY/TIME COMPRESSED/not a VGA recording;
frames1,8,12 are explicitly marked editorial summaries. It loops over37.5s:
3500,2500,2500,3000,3000,2500,3500,3000,3000,3500,3500,4000ms.
The load002 operation alone took728.853s; replay time is presentation time.

Raw NUL is shown as `<NUL>`; received echo wrapping and BusyBox color controls
remain represented. Omitted kernel-log ranges and additional presentation
wrapping are labelled. A fixed12-color palette, no dithering, and DejaVu Sans
Mono12px were used with Pillow10.2.0. Independent review verified every decoded
GIF frame against its retained source PNG and reproduced the exact GIF bytes.
This promotion copies the reviewed GIF; it does not regenerate it.

## Demonstrated commands and preserved failures

| Command | Retained observation |
|---|---|
| `pwd` | `/`, status0 |
| `ls` | Root entries checked against the built initramfs, status0 |
| `mkdir /tmp/n2a-proof` | Status0 |
| `cd /tmp/n2a-proof` | Status0 |
| `pwd` | `/tmp/n2a-proof`, status0 |
| `printf 'nand2anything FPGA Linux\n' > proof.txt` | Status0; later content/size checks confirm it |
| `cat proof.txt` | Exact25-byte payload `nand2anything FPGA Linux` plus newline, status0 |
| `ls -la` | Dot/dotdot and regular25-byte `proof.txt`, status0 |
| final `pwd` | `/tmp/n2a-proof`, status0 and fresh expected prompt |

The combined proof spans load002, console003 and console004 in a root-attested
uninterrupted boot epoch. **Load002 remains FAIL:** its strict checker rejected
the80-column echo wrap on command06. **Console003 remains FAIL:** its strict
normalizer rejected BusyBox's redundant `ESC[0;0m` on command08. Independent raw
audits establish the command effects/statuses without altering those results.
Console004 passed only the final fresh directory check and clean close
(5.3696s,78TX/156RX bytes). No single all-PASS run is claimed.

## Source and artifact provenance

[Sanitized provenance](provenance.json) contains full hashes, retained-run
identities, frame source byte ranges and review pins. No raw UART logs or local
machine paths are included. The runtime source is cached checkpoint
`20524c69d7eb0116af24b863ca062254e6128e00`, donor reference
`45c50549943d6bebe51b252e7c2bd29fd5ade04c`. Native execution used46 identical
tracked inputs at`968d1584d74773a61310b7c4f0c791b3043b7e3c` plus the generated
ROM. Text-only documentation checkpoint`921ae917b55eb39c4ea3692b567c50575ab099f4`
changes no runtime hardware/software bytes; its loader DV-doc pin is an explicit
metadata-only update, not a native or simulation rerun.

| Artifact | SHA256 |
|---|---|
| Webcam PNG | `0eacf1a284f16863b5389c1812a08872e08c1b38918b8b01b860c9aff37d2996` |
| UART GIF | `6cf264c1f1213a0889251ba876346bb63e8dd2a9f57c9c112fa2d0903052a832` |
| Loaded SOF | `d7a67c2ef15c4f0408e39c02cf5f271bb5f372195d0312a68c175fdb8a0fe115` |
| Linux Image | `3cd7b81dcd45d106048c1f333d273767a450341f45439b0ade6d62a31584c202` |
| OpenSBI fw_jump | `e0a88a99c74e51b10b19be1f06790d3e4a4a53a1727247702e6741bfc77861f0` |
| DTB | `5e8bef0c0780d8e7bca84aa57d26cf529f50395c0bf086e2695ea070f9b4a50e` |

The21,750,432 padded bytes were independently read back before the explicit
boot handoff. CPU/CLINT/controller12.5MHz, pixel25MHz; SRAM programming only,
no CFM write. Quartus reported0errors/91warnings, but its original wrapper
remains exit1 for an exact reviewed QSF metadata suffix change. Separate timing
collection exited0; independent review found all1764 requested paths positive
(minimum0.139ns), with the documented CDC/electrical/board-interface limits.
Do not relabel that wrapper failure or infer exhaustive cache/TLB coverage.

## Scope and notices

Text001 returned status1/no data; text002 timed out at60s with target state
unknown. Neither supplies a valid grid. Issue85's accepted text-only outcome
does not require font-memory acquisition or a new capture kernel, but genuine
text values remain required. The [cached DV contract](../../src/nand2linux/platform/DV.md)
retains its evidence-mapping obligations. Final current-head review and issue
acceptance are still pending; issue87 owns the separate reusable readout tooling.

The replay uses [DejaVu/Bitstream Vera notices](DEJAVU-NOTICE.txt), with exact
font/license pins in provenance. No font binary or donor source is bundled with
these media. Donor-code provenance remains owned by the
[cached source provenance](../../src/nand2linux/history/PROVENANCE.md).
The [media policy](../../bkm/bkm_devops.md#output-and-evidence) permits only these
two reviewed Linux assets and their sanitized provenance/notices.
