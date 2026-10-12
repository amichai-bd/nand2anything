# RTL diagram

Derives each project's elaborated module-instance hierarchy from the same
Verilator front end that compiles the design and publishes it as one offline
HTML file per project, so wiki readers see how the delivered hardware is
composed instead of drifting hand-drawn diagrams. No RTL redesign, waveform,
live view, vendor-internal, timing or utilization claim; no automatic CI
regeneration (freshness is checked, regeneration is a reviewed action); no
framework, bundler, CDN or viewer build step.

## Outcomes

1. Open a project's diagram offline from its wiki entry and switch between
   its documented elaboration profiles.
2. One clickable, keyboard-reachable box per elaborated instance (every
   repeat, generate iteration and array element) in real parent/child
   hierarchy.
3. Per box: full path, module and specialization, source file and definition
   span, LOC, category, children, other instances of the module, a reviewed
   summary.
4. Search by path or module; keyboard parent/child/sibling navigation.
5. Project RTL modules unreached from a profile's top, and unreached in every
   profile, with no invented instance.
6. Vendor primitives as explicit opaque boundaries.
7. The exact top, defines, source owner, per-source SHA-256, Verilator
   version and command per diagram; a fast check rejects stale publications.

## Requirements

| ID | Requirement |
| --- | --- |
| RD-R1 | Hierarchy comes only from Verilator elaboration metadata (`--json-only`). Lexical scanning only inventories unreached modules and measures spans; it never creates instances. |
| RD-R2 | Each profile names its top and takes its ordered sources from the owning fact (registry target, board JSON list, or Quartus settings); the diagram config never lists RTL files. |
| RD-R3 | Simulation and synthesis, and cached and retained Linux designs, are separate profiles; never merged into an unelaborated composite. |
| RD-R4 | Box area grows monotonically and boundedly with definition LOC; repeated instances of one specialization share a size. LOC is shown exactly and is not resources, timing or utilization. |
| RD-R5 | Deterministic bytes; no overlap; children below parents; siblings sharing parent-scope nets adjacent. |
| RD-R6 | One self-contained HTML (embedded CSS, JS, JSON), no external request; data never interpreted as markup. |
| RD-R7 | Packages are supplemental source information, not instances. |
| RD-R8 | A profile Verilator cannot elaborate is published as an explicit `blocked` profile with the error excerpt, never empty or fabricated. |
| RD-R9 | Bounded per-profile timeout; front end only (no C++, simulation or synthesis). |
| RD-R10 | Published assets hold no local paths and record the repository head. |

## Command line

```text
python3 tools/rtl_diagram/rtl_diagram.py [--config PATH] list
python3 tools/rtl_diagram/rtl_diagram.py [--config PATH] plan PROJECT [--profile NAME]... [--verilator NAME] [--workdir PATH]
python3 tools/rtl_diagram/rtl_diagram.py [--config PATH] build PROJECT [--profile NAME]... [--verilator PATH] [--workdir PATH]
python3 tools/rtl_diagram/rtl_diagram.py [--config PATH] publish PROJECT [--workdir PATH]
python3 tools/rtl_diagram/rtl_diagram.py [--config PATH] check [PROJECT|all]
```

`--config` defaults to [`cfg/rtl_diagram.json`](../../../cfg/rtl_diagram.json);
it and its paths resolve against the repository root. `list` and `plan` run
nothing and write nothing; `build` writes only below
`WORKDIR/rtl_diagram/PROJECT/` (default `workdir/`); `publish` copies a fresh
build into the project's wiki directory; `check` compares publications with
current inputs. Exit: 0 success; 1 tool, elaboration or source failure; 2
configuration or usage error; 3 stale or missing publication. Verilator is
`--verilator`, then `VERILATOR`, then `PATH`; the recorded command always
says `verilator`.

## Configuration (schema 1)

| Field | Contract |
| --- | --- |
| `schema_version` | `1` |
| `loc_metric` | `definition-span` (only metric). |
| `area_scaling` | `min_area_px2`, `max_area_px2` (> min), `loc_scale` (positive integers), positive `aspect_ratio`. |
| `sibling_link_max_fanout` | Positive; nets touching more siblings are not linked or used for ordering. |
| `projects` | Non-empty, keys `[a-z][a-z0-9]*`: `rtl_roots` (existing directories whose `.sv`/`.v` form the declared inventory), `wiki_dir`, non-empty `profiles` keyed `[a-z][a-z0-9-]*`. |

| Profile field | Contract |
| --- | --- |
| `kind` | `simulation` or `synthesis`. |
| `summary` | Non-empty reviewed description. |
| `top` | `--top-module` identifier. |
| `sources` | Exactly one owner. `{"registry": PATH, "target": NAME}`: the target's ordered `sources` and `defines`. `{"json": PATH, "key": KEY}`: a JSON list, plus the `VERILOG_MACRO` defines of Quartus `settings` the JSON names. `{"qsf": PATH}`: every `*VERILOG_FILE` relative to the `.qsf` plus its `VERILOG_MACRO`s. A `synthesis` profile must use a Quartus-owned list (`json` with settings, or `qsf`), never a simulation target, because backends are selected by source list. The Doom settings fragment is sourced by a generated QSF whose generator adds `SYNTHESIS=1` and `N2A_DISABLE_ASSERTIONS=1`, so its profile declares both; Linux takes `N2A_DISABLE_ASSERTIONS` from the checked-in DE2-115 QSF. Tests compare diagram defines with what the Quartus generators stage. |
| `defines` | Optional identifiers or `NAME=VALUE`, appended (`-D`). |
| `opaque_modules` | Optional names with a reviewed parameter-and-port-only stub under `tools/rtl_diagram/stubs/`: `altpll`, `altsyncram`, `sld_virtual_jtag` (behind `n2a_jtag_virtual`). The stub is appended and marked opaque; a declared opaque module with no elaborated instance fails the build. `opaque_boundaries` records instance counts. |
| `timeout_seconds` | Optional, default `30`. |
| `blocked` | Optional non-empty reason; see [Blocked profiles](#blocked-profiles). |

Every source exists, is repository-relative without `..`, ends `.sv` or `.v`
and appears once. Unknown fields or targets, missing files and unreviewed
opaque names fail before Verilator runs.

## Elaboration

From the repository root, within `timeout_seconds`:

```text
verilator --json-only --timing --assert -Wno-fatal --top-module TOP --Mdir WORKDIR/rtl_diagram/PROJECT/verilator/PROFILE \
  --json-only-output .../TOP.tree.json --json-only-meta-output .../TOP.meta.json [-DDEFINE]... SOURCES... [STUBS...]
```

`--json-only` stops after parse, link, parameter resolution, generate
unrolling, dead-clone removal and width checks, without inlining or C++.
`--timing --assert` mirror the shared builder. `-Wno-fatal` exists only so
extraction finishes and is never lint, timing or physical approval (the
builder's `--Wall` gate owns that). Every `%Warning` line with continuation
notes is kept verbatim in `verilator.warning_lines` (at most 400 lines, with a
truncation marker) and printed by `build`; the count is `verilator.warnings`.
`%Error` and unrecognized `%` diagnostics go to `verilator.diagnostics`; the
policy text to `verilator.policy`. A nonzero exit or missing output fails;
blocked profiles still record warnings and diagnostics.

From the `NETLIST` root, each `MODULE` is a specialization (Verilator name,
e.g. `n2a_sync_ram__D8`, `origName` the source module) and each `PACKAGE`
supplemental. From the top, `CELL` nodes are collected recursively: named
`GENBLOCK` scopes join the path (`top.g_rep[2].u_l`), a `CELL` range becomes
one instance per element (`u_arr[1]`, `u_arr[0]`), `modp` leads to the
specialization, recursion stops. Pin expressions give parent-scope net names
for sibling links. At most 20,000 instances. Locations come from AST `loc`
and the metadata file map; one outside the profile sources is an error.

## Source facts

**LOC** (`definition-span`): physical lines from Verilator's reported
`module`/`package` line through the `endmodule`/`endpackage` line inclusive
(blanks and comments counted; `//` comments ignored when scanning). No end
keyword is an error.

**Module record:** `source`, `line`, `end_line`, `loc`, `category` (`product`
under `src/PROJECT/`, `common` under `src/common/`, `simulation-only` under
any `dv/` or `tools/`, `vendor-opaque` for stubs, else `other`),
`instance_count`, `specialization` (suffix after `origName__`, or empty) and
a summary.

**Summary:** curated text from `wiki/src/common/rtl-diagram/summaries.json`,
overridden by `WIKI_DIR/summaries.json`. Without one, the `//` block directly
above the declaration (include and blank lines tolerated), else comment lines
contiguous with the declaration; a block with a license, copyright or notice
line is a file header and rejected, separator-only rows dropped. The source
(`curated`, `source-header`, `none`, `opaque-boundary`) is recorded; `build`
prints modules without a curated entry, also in
`stats.modules_without_curated_summary`. Opaque modules carry the boundary
text. Linux and Doom selected definitions (packages and fixtures included)
must all be curated; Linux common membership is per profile (the board adds
the Virtual JTAG wrapper). Every curated name must still be declared; obsolete
ones are removed, not exempted.

**Unreached inventory:** lexical scan of `module` declarations under
`rtl_roots`, identified by (module name, normalized source path); reached only
when an elaborated module has that `origName` in that file. Two backend files
declaring one name (portable and Intel clock wrappers) are two definitions, so
the unselected one is unreached. The project model lists definitions reached
by no profile and by at least one.

**Input closure:** every input file with SHA-256, line count and role
(`design`, `opaque-stub`, `include`) plus a `closure` record. Elaborated: the
complete metadata file map, every name normalized and inside the repository
or the build fails. Blocked: recursive lexical `` `include "..." `` scan (from
the root, then the including directory) ignoring preprocessor conditions,
recorded `complete: false` with unresolved includes.

## Layout

Area for `loc` lines is `min + (max - min) * (1 - exp(-loc / loc_scale))`
px²; width `sqrt(area * aspect_ratio)`, height `area / width`, both rounded to
0.01. Rows are hierarchy depth along parent-instance edges (generate scopes
add none, so a child is exactly one row down), with a fixed gap;
`stats.max_depth` and each `depth` use this count. Siblings form a greedy
chain keeping net-sharing instances adjacent (ignoring nets over the fanout
limit), ties by elaboration order. Each subtree owns a contiguous band (the
larger of its box and its children's bands plus gaps); parents center over
children. The model records rectangles, sibling order, sibling links with
shared-net counts and row extents. Any overlap fails.

## Viewer

`build` writes `PROJECT-rtl-diagram.json` (sorted keys, indented) and
`PROJECT-rtl-diagram.html`, inlining
[`viewer.html`](../../../tools/rtl_diagram/viewer/viewer.html),
[`viewer.css`](../../../tools/rtl_diagram/viewer/viewer.css) and
[`viewer.js`](../../../tools/rtl_diagram/viewer/viewer.js) with the model in a
`type="application/json"` block (`</`, `<!--`, U+2028, U+2029 escaped as
`\u`; title HTML-escaped). All elements are built with DOM APIs and
`textContent`, never `innerHTML`. No external URL in any fetchable position
(`src`, `href`, `data`, CSS `@import`/`url()`); the SVG `xmlns` and Verilator
doc links quoted in diagnostics are inert strings.

| Feature | Behavior |
| --- | --- |
| Canvas | Profile selector; SVG with drag pan and wheel zoom; one focusable `role="button"` group per instance (name, module `#specialization`, LOC, opaque marker, generate scope); Bezier parent-child edges; dashed sibling links (button or `l`); depth row labels. |
| Panel | Details (path, module, specialization, category, opaque note, scope, span, LOC with metric, instantiation site, instance count, summary and source, parent, children, other instances, nets); Modules (sortable by LOC); Packages; Unreached (per profile and across); Provenance (head, profile identity, owner, defines, opaque list, Verilator version, warnings, command, hashes, statistics); Legend (colors, metric, area formula and constants, link rule, keys). |
| Keys | `Tab` boxes; `↑` parent, `↓` first child, `←`/`→` siblings in layout order; `Enter` details; `z` zoom to subtree; `f` fit; `+`/`-` zoom; `/` search; `Esc` clear. |
| Search | Dims non-matches; `Enter` selects the first. A URL fragment equal to an instance path selects it on load. |

## Blocked profiles

With `blocked` set and Verilator failing, `build` records the reason, bounded
`%Error` lines, the intended command, Verilator version, source hashes, zero
instances and every declared module as unreached; the viewer shows the
reason. A blocked profile that elaborates fails the build (no stale excuse).
Without `blocked`, any failure fails the build.

## Publication and freshness

`publish` and `check` share one staleness function; a model is stale (exit 3)
when any differs:

- model schema version (bumped when tool code changes output without changing
  the inputs below);
- render identity hash over LOC metric, area constants, sibling fanout,
  `rtl_roots`, `wiki_dir`;
- RTL inventory hash over every declared span and SHA-256 of every HDL file
  under `rtl_roots` (added or removed modules named);
- the configured profile set, or a partial build (`complete` false: a
  `--profile` build is never publishable);
- a profile identity hash over top, kind, defines, ordered sources, owner,
  opaque list, blocked reason, summary;
- SHA-256 of any recorded input (metadata file map: sources, stubs, headers
  such as `macros.vh`, plus the profile's sources);
- SHA-256 or set of tool inputs (viewer HTML/CSS/JS, common and project
  `summaries.json`).

`publish` also requires both outputs and rejects data containing the
repository root, home directory or common local prefixes, then copies both to
`WIKI_DIR`. `check` verifies the HTML exists and prints `fresh` or `STALE`
per project. Committed assets are the two files per project under
`wiki/src/PROJECT/rtl-diagram/` plus optional `summaries.json` (exception
owned by the [DevOps output policy](../../bkm/bkm_devops.md#output-and-evidence));
Verilator side outputs stay in `workdir/`.

## Tests

```sh
python3 -B -m unittest tools.rtl_diagram.tests.test_config
PYTHONPYCACHEPREFIX=workdir/pycache python3 -m unittest discover -s tools/rtl_diagram/tests -v
```

The suite runs without Verilator through the recorded
[fixture](../../../tools/rtl_diagram/fixtures/README.md) and a fake front end.
It covers configuration and every owner kind; spans and LOC; header
summaries; repeated, generate, conditional, array and specialized instances;
packages; unreached inventory; curated summaries; warning counting; failure
and timeout propagation; area monotonicity and bounds; non-overlap on small,
deep, wide and repeated trees; deterministic output; net-driven ordering;
JSON/HTML escaping; no network assets or `innerHTML`; keyboard hooks; blocked
recording and lie detection; freshness rejection for header, source-list,
define, top, summary and viewer changes; partial-build refusal; profile-set
drift; local-path rejection.

[`tests/browser_gate.py`](../../../tools/rtl_diagram/tests/browser_gate.py)
drives an installed Chromium-based browser headless over the DevTools pipe
(no TCP port, temporary profile under `workdir/`, `file://` only, 30 s
budget, its session and process group terminated and reaped, stderr logged
under `workdir/`, profile removed). Page http(s) requests are intercepted
through CDP Fetch and fail the gate (interception, not an OS sandbox). It
checks one focusable box per instance, click-to-details, arrow navigation,
search focus/select/clear, inert keys on a blocked profile, a malformed
fragment, no page errors and no network requests. `--dry-run` prints the
launch line; nothing is installed. Its wrapper runs only with
`RTL_DIAGRAM_BROWSER` set, through discovery (tests import `support` from
their directory):

```sh
RTL_DIAGRAM_BROWSER=/usr/bin/google-chrome PYTHONPYCACHEPREFIX=workdir/pycache \
  timeout 30 python3 -m unittest discover -s tools/rtl_diagram/tests -p test_browser_gate.py -v
```
