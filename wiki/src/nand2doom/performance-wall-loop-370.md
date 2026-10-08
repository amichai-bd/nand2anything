# Wall-loop traffic study (#370)

## Scope and baseline

[Issue #370](https://github.com/amichai-bd/nand2anything/issues/370) permits
at most two native software candidate screens on integrated #368 / PR #369,
base `a75895c245d6ba1fd311cb2a7d00e5d388d379a9`. Preserve 25 MHz, full quality,
real-time game scheduling and prior drawer/persistence/visplane improvements.
No RTL, clock, compiler-profile or physical action belongs to this study.

Fresh native production SDRAM measurement reuses the hash-verified current-main
firmware (`da512254bfb83c9a7d4312fc0b8bc6fc8f53fb8f445d1e72e4da931ed843e15c`,
399,440 bytes), GCC 13.2.0 O2/LTO and Verilator 5.052. Two intervals are
2,100,000 / 1,680,000 cycles, polling spins 295,897 / 0, useful work
1,804,103 / 1,680,000. State and retirement reproduce #369 exactly. Frame two
still has gametic/leveltime 8, maketic 11, unlike the older #368 baseline's
11/11/11: do not reuse that older frame as matched-work evidence.

Trace origin is absolute Resume 130,574; report windows are relative to it.
The verified polling range is now [0x33168,0x33174), not the previous image's
range. Corrected profile reports polling 295,900 / 12 clocks (boundary
attribution), retired count deltas 0 / 1. Last-retired-PC interval attribution
is a function-cost screen, not causal attribution of stall cycles.
`R_StoreWallRange`, including inlined `R_RenderSegLoop`, accounts for 523,213
clocks and 396,468 retired instructions across both gameplay windows, with
111,374 loads / 54,794 stores. The mean 261,606.5 clocks is about 15% of the
observed useful interval. This is an opportunity ceiling, not recoverable gain.

## Callback and ownership audit

The pinned engine archive remains SHA-256
`1bd3f7f26220494159a38d71f2847ec81b58d6bbd7c7c8d81b08993018001148`,
revision `dcb7a8dbc7a16ce3dda29382ac9aae9d77d21284`, GPL-2.0-or-later.
`r_segs.c` owns wall controls, index, fractional edges, scale and steps;
no other engine translation unit references these globals. `R_StoreWallRange`
initializes them before its single loop call, then consumes clipping/output
state. `R_RenderMaskedSegRange` is a subsequent caller/owner of shared steps,
not a reentrant callback from the loop.

`R_GetColumn` and its composite/cache/zone closure read texture tables and
may populate/purge texture memory. They do not modify wall controls or
accumulators. Column drawers consume `dc_*` state, while fuzz/translated
variants can modify their own draw state; none reads or modifies the wall
accumulators. Wall rendering uses the base/full or low-detail callback;
sprite rendering selects fuzz/translated callbacks later and restores base.
There is no arbitrary replacement callback or wall-global interrupt consumer
in this pinned engine. This does not authorize unrestricted alias assumptions.

The first candidate retains globals at every original per-column publication:
`rw_scale`, `topfrac`, `bottomfrac` after stepping and `rw_x` on increment.
`pixhigh`/`pixlow` stores remain at their original pre-callback points. Texture
lookup and drawer callbacks see precisely the upstream global state, and
return leaves the same final values, including zero-iteration calls. No global
write is deferred across an observable consumer boundary.

## Assembly mechanism and candidate bound

Current-main bottom [0x12268,0x122a8) reloads seven globals and stores four
per column; texture callbacks also force repeated index loads. Local snapshots
of index/stop, three steps and three accumulators can remove those reloads
while retaining public stores. Initial lowering grows `R_StoreWallRange` from
3,548 to 3,632 bytes and introduces stack slots: register pressure may erase
any benefit. Inspect actual lowering and pass consumer-state/pixel equivalence
before spending a native screen. A second candidate is permitted only inside
this same global-traffic scope. Both candidate screens now pass, with unchanged scene/frame CRCs. Candidate
one (source `967f194`, eight local lifetimes) saves 3,529 useful clocks in the
matched first frame, from 1,804,103 to 1,800,574; both end states match baseline.
Candidate two (source `b965cca`, index plus three accumulators only) saves
10,682 useful clocks in the matched first frame, to 1,793,421 (0.592%). Its
function is 3,524 bytes, 24 fewer than baseline. Steps and stop remain global
reads; smaller liveness avoids part of the first candidate's spill cost.

Both retain five/four raster intervals. Candidate two's second state has
leveltime 9 / RNG 73, versus baseline 8 / 72, while gametic 8 and maketic 11
match; a framebuffer CRC match is insufficient to claim equal-work gain there.
It is provisionally selected for twenty-frame cadence and final gates. The
matched first-frame deficit remains 113,421 clocks against #349's 1.68M target.
No third candidate or broader optimization is justified in this issue.

Both fixed-time comparisons match all 38 CRC plus fourteen-state-field
snapshots, including 24 gameplay frames, menu/automap transitions and one wipe
initialization plus fourteen melt steps. The strict helper source is unchanged
from the [pinned #368 witness](https://github.com/amichai-bd/nand2anything/issues/368#issuecomment-6053407578);
its byte/halfword/word alignment controls pass. Native timing and immutable
render oracles remain decisive, never ISS instruction/cache timing.

## Verified preceding physical result

The firstmate separately measured reviewed #369 on FPGA: submitted FPS bounds
13.0970566–13.1610846, midpoint about 13.129, roughly 10.3% above the preceding
11.903 baseline, still below 14+. Source approved `699638b`, integrated
`a75895c`; firmware SHA above, unchanged 25 MHz SOF
`eafe3b7519bc31606ca932dab7cb14da168f83428598b61f3e8bfe8322f4935e`.
Three uninterrupted 120-second no-input windows use cache-maintained endpoint
halts, with no live frame-rate counter or interior transport reads. Submitted
frames are not independently counted physical VGA presentations; cold-cache
and catch-up endpoint effects and this no-input scene limit interpretation.
This is the current baseline, not #370 candidate evidence. The verified
physical summary SHA-256 is
`8267853f8750b7c809f3f7a28c52d69802b96d5da92288e4ef405fb65236c608`;
its complete limitations/provenance are retained in compact delivery evidence.
#349 and physical 14+ FPS remain open.

## Sustained cadence and final identity

The selected twenty-frame production extension passes with errors [] and
exactly the preceding #369 cadence: eleven five-raster and nine four-raster
intervals, sequence 5,4,5,4,5,4,5,4,5,4,5,4,5,5,4,5,4,5,4,5. Mean interval is
1,911,000 clocks, 13.08215594 simulated FPS at 25 MHz. There is no observed
sustained FPS improvement. The smaller state-qualified first-frame work cost
is retained as a modest optimization, not progress claimed as target success.
Physical 14+ FPS and #349 remain unmet; no follow-up implementation is inferred.

Final builder removes obsolete declaration-generation branches from candidate
one without changing any generated execution byte. Screened firmware SHA-256
`d7f17df86df2dfb6d691c2fbb3af3eb9c8e652b9c82c16f04c71b901d0acff7b`,
final firmware `fd0ffbfafa87d51d731f08c7307ae9559890a1bcd856a41810c43ed91f781cbc`,
both 399,416 bytes. They match exactly outside read-only capture identity
[237208,237240), and each identity matches its manifest. This qualifies the
screened twenty-frame execution proof; a final-identity native two-frame gate
is run separately. No timing or correctness gate is weakened or repinned.

## Final correctness and regression gates

Final-image native production frames and all states exactly reproduce the
screened candidate. Both full/half immutable native render-verification
oracles pass with errors [], preserving original expected pixels, VGA, state
and compiled call witnesses. All three focused wall tests pass (2,048 cases,
consumer-state mutations and strict prepared-source seam checks). Prior
40,000 valid-input drawer pixel comparisons and other optimizations remain
unchanged and passing.

Full scoped tool discovery reports 338 tests: 333 pass, four identical known
Quartus failures and one #192 Python-3.12 zstd skip; exact base reports
335 tests with the same four failures and skip. The failures remain BTB tag
exact-node inference, DE2 resource total, used-port geometry and M9K headroom.
They are neither suppressed nor modified. Head/base level0 each has 17 PASS
and the known drawer-suite skip; focused discovery supplies its actual
coverage, including the unchanged pinned input. Diagram build/freshness and
validation-image checks pass. No new Quartus build or physical action occurs.
