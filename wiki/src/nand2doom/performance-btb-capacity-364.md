# Fetch-BTB capacity study (#364)

## Question and method

[Issue #364](https://github.com/amichai-bd/nand2anything/issues/364) asks
whether a larger [fetch BTB](core/MAS.md#fetch-branch-target-buffer) is a
useful step toward [#349](https://github.com/amichai-bd/nand2anything/issues/349)'s
four-raster production target at 25 MHz. The direct-mapped, two-bit-counter
table and its 8-bit partial tag are unchanged; only `BTB_ENTRIES` varies.
The parameter cap was lifted from 256 to 2048 and the index, tag, alias-span
and reset-sweep boundaries are verified at 0, 256, 512, 1024 and 2048
entries ([core DV](core/DV.md)).

Selection rule (firstmate-rewritten acceptance on the issue): adopt the
smallest capacity whose matched deterministic busy-cycle gain is at least
0.5% with no production frame-time regression; otherwise keep 256.

Source: base `672fa07` with the cap lifted, `BTB_ENTRIES_DEFAULT` set to each
size. Verilator 5.052, riscv64-unknown-elf-gcc 13.2.0 (`-O2`, engine LTO),
SDRAM backend, full geometry, two gameplay frames, game-state snapshots:

```text
python3 src/nand2doom/tools/n2d_perf.py --backend sdram --variant deterministic --frames 2 --game-state --output workdir/perf/btb<N>-deterministic
python3 src/nand2doom/tools/n2d_perf.py --backend sdram --variant production --frames 2 --game-state --output workdir/perf/btb<N>-production
```

Deterministic image SHA-256
`2d19a084865ce893ffbf86499548d0db1f2642d56e6c863b46eb6c2956e25a9a`;
production image
`fd0ffbfafa87d51d731f08c7307ae9559890a1bcd856a41810c43ed91f781cbc`
(399,416 bytes, the [#370](performance-wall-loop-370.md) final firmware).
Busy clocks are the interval minus the polling spin (the
[#368 useful-work correction](performance-demand-prefetch-348.md#useful-work-correction-from-368)).
These are simulations; no physical FPS is claimed.

## Matched deterministic comparison

Every size passes the harness and renders identical state: game
tic/maketic/leveltime 6/8/6 and 8/10/8, PRNG 55, RNG 70 and 72, framebuffer
CRCs `53dfbd59` / `1f829633`, VGA CRCs `d4cec909` / `d543db15`, first scene
`9da80229` / VGA `516470a8`. Every interval is 2,100,000 clocks.

| Entries | Busy frame 1 / 2 | Mean gain vs 256 | Mispredict refill (84) / frame | Predict bubble (83) / frame | Branch mispredicts (79) / frame | Projected M9K |
| ---: | --- | --- | ---: | ---: | ---: | ---: |
| 256 | 1,788,858 / 1,709,276 | — | 38,997 | 3,114.5 | 19,498.5 | 1 |
| 512 | 1,783,708 / 1,704,263 | 5,081.5 (0.291%) | 35,549 | 2,168.5 | 17,774.5 | 2 |
| 1024 | 1,779,286 / 1,699,576 | 9,636.0 (0.551%) | 33,165 | 1,480.5 | 16,582.5 | 4 |
| 2048 | 1,778,032 / 1,698,215 | 10,943.5 (0.626%) | 32,251 | 1,302.5 | 16,125.5 | 8 |

Capacity removes capacity and conflict misses of taken forward branches and
indirect jumps. Fetch-supply stalls (`ifetch_miss`) also fall, from 35,227.5
to 32,841.5 clocks per frame at 1024 entries, because fewer wrong paths are
fetched into the I-cache. No size produces a stale fetch prediction (93) in
gameplay. The gain flattens above 1024: the remaining mispredicts are mostly
direction errors a larger table does not fix.

512 does not reach 0.5%. 1024 is the smallest size that does; 2048 adds
1,307.5 busy clocks per frame for four more M9Ks.

## Production qualification

| Entries | Frame interval 1 / 2 | Rasters | Busy frame 1 / 2 | Frame 1 margin vs 1,680,000 | End state frame 1 / frame 2 |
| ---: | --- | --- | --- | ---: | --- |
| 256 | 2,100,000 / 1,680,000 | 5 / 4 | 1,793,421 / 1,680,000 | -113,421 | 8/8/8, RNG 72 / 8/11/9, RNG 73 |
| 1024 | 2,100,000 / 1,680,000 | 5 / 4 | 1,759,679 / 1,680,000 | -79,679 | 8/8/8, RNG 72 / 9/11/9, RNG 73 |
| 2048 | 2,100,000 / 1,680,000 | 5 / 4 | 1,758,216 / 1,680,000 | -78,216 | 8/8/8, RNG 72 / 9/11/9, RNG 73 |

All runs pass with no harness errors and framebuffer CRCs `53dfbd59` /
`1f829633`. The first gameplay frame is state-matched: 1024 entries remove
33,742 busy clocks (1.88%) there, more than the deterministic mean because
production frame one runs more tics. Frame two finishes inside four rasters
on every size (no polling); its game state differs (gametic 9 vs 8), so it is
not equal-work evidence. There is no production regression, and the
four-raster target with margin is **not met**: frame one still needs 79,679
fewer busy clocks. #349 remains open.

## Decision

Adopt **1024 entries** as the default on both boards. It is the smallest
size with at least 0.5% matched gain (0.551%) and does not regress
production. The issue's original rule (smallest size within 1,000 busy
clocks of the best) would have picked 2048, which is 1,307.5 clocks better;
the authorized rewritten rule and four fewer M9Ks on a DE10-Lite with 8 left
decide for 1024. Its margin over the threshold is small (0.051 points), but
the deterministic runs are exactly reproducible and the state-matched
production frame one confirms the direction with a larger gain.

## Resource cost

Quartus Prime 25.1std.0, 25 MHz, fitter seed 1, base `0b3f88f` (identical
n2d sources to `672fa07`) versus the 1024-entry branch:

| Fit | DE10-Lite 256 | DE10-Lite 1024 | DE2-115 256 | DE2-115 1024 |
| --- | ---: | ---: | ---: | ---: |
| Logic elements | 25,954 | 25,895 | 27,765 | 27,715 |
| M9Ks | 171 / 182 | 174 / 182 | 317 / 432 | 320 / 432 |
| BTB table bits / M9Ks | 9,216 / 1 | 36,864 / 4 | 9,216 / 1 | 36,864 / 4 |
| Worst system-clock setup slack | 4.179 ns | 4.294 ns | 7.083 ns | 6.387 ns |
| Worst hold slack (all clocks and corners) | 0.146 ns | 0.133 ns | 0.149 ns | 0.145 ns |

The projected three extra M9Ks per board are confirmed by the fits: the
1024x36 table is four simple-dual-port M9Ks, leaving 8 of 182 on the
DE10-Lite. Logic elements do not grow. Timing closes at 25 MHz on both
boards; slack moves by fitter placement, not BTB paths.

Both DE2-115 fits pass the complete `quartus.py` gate. On this host both
DE10-Lite fits, base main included, stop at one electrical advisory whose
spelling differs from the reviewed configuration (`3.3 V Schmitt Trigger`
reported, `3.3 V SCHMITT TRIGGER` reviewed for `RESET_N`); with only that
spelling normalized, every other report gate passes on both, including the
1024-deep BTB RAM requirement.
