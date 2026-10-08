# Demand-priority prefetch measurement (#348)

At 25 MHz, separating queued prefetch intent from the held line request gives
pending CPU demand priority. Selection at an idle or completing-hit edge also
permits a registered response to finish, provided no new CPU request,
maintenance request or dirty victim is pending. Presented requests remain held
until accepted; service is not preempted. [Memory MAS](memory/MAS.md) owns the
contract and [memory DV](memory/DV.md) owns its behavioral checks.

The measured base is `bc87b55b631dcca373ee9f3beae7a84e3d255d13` (#347).
The IDLE-only screen is `af7cad8b27c5a74c716569669d67248e5f7a8e55`;
the completing-hit/response screen is `28c2b4a47182077ff7ab46fc48b542eab1aca92e`.
Both screens are retained here; the latter policy is selected for #348.
These are Verilator 5.052 simulations with full SDRAM geometry, two gameplay
frames, unchanged software/compiler configuration and game-state snapshots.
They establish no physical FPGA performance.

## Matched deterministic comparison

The deterministic image SHA-256 is
`58b83fa2295de6b4085ca660c3e309b60847e03ddb0fb8cbf3af766451871d1a`.
Each design renders game tics/leveltime 6 and 8, maketic 8 and 10,
PRNG index 55, RNG indices 70 and 72, and framebuffer CRCs
`53dfbd59` and `1f829633`. Both intervals are 2,100,000 clocks.
The original busy proxy is interval minus request-to-flip time. It is not
useful-work time: game logic can overlap the pending swap. The #368 fresh
profile below corrects that interpretation using actual polling time.

| Policy | Wait frame 1 / 2 | Original proxy frame 1 / 2 | Mean proxy reduction vs base |
| --- | --- | --- | --- |
| #347 base | 254,300 / 332,696 | 1,845,700 / 1,767,304 | — |
| IDLE-only | 260,726 / 338,814 | 1,839,274 / 1,761,186 | 6,272 (0.347%) |
| Completing hit/response | 262,005 / 339,953 | 1,837,995 / 1,760,047 | 7,481 (0.414%) |

Allowing these completion opportunities adds 1,209 clocks/frame of net gain
against IDLE-only. It recovers only a small number of useful prefetches; the
full prefetch stall class is not a recoverable performance budget.

| Mean events per frame | Base | IDLE-only | Completing hit/response |
| --- | --- | --- | --- |
| Launched prefetches | 16,183 | 13,587 | 13,808.5 |
| Useful prefetches | 4,990 | 4,324.5 | 4,341.5 |
| Dropped issued lines | 11,193 | 9,262.5 | 9,467 |
| Canceled queued candidates | not implemented | 2,822 | 2,597.5 |
| Deferred candidate clocks | not implemented | 87,785.5 | 67,496 |

Issue counts represent actual offered held line requests, not candidate intent.
Useful plus dropped equals launched after draining; canceled candidates have a
separate count. Useful counts and demand miss costs both affect net performance.

## Production qualification

The production image SHA-256 is
`75269ca39a64aa5c5e78604e943d0c3915a67c325575be338d12dead7b2264a1`.
All runs pass the harness and first-scene oracle. Each production gameplay
interval remains **2,100,000 clocks: five rasters, 11.905 FPS at 25 MHz**.
The #349 goal of four rasters with margin is **not met**.

| Policy | End game tics | Wait frame 1 / 2 | Original proxy frame 1 / 2 | Original proxy above 1,680,000 frame 1 / 2 |
| --- | --- | --- | --- | --- |
| #347 base | 9 / 12 | 396,706 / 393,249 | 1,703,294 / 1,706,751 | 23,294 / 26,751 |
| IDLE-only | 8 / 11 | 292,415 / 401,954 | 1,807,585 / 1,698,046 | 127,585 / 18,046 |
| Completing hit/response | 8 / 11 | 319,941 / 402,380 | 1,780,059 / 1,697,620 | 100,059 / 17,620 |

Production maketic and leveltime equal those tics. PRNG index is 55 throughout;
base RNG indices are 73/76 and screen indices 72/75. Base framebuffer CRCs are
`53dfbd59` / `a4c3aa79`; both screens give `53dfbd59` / `1f829633`.
Real-time timing changes work, so these production intervals do not establish a
matched-work gain versus #347. The deterministic comparison above establishes
the modest net improvement independently of that production state shift.

| Mean production events per frame | Base | IDLE-only | Completing hit/response |
| --- | --- | --- | --- |
| `dmiss_prefetch` exclusive clocks | 33,445 | 20,165 | 18,020 |
| Launched prefetches | 15,805.5 | 14,256 | 14,150 |
| Useful prefetches | 4,916.5 | 4,432 | 4,367 |
| Dropped issued lines | 10,889 | 9,824 | 9,783 |
| Canceled queued candidates | not implemented | 2,898 | 2,633 |
| Deferred candidate clocks | not implemented | 91,310.5 | 69,259.5 |

The attribution falls from 1.593% to 0.960% or 0.858% of frame clocks,
respectively, with different production work. It does not imply an equivalent
busy-cycle gain. No broader optimization or target change is adopted by #348;
[#349](https://github.com/amichai-bd/nand2anything/issues/349) owns the remaining
goal and any follow-up decision.

## Reproduction

Run each command at the identified worktree, with the host budget gate and
matching tool/compiler inputs. Use `production` in place of `deterministic`
for the qualification screen. Local output paths are disposable after compact
evidence is retained in the issue/PR.

```text
python3 src/nand2doom/tools/n2d_perf.py --backend sdram --variant deterministic --frames 2 --game-state --output workdir/perf/348-deterministic
```

RTL at later review commits is qualified by identical synthesis/performance
source dependencies to the selected screen, together with final regression,
render oracle, diagram and both-board Quartus validation recorded in the PR.

## Useful-work correction from #368

The fresh production profile at `2c4606dc2d3ccc39e4ea9bb130193d1dbd09783d`
reproduces the selected #348 firmware and RTL. `wait` is swap-request-to-flip
latency, which includes game work running while a bank swap is pending;
`spin` is polling-start-to-flip time. The previous gaps of 100,059 / 17,620
were therefore optimistic proxies, not useful-work deficits.

The fresh poll times are 259,875 / 318,725 clocks. Subtracting them from the
two 2,100,000-clock intervals gives **1,840,125 / 1,781,275 useful clocks**,
with deficits of **160,125 / 101,275** against 1,680,000. The retirement-interval
profile independently labels polling as 259,878 / 318,733 clocks (3 / 8
boundary clocks of difference). It adds Resume's 130,574 clocks when matching
absolute trace timestamps to relative report windows; frame retirement counts
reconcile within one edge. Polling and useful copying inside the same acquire
function remain separate.

This correction does not change the measured five-raster frame times or the
#348 selection. The deterministic matched polling-time reduction is 7,479
clocks/frame, close to the original 7,481 request-time proxy. Production
comparisons remain qualified by their different game states. The
[#368 software study](performance-drawers-368.md) owns subsequent useful-work
profiling; neither request-time proxy nor stall subtraction establishes #349.
