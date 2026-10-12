# Demand-priority prefetch measurement (#348)

Separating queued prefetch intent from the held line request gives pending CPU
demand priority; selection on an idle or completing-hit edge also lets a
registered response finish when no new CPU request, maintenance request or
dirty victim is pending. Presented requests stay held until accepted. The
[memory HAS](memory/HAS.md#next-line-prefetch) owns the contract and the
[memory DV](memory/DV.md#prefetch) its checks.

Base `bc87b55b631dcca373ee9f3beae7a84e3d255d13` (#347); IDLE-only screen
`af7cad8b27c5a74c716569669d67248e5f7a8e55`; completing-hit/response screen
`28c2b4a47182077ff7ab46fc48b542eab1aca92e` (selected). Verilator 5.052, full
SDRAM geometry, two gameplay frames, unchanged software, game-state
snapshots; no physical claim.

```text
python3 src/nand2doom/tools/n2d_perf.py --backend sdram --variant deterministic --frames 2 --game-state --output workdir/perf/348-deterministic
```

## Matched deterministic comparison

Image `58b83fa2295de6b4085ca660c3e309b60847e03ddb0fb8cbf3af766451871d1a`.
Each design renders tics/leveltime 6 and 8, maketic 8 and 10, PRNG 55, RNG 70
and 72, framebuffer `53dfbd59` and `1f829633`; intervals 2,100,000 clocks. The
proxy is interval minus request-to-flip time, which overlaps game work (see
the [correction](#useful-work-correction-from-368)).

| Policy | Wait frame 1 / 2 | Original proxy frame 1 / 2 | Mean proxy reduction vs base |
| --- | --- | --- | --- |
| #347 base | 254,300 / 332,696 | 1,845,700 / 1,767,304 | — |
| IDLE-only | 260,726 / 338,814 | 1,839,274 / 1,761,186 | 6,272 (0.347%) |
| Completing hit/response | 262,005 / 339,953 | 1,837,995 / 1,760,047 | 7,481 (0.414%) |

| Mean events per frame | Base | IDLE-only | Completing hit/response |
| --- | --- | --- | --- |
| Launched prefetches | 16,183 | 13,587 | 13,808.5 |
| Useful prefetches | 4,990 | 4,324.5 | 4,341.5 |
| Dropped issued lines | 11,193 | 9,262.5 | 9,467 |
| Canceled queued candidates | not implemented | 2,822 | 2,597.5 |
| Deferred candidate clocks | not implemented | 87,785.5 | 67,496 |

Issues count offered held requests; useful plus dropped equals launched after
draining. The completion opportunities add 1,209 clocks/frame over IDLE-only.

## Production qualification

Image `75269ca39a64aa5c5e78604e943d0c3915a67c325575be338d12dead7b2264a1`.
Every gameplay interval stays **2,100,000 clocks: five rasters, 11.905 FPS**;
the #349 four-raster goal is **not met**.

| Policy | End game tics | Wait frame 1 / 2 | Original proxy frame 1 / 2 | Original proxy above 1,680,000 frame 1 / 2 |
| --- | --- | --- | --- | --- |
| #347 base | 9 / 12 | 396,706 / 393,249 | 1,703,294 / 1,706,751 | 23,294 / 26,751 |
| IDLE-only | 8 / 11 | 292,415 / 401,954 | 1,807,585 / 1,698,046 | 127,585 / 18,046 |
| Completing hit/response | 8 / 11 | 319,941 / 402,380 | 1,780,059 / 1,697,620 | 100,059 / 17,620 |

Maketic and leveltime equal the tics; PRNG 55; RNG 73/76 (base) and 72/75;
framebuffer `53dfbd59` / `a4c3aa79` (base) and `53dfbd59` / `1f829633`. Real
time changes work, so these are not matched-work gains.

| Mean production events per frame | Base | IDLE-only | Completing hit/response |
| --- | --- | --- | --- |
| `dmiss_prefetch` exclusive clocks | 33,445 | 20,165 | 18,020 |
| Launched prefetches | 15,805.5 | 14,256 | 14,150 |
| Useful prefetches | 4,916.5 | 4,432 | 4,367 |
| Dropped issued lines | 10,889 | 9,824 | 9,783 |
| Canceled queued candidates | not implemented | 2,898 | 2,633 |
| Deferred candidate clocks | not implemented | 91,310.5 | 69,259.5 |

`dmiss_prefetch` falls from 1.593% to 0.960% / 0.858% of frame clocks with
different work. [#349](https://github.com/amichai-bd/nand2anything/issues/349)
owns the remaining goal.

## Useful-work correction from #368

The fresh production profile at `2c4606dc2d3ccc39e4ea9bb130193d1dbd09783d`
reproduces the selected firmware and RTL. `wait` (request to flip) includes
game work; `spin` (poll start to flip) is idle. Poll times 259,875 / 318,725
give **1,840,125 / 1,781,275 useful clocks**, deficits **160,125 / 101,275**
against 1,680,000 (the 100,059 / 17,620 proxies were optimistic). The
retirement profile labels polling 259,878 / 318,733 clocks (3 / 8 boundary
clocks apart), after Resume's 130,574-clock offset. The deterministic
polling-time reduction is 7,479 clocks/frame, close to the 7,481 proxy; the
selection stands.
