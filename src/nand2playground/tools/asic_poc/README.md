# n2p ASIC flow playground PoC

Throwaway proof that the pinned open toolchain from #582 can take a real
nand2playground block to GDS. Not the production flow; that lives in
`tools/asic/` under #582.

- Design: `n2p_c2c_link` (`rtl/c2c/`), self-contained apart from
  `n2a_cdc_bit_sync`; no memories, no vendor IP.
- Platform: sky130hd, ORFS tag `26Q2` (`036d106`), 10 ns clock, 15% utilization.
- Tools: OpenROAD 26Q2, Yosys 0.62 + slang, KLayout 0.30.8 (`tools/asic/toolchain.nix`).

## Run

```sh
git clone --filter=blob:none --no-checkout --depth 1 --branch 26Q2 \
  https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts ~/n2a-orfs-poc
cd ~/n2a-orfs-poc
git sparse-checkout set --no-cone '/flow/*' '!/flow/platforms/*' '!/flow/designs/*' \
  '/flow/platforms/common/' '/flow/platforms/sky130hd/' \
  '/flow/platforms/sky130hs/rcx_patterns.rules'
git checkout 26Q2
src/nand2playground/tools/asic_poc/run.sh   # from the repo; needs GNU time (/usr/bin/time)
```

Results land in `workdir/asic-poc-n2p/orfs/`.

## Results (2026-10-14, 8 vCPU box)

| Metric | Value |
| --- | --- |
| Generic Yosys cells | 128 (60 flops) |
| sky130hd cells after synthesis | 182, 2017 um^2 |
| Timing at 10 ns | WNS 0.00, TNS 0.00, worst slack +6.16 ns |
| Detail-route DRC | 0 violations |
| Full flow runtime | about 1 min |

![layout](layout.png)

## Gotchas

- ORFS needs `/usr/bin/time`.
- The sparse checkout also needs `platforms/common`, and the
  `sky130hs/rcx_patterns.rules` file that sky130hd symlinks to.
- At 30% utilization, detail routing got stuck on 6 metal-spacing violations.
  15% routes clean.
