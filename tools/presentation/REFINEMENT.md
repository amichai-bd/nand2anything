# Narrated video refinement record

This is draft work for issue #643 / draft PR #644. No final approval or public
publication is implied. Only presentation tooling changes; source footage,
model binaries, generated audio and rendered videos stay outside Git.

## First narrated three-style pass

- Split shared story/media/timing contract from three genuinely different
  compositions: technical architecture panels, animated chip factory, and
  cinematic demo-led editorial motion.
- Replaced silent montage with four bounded English narration segments over
  the authorized FPGA/VGA excerpts. Source Hebrew audio is muted.
- Added architecture strips and real footage to project exposition instead of
  relying solely on bullet inventories.
- Recorded exact sentence/clause sample boundaries from local neural synthesis.
  Visual highlights follow semantic cues; ambient motion is not represented
  as word-level speech alignment.
- Reworked Linux performance into independent cache, branch, TLB, prefetch,
  SDRAM-width and memory-clock examples. Board FPS observations remain
  separate from matched boot IPC and simulated slice FPS.
- Replaced defensive upstream-software wording with positive attribution.
- Expanded the Linux scene to fit narration naturally. Total runtime is 523 s.
- Kept private footage paths out of committed props. Missing assets produce an
  explicit placeholder preview rather than broken remote media requests.

## Validation boundary

The author runs content contracts, typechecking, local-media preflight and
render checks. Independent reviewers inspect source, receipts and actual
frames without rerunning tests. Browser/render results are reported separately
from source checks. Signal loudness/clipping checks do not claim human listening
review. Current full-film render passes are review artifacts, not final approval.

## First review refinements

- Clean dependency install in a separate directory reproduced all 9 tests,
  typechecking and canonical validation without private media present.
- Semantic project pages overlap adjacent feature groups where speech spans
  CPU/translation/cache or display/software boundaries.
- Full-render decoder memory is bounded to 128 MiB with two render workers.
  The unrestricted first attempt received compositor SIGKILL; no successful
  full-film claim is made from that attempt.
- Added sequential render receipts binding source, props and private media
  hashes, plus post-render per-scene decoded-audio correlation and boundary
  still extraction. No listening approval is inferred from these checks.

## Full-film and second visual pass

- Technical first full film: 523.008 seconds, 1080p H.264/AAC, approximately
  45 MiB. All 11 scene and 84 cue audio comparisons passed; minimum scene
  correlation 0.99977 and cue correlation 0.99956. Two scene boundaries needed
  a one-sample 24 kHz resampling alignment, recorded explicitly.
- Extracted 33 encoded before/after/midpoint frames. Review prompted a real
  Hack toolchain/display diagram, continuous six-step workflow numbering,
  meaningful engineering footers and a distinct premise-led opening.
- Added source-verified RTL-size progression at the closing project cue. Bars
  use a dated nonblank source snapshot, not chip area or a quality metric.
- Fixed cinematic opening loop coordinates after independent review; actual
  13/25/38-second frames showed continuous footage after the correction.
- Parallel renders plus browser-still batches caused a cinematic page timeout.
  Heavy rendering is now sequential, with a bounded cache and longer timeout.
  Failed attempts are not described as completed films.
- Hardened helpers against silent-cue NaN, mutable props during rendering,
  nested narrator output paths and cross-clip overwrite collisions. Focused
  author tests cover these contracts; reviewers did not rerun them.

## Encoded factory review and opening identity

- Factory first full film completed: 523.008 seconds, 1080p H.264/AAC,
  40.5 MB. All 11 scene and 84 cue audio comparisons passed. Its closing
  predates the source-size refinement, so this is a review pass, not the
  final current-source export.
- Made each opening's premise legible at frame zero, avoiding an empty
  thumbnail while retaining later sentence-cued concept reveals. Closing
  cards hold through the end without fading out over the final narration.
- CI at 8fdbf9d passed all presentation suites, compile and whitespace checks;
  one unrelated Linux ASIC driver lifecycle test failed when its /proc
  process entry vanished during a read. No unrelated source was changed.
- Extended encoded-frame receipts to include both sides of montage clip
  transitions and the final held frame, not just scene boundaries/midpoints.

## Complete cinematic pass and delivery refinements

- Cinematic completed 523 seconds at 1080p, 44.4 MB, with hash-bound source,
  props and private-media receipts. All scene/cue audio integrity checks pass.
- Final CTA directs viewers to the public showcase. The source repository
  is secondary and explicitly requires access. The source-size evidence is
  shown before the final question so the ending stays readable.
- Local ASR found no gross sentence/paragraph omissions in all 11 narrator
  files. Technical-name substitutions remain tentative, not pronunciation
  defects or a listening approval. No audio was regenerated on ASR alone.
- Strengthened the reusable narrator's privacy opt-out before ONNX import,
  according to the official runtime documentation. A static ordering test
  verifies this without importing or executing the inference stack.

## Exact spoken-clause cross-review

- Extracted 32 encoded cue samples per style for Linux, workflow, performance
  and closing. Artists cross-reviewed the other style without rerunning tests.
- Technical's negated reviewer/testing sentence also highlighted the test
  stage. Replaced that ambiguous keyword match with explicit clause-to-stage
  IDs, preserving the separate author/test/PR/reviewer/merge boundaries.
- Technical's final PMON sentence retained historical FPS cards. It now
  returns to the measurement/correctness loop at the exact sentence cue.
- A content-contract test binds those semantic states to existing measured
  cue IDs. No narration, timing, numeric evidence or private media changed.

## Clean reproduction and edit safety

- Installed the exact npm lockfile and optional voice requirements in a fresh
  isolated source copy and Python 3.12 environment. TypeScript, 22 initial
  author tests, timeline checks, pip consistency and pinned model hashes passed.
- Changed a title in that copy, confirmed stale source/cue rejection, explicitly
  reconciled unchanged speech, regenerated props and rendered a real narrated
  60-frame smoke film. The encoded frame contains the changed title.
- Added exact original-footage ranges and a complete local voice/edit/render
  recipe. No credentials, original clips, model weights or generated WAVs enter Git.
- Independent read-only review found two edge cases: same-duration old films
  accepting new captions, and montage-slot edits reusing old speech placement.
  Both now fail closed with focused regression tests and exact source identities.
- Optional MP4 captions preserve encoded video/audio stream hashes. The actual
  muxer may select its first subtitle by default despite a disabled disposition;
  documentation and receipts report this rather than promising player behavior.
  Uncaptioned films and the SRT sidecar remain the default delivery choice.
- CI at 1762b77 again failed the untouched Linux ASIC lifecycle test while
  reading a vanished /proc/1716448/stat entry. The exact run is 39501324644;
  this is not represented as a green repository gate or fixed by presentation edits.
