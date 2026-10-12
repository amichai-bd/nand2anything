# Wall-loop traffic study (#370)

## Scope and baseline

[#370](https://github.com/amichai-bd/nand2anything/issues/370) allows at most
two native software screens on base `a75895c245d6ba1fd311cb2a7d00e5d388d379a9`
(#368 / PR #369) at 25 MHz, full quality and real-time scheduling; no RTL,
clock, compiler-profile or physical change. The
[software HAS](software/HAS.md#wall-loop-global-contract) owns the contract
and the [software DV](software/DV.md#wall-loop-consumer-state-equivalence) its
checks.

Firmware `da512254bfb83c9a7d4312fc0b8bc6fc8f53fb8f445d1e72e4da931ed843e15c`
(399,440 bytes), GCC 13.2.0 `-O2`/LTO, Verilator 5.052, production SDRAM:
intervals 2,100,000 / 1,680,000, spins 295,897 / 0, useful 1,804,103 /
1,680,000, reproducing #369 (frame two gametic/leveltime 8, maketic 11; the
older #368 frame two is not matched work). Poll range [0x33168,0x33174);
profile polling 295,900 / 12 clocks after the Resume offset 130,574.
`R_StoreWallRange` with inlined `R_RenderSegLoop`: 523,213 clocks, 396,468
instructions, 111,374 loads and 54,794 stores over both frames; the mean
261,606.5 clocks (~15% of useful work) is a ceiling, not a gain.

## Callback and ownership audit

Engine archive `1bd3f7f26220494159a38d71f2847ec81b58d6bbd7c7c8d81b08993018001148`,
revision `dcb7a8dbc7a16ce3dda29382ac9aae9d77d21284`, GPL-2.0-or-later.

- `r_segs.c` alone references the wall controls, index, fractional edges,
  scale and steps. `R_StoreWallRange` initializes them before its single loop
  call; `R_RenderMaskedSegRange` is a later owner, not a reentrant callback.
- `R_GetColumn` and its composite/cache/zone closure read texture tables and
  may populate or purge texture memory but never touch wall controls.
- Column drawers consume `dc_*`; fuzz/translated variants change only their
  own draw state and are selected later for sprites. No arbitrary callback
  or interrupt consumer of wall globals exists.
- Candidates keep every original publication: `rw_scale`, `topfrac`,
  `bottomfrac` after stepping, `rw_x` on increment, `pixhigh`/`pixlow` before
  callbacks; final values equal upstream, including zero iterations.

## Candidates

The baseline loop bottom [0x12268,0x122a8) reloads seven globals and stores
four per column.

| Candidate | Source | Locals | Matched frame-one useful clocks | Result |
| --- | --- | --- | ---: | --- |
| Baseline | | | 1,804,103 | |
| One | `967f194` | Eight lifetimes | 1,800,574 (−3,529) | Both end states match; stack spills (function 3,548 → 3,632 bytes) |
| Two (selected) | `b965cca` | Index plus three accumulators; steps and stop stay global | 1,793,421 (−10,682, 0.592%) | Function 3,524 bytes; frame two leveltime 9 / RNG 73 vs 8 / 72, so not equal work |

Both keep five/four rasters and scene/frame CRCs; frame one remains 113,421
clocks above #349's 1.68 M. Both fixed-time comparisons match all 38 CRC and
fourteen-field snapshots with the
[pinned #368 helper](https://github.com/amichai-bd/nand2anything/issues/368#issuecomment-6053407578)
and its alignment controls.

## Preceding physical result

Reviewed #369 on the board (approved `699638b`, integrated `a75895c`, the
firmware above, 25 MHz SOF
`eafe3b7519bc31606ca932dab7cb14da168f83428598b61f3e8bfe8322f4935e`): three
120 s no-input windows, submitted FPS 13.0970566–13.1610846, midpoint ~13.129
(+10.3% over 11.903), below 14+. Submitted frames are not counted VGA
presentations; endpoint halts include cold-cache and catch-up effects.
Summary SHA-256 `8267853f8750b7c809f3f7a28c52d69802b96d5da92288e4ef405fb65236c608`.

## Outcome

Twenty production frames repeat #369 exactly:
5,4,5,4,5,4,5,4,5,4,5,4,5,5,4,5,4,5,4,5 rasters, 1,911,000 clocks mean,
13.08215594 simulated FPS: no sustained improvement; the matched frame-one
saving is kept as a modest optimization. Screened
`d7f17df86df2dfb6d691c2fbb3af3eb9c8e652b9c82c16f04c71b901d0acff7b` and final
`fd0ffbfafa87d51d731f08c7307ae9559890a1bcd856a41810c43ed91f781cbc` (399,416
bytes) differ only in the capture identity [237208,237240). Final-image
frames and states reproduce the screen; full and half render oracles, the
three wall tests (2,048 cases) and the 40,000 drawer comparisons pass. Tool
discovery: 338 tests, 333 pass, the same four known Quartus failures and one
#192 zstd skip as base (335 tests). Physical 14+ FPS and #349 remain open.
