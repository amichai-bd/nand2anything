# Fetch-BTB capacity study (#364)

## Question and method

[#364](https://github.com/amichai-bd/nand2anything/issues/364): is a larger
[fetch BTB](core/HAS.md#fetch-branch-target-buffer) a useful step toward the
four-raster target of [#349](https://github.com/amichai-bd/nand2anything/issues/349)
at 25 MHz? Only `BTB_ENTRIES` varies (cap lifted from 256 to 2048; boundaries
verified at 0, 256, 512, 1024 and 2048 in the [core DV](core/DV.md#fetch-btb-capacity)).
Rule: the smallest size with matched deterministic busy-cycle gain ≥0.5% and
no production regression, else 256.

Base `672fa07` with `BTB_ENTRIES_DEFAULT` per size; Verilator 5.052,
riscv64-unknown-elf-gcc 13.2.0 (`-O2`, engine LTO), SDRAM, full geometry, two
gameplay frames:

```text
python3 src/nand2doom/tools/n2d_perf.py --backend sdram --variant deterministic --frames 2 --game-state --output workdir/perf/btb<N>-deterministic
python3 src/nand2doom/tools/n2d_perf.py --backend sdram --variant production --frames 2 --game-state --output workdir/perf/btb<N>-production
```

Deterministic image SHA-256
`2d19a084865ce893ffbf86499548d0db1f2642d56e6c863b46eb6c2956e25a9a`;
production `fd0ffbfafa87d51d731f08c7307ae9559890a1bcd856a41810c43ed91f781cbc`
(399,416 bytes, the [#370](performance-wall-loop-370.md) firmware). Busy
clocks are the interval minus polling spin
([#368 correction](performance-demand-prefetch-348.md#useful-work-correction-from-368)).
Simulation only.

## Matched deterministic comparison

Every size renders identical state: tic/maketic/leveltime 6/8/6 and 8/10/8,
PRNG 55, RNG 70 and 72, framebuffer `53dfbd59` / `1f829633`, VGA `d4cec909` /
`d543db15`, scene `9da80229` / `516470a8`; every interval 2,100,000 clocks.

| Entries | Busy frame 1 / 2 | Mean gain vs 256 | Mispredict refill (84) / frame | Predict bubble (83) / frame | Branch mispredicts (79) / frame | Projected M9K |
| ---: | --- | --- | ---: | ---: | ---: | ---: |
| 256 | 1,788,858 / 1,709,276 | — | 38,997 | 3,114.5 | 19,498.5 | 1 |
| 512 | 1,783,708 / 1,704,263 | 5,081.5 (0.291%) | 35,549 | 2,168.5 | 17,774.5 | 2 |
| 1024 | 1,779,286 / 1,699,576 | 9,636.0 (0.551%) | 33,165 | 1,480.5 | 16,582.5 | 4 |
| 2048 | 1,778,032 / 1,698,215 | 10,943.5 (0.626%) | 32,251 | 1,302.5 | 16,125.5 | 8 |

Capacity removes capacity and conflict misses of taken forward branches and
indirect jumps; `ifetch_miss` also falls (35,227.5 → 32,841.5 clocks/frame at
1024). No size shows a stale prediction (93). Above 1024 the remaining
mispredicts are mostly direction errors.

## Production qualification

| Entries | Frame interval 1 / 2 | Rasters | Busy frame 1 / 2 | Frame 1 margin vs 1,680,000 | End state frame 1 / frame 2 |
| ---: | --- | --- | --- | ---: | --- |
| 256 | 2,100,000 / 1,680,000 | 5 / 4 | 1,793,421 / 1,680,000 | -113,421 | 8/8/8, RNG 72 / 8/11/9, RNG 73 |
| 1024 | 2,100,000 / 1,680,000 | 5 / 4 | 1,759,679 / 1,680,000 | -79,679 | 8/8/8, RNG 72 / 9/11/9, RNG 73 |
| 2048 | 2,100,000 / 1,680,000 | 5 / 4 | 1,758,216 / 1,680,000 | -78,216 | 8/8/8, RNG 72 / 9/11/9, RNG 73 |

All pass with framebuffer `53dfbd59` / `1f829633`. The state-matched first
frame saves 33,742 busy clocks (1.88%) at 1024; frame two's state differs, so
it is not equal-work evidence. No regression; the four-raster target is
**not met** (79,679 clocks short).

## Decision

**1024 entries** on both boards: the smallest size ≥0.5% (0.551%) with no
regression. The original rule (within 1,000 clocks of the best) would pick
2048, but the authorized rule and four fewer M9Ks on a DE10-Lite with 8 left
decide 1024; deterministic runs are exactly reproducible and production frame
one confirms the direction.

## Resource cost

Quartus Prime 25.1std.0, 25 MHz, fitter seed 1, base `0b3f88f` (n2d sources
identical to `672fa07`) versus the 1024-entry branch:

| Fit | DE10-Lite 256 | DE10-Lite 1024 | DE2-115 256 | DE2-115 1024 |
| --- | ---: | ---: | ---: | ---: |
| Logic elements | 25,954 | 25,895 | 27,765 | 27,715 |
| M9Ks | 171 / 182 | 174 / 182 | 317 / 432 | 320 / 432 |
| BTB table bits / M9Ks | 9,216 / 1 | 36,864 / 4 | 9,216 / 1 | 36,864 / 4 |
| Worst system-clock setup slack | 4.179 ns | 4.294 ns | 7.083 ns | 6.387 ns |
| Worst hold slack (all clocks and corners) | 0.146 ns | 0.133 ns | 0.149 ns | 0.145 ns |

The 1024x36 table is four SDP M9Ks (8 of 182 left on the DE10-Lite); LEs do
not grow; slack moves with placement, not BTB paths. Both DE2-115 fits pass
the full gate. Both DE10-Lite fits (base included) stopped only on the
`RESET_N` standard spelling (`3.3 V Schmitt Trigger` reported vs
`3.3 V SCHMITT TRIGGER` reviewed), since normalized by the
[AN447 gate](fpga/HAS.md#report-gate); every other check passed.
