# Retained evidence schema (`n2a-evidence/1`)

Every directory under the main checkout's `workdir/evidence/` holds one
`evidence.json` in this format, so retained results can be parsed and
compared across PRs. The [retained evidence budget](bkm_devops.md#retained-evidence-budget)
owns what may be kept beside it. The
[evidence tool](../tools/evidence/SPEC.md) validates this format and prints
history tables from it.

The PR or issue text stays the durable proof, and a nand2linux PR's numbers
live in its [performance-history record](../perf-history/README.md).
`evidence.json` is a machine index: identity, checks and links, plus numbers
only where no record exists. It never copies logs.

## Fields

All top-level keys are required; unknown keys are errors. A value that is
not known is `null`, an empty list or an empty object, never a guess.

| Key | Type | Content |
| --- | --- | --- |
| `schema` | string | `"n2a-evidence/1"` |
| `project` | string | `n2l`, `n2d`, `n2m`, `n2t`, or `n2a` for repository-wide work |
| `issue`, `pr` | integer or null | The issue and the PR that closes it. Either may be null (a study issue without a PR, a PR without an issue) |
| `title` | string | The PR title, else the issue title, else a short description |
| `date` | `YYYY-MM-DD` | The UTC merge date, else the date of the last recorded result |
| `commits` | object | `head` (the reviewed or measured commit), `base`, `squash` (the merge commit on `main`): each a lowercase hex SHA of 7 to 40 characters, or null |
| `checks` | list | One object per recorded check: `name`, exact `command`, `result` (`PASS`, `FAIL`, `SKIP`, or `INFO` for a measurement without a pass/fail oracle); optional `seed` (integer or string), `duration_s` (wall seconds), `tools` (tool name to version string) |
| `metrics` | object | Optional sections `perf`, `quartus`, `board`, below |
| `links` | object | Optional: `verdict` (URL of the `REVIEW-VERDICT` comment), `comments` (list of other evidence comment URLs), `perf_history` (repository path of the [performance-history record](../perf-history/README.md)), `related` (list of other issue or PR numbers) |
| `limitations` | list of strings | What the evidence does not show (for example simulation only, no board run, a pre-existing failure and its issue) |

### `metrics`

| Section | Shape |
| --- | --- |
| `perf` | `fast` and/or `standard`, each `{"head_ipc": number, "base_ipc": number or null}`: weighted IPC of the performance-analysis tiers |
| `quartus` | One object per board (`de10_lite`, `de2_115`): `slack_ns` (corner name to worst setup slack in ns), `le`, `regs`, `m9k`, `new_warnings` (non-negative integers or null) |
| `board` | Physical results: `boot_s` (Linux boot seconds), `donut_fps`, `donut_ipc` |

A PR with a performance-history record sets `links.perf_history` and leaves
`metrics` empty: the record is the single source of its IPC, fit and board
numbers, and the tool reads them from it. A document with both a link and any
`metrics` section is rejected. `metrics` holds numbers only when no record
exists, for example a study measured before records began or another
project's run.

## Example

```json
{
  "schema": "n2a-evidence/1",
  "project": "n2l",
  "issue": 316,
  "pr": 330,
  "title": "n2l perf: permanent translation cause counters and the TLB/page-walk study (#316)",
  "date": "2026-10-07",
  "commits": {"head": "1a2b3c4", "base": "a0ba0fd", "squash": "ddbd94c"},
  "checks": [
    {"name": "level0", "command": "python3 tools/build/regress.py run --level level0",
     "result": "PASS"}
  ],
  "metrics": {},
  "links": {
    "verdict": "https://github.com/amichai-bd/nand2anything/pull/330#issuecomment-...",
    "comments": [],
    "perf_history": "wiki/perf-history/n2l/records/2026-10-07-pr0330.json",
    "related": []
  },
  "limitations": ["simulation only"]
}
```
