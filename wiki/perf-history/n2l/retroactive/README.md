# Retroactive n2l records

Not started; no backfilled data exists yet. A later issue will backfill
historical nand2linux PRs. It will check out each PR's merge commit and run
the Fast tier with the same calibration snapshots and pinned images. Each
record is written with `n2l_perf.py record` into `../records/` as for a live
PR, but with `"provenance": "retroactive"`. `commits.measured` is the merge
commit and `date` is the original merge date, so the history stays in
chronological name order.

A PR whose tree cannot run the current Fast tier (it predates the #221
telemetry or the pinned image) is not backfilled; no placeholder record is
written for it.
