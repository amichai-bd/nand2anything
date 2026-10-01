# Exact map-comment provenance renewal (#88)

This is a source-byte qualification decision, not a new lint or behavior run.
Baseline `02661864ba13140fdca1104257b6c926d279ba42` retains its historical
inventory/execution evidence. `n2l_pkg.sv` differs only in the 64-byte map SHA
inside the existing line18 provenance comment. Byte length and every newline
position are unchanged; no token, parameter, assertion, source ordering, target
object, control directive or full-message match changes. The C header and DTS
likewise change only the map SHA comment. The map's existing numerical values
are unchanged; description/status prose now reflects implemented hardware.

The exact old/new package hashes are bound by `test_reset_map_provenance.py`.
That test reverses only the unique known64-byte substitution and must reproduce
the complete historical package hash; arbitrary comments/whitespace/token changes
fail. Admission guards continue hashing full current bytes, not normalized or
stripped comments. Historical controls/raw logs/results remain unchanged.

Each ordered closure below was reconstructed from its actual guard path order
at the baseline and matched its prior digest before renewal. The only changed
path/hash pair is `src/nand2linux/rtl/core/n2l_pkg.sv`; all other pairs remain
identical. The loader guard retains its already qualified assertion-history
projection unchanged. Shared canonical-baremetal consumers inherit the renewed
reset-reservation pins; the disabled-VGA branch pins have no changed member.
Full old/new reproduction evidence lives in the issue workdir/PR handoff.

| Guard | Historical digest | Current digest | Bound pairs |
| --- | --- | --- | --- |
| atomic_boundary_lint | 013463af229254975ef786281bfb1a808ca4bef44d3c7d4c4fba86f34b6f074b | 29eb84792516468e5e5918854c66607f7b8b3b7f976814db2593169641fd89c8 | 5 |
| g2_composed_lint | 013463af229254975ef786281bfb1a808ca4bef44d3c7d4c4fba86f34b6f074b | 29eb84792516468e5e5918854c66607f7b8b3b7f976814db2593169641fd89c8 | 53 |
| host_write_rejection_lint | 013463af229254975ef786281bfb1a808ca4bef44d3c7d4c4fba86f34b6f074b | 29eb84792516468e5e5918854c66607f7b8b3b7f976814db2593169641fd89c8 | 52 |
| mc_g3_lint | 013463af229254975ef786281bfb1a808ca4bef44d3c7d4c4fba86f34b6f074b | 29eb84792516468e5e5918854c66607f7b8b3b7f976814db2593169641fd89c8 | 9 |
| mmu_epoch_lint | 013463af229254975ef786281bfb1a808ca4bef44d3c7d4c4fba86f34b6f074b | 29eb84792516468e5e5918854c66607f7b8b3b7f976814db2593169641fd89c8 | 6 |
| reset_reservation_lint | 013463af229254975ef786281bfb1a808ca4bef44d3c7d4c4fba86f34b6f074b | 29eb84792516468e5e5918854c66607f7b8b3b7f976814db2593169641fd89c8 | 52 |
| sdram_board_lint | 013463af229254975ef786281bfb1a808ca4bef44d3c7d4c4fba86f34b6f074b | 29eb84792516468e5e5918854c66607f7b8b3b7f976814db2593169641fd89c8 | 7 |
| sdram_g3_lint | 013463af229254975ef786281bfb1a808ca4bef44d3c7d4c4fba86f34b6f074b | 29eb84792516468e5e5918854c66607f7b8b3b7f976814db2593169641fd89c8 | 7 |
| vga_bus_lint | 013463af229254975ef786281bfb1a808ca4bef44d3c7d4c4fba86f34b6f074b | 29eb84792516468e5e5918854c66607f7b8b3b7f976814db2593169641fd89c8 | 12 |
| uart_oe_registry | 013463af229254975ef786281bfb1a808ca4bef44d3c7d4c4fba86f34b6f074b | 29eb84792516468e5e5918854c66607f7b8b3b7f976814db2593169641fd89c8 | 5 |
| loader_lint / CLOSURE_SHA | 587cd3b1223d5783f0cd5d43d9006592ef12299e4b4848275601342271fbf8bf | 509443860c6c91e93dede7c30006307d420906f1f6bdb7072e7d1938fedc8c65 | 52 |
| warm_rom_lint / CLOSURE_SHA | ce807bd01d40e346bb78e851d948cd3782e84306bb9e1c932c530179fb4e2223 | dd6427e4111dc27fd811ed69933a7c48ce4560f4d215fb0c319847c4b9dcf26d | 53 |
| warm_consumers_lint / CLOSURE_SHA | 08e36445268f2f3baedcb37df635cf0396a8bb92cf0d80b0a3f8dc3b4770940c | 1693d2b9862109b2722038b87d85ce4fdb214b224940b4a1c70d7c96a3124a04 | 53 |
| ps2_bus_lint / CLOSURE_SHA | 01785ba2ed71c9a938f2537259570aefe82cb4ceb5f756288a7b7d99082a0b61 | a0a91fd0bf2b1d27934417107ed324279d9620c336242eb9d2f20c0d3cf33312 | 11 |
| software_console_lint / CLOSURE_SHA | 3edbe42fde57112dc431151ee7e38fbe56a8d26bc730a96c3266af6ef91e9d7c | 2b25731664b538a0b096b3f4c90cd898d0082873ffaea4a5c3777007ff054bb2 | 53 |
| rtl_paths / WARM_SOC_CLOSURE_SHA256 | 3baea968f3ead39d78480411c466da4a80f4775d715944116bab2d95507442aa | ee77cca69150b5909660178e5837ad0d77a3590e358cab64e88a07a793b55008 | 52 |
| rtl_paths / ROM_LINT_CLOSURE_SHA256 | ee148609a3e070ee9d5bdcbba022de201360de06cee21c9dd7c027102a4b15bd | b6f9ab21161c3a8916611ec9d3f6b289af06d7e08d7da82bf367c449bd389f06 | 53 |

This source-only renewal does not relabel any old execution as a new-head run,
qualify a deployed FPGA image, or admit new warnings. The old console-loader
SOF/ROM/kernel and qualified protocol provenance remain immutable; only its
current layout-source equality hash follows the descriptive map correction.
