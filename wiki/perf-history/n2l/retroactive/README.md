# Retroactive n2l records

A retroactive record measures an already-merged nand2linux PR after the fact.
It lives in `../records/` like a live record, with these differences:

- `"provenance": "retroactive"`.
- `commits.measured` is the PR's final head, the commit whose squash produced
  the merge commit. A record with empty `tiers` (fit and board numbers only)
  is measured at its fit or board commit instead.
- `commits.merge` is the merge commit on `main` (required).
- `date` and the file name use the merge date (UTC), so the history keeps
  chronological name order.
- The record is written with
  `n2l_perf.py record --provenance retroactive --measured <PR head> --merge <merge SHA> --date <merge date>`
  from a clean Fast run at that head (`git fetch origin pull/<N>/head`).

`n2l_perf.py validate-records --pr <N>` validates a retroactive record against
its own PR, not against the PR that adds it:
- the merge commit is on `origin/main`;
- its squash subject ends with `(#<N>)`;
- the measured head is available.

Fit and board sections were backfilled by #345 from the merged PRs' own
comments into the records of #253, #266, #280, #297, #307, #311 and #328, and
into a new tier-less retroactive record for #224 (no Fast tier existed then).
Only numbers stated in those comments were copied; the rest are null.

The first retroactive record:
[`2026-10-06-pr0253.json`](../records/2026-10-06-pr0253.json), #240 / PR #253.
It is the bootstrap worked example, added by #233 (PR #269), which as a
tools-only PR records nothing itself. It was measured with a Fast run at the
PR head 0a9d79b, which reproduces the run cited in PR #253 (weighted IPC
0.2649). General backfill of older PRs is future work. A PR whose tree cannot
run the current Fast tier (it predates the #221 telemetry or the pinned image)
is not backfilled.
