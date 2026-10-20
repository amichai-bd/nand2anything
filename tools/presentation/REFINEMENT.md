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
