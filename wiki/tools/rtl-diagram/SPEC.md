# RTL Diagram Specification

## Command surface

```text
python3 tools/rtl_diagram/rtl_diagram.py [--config PATH] list
python3 tools/rtl_diagram/rtl_diagram.py [--config PATH] plan PROJECT [--profile NAME]... [--verilator NAME] [--workdir PATH]
python3 tools/rtl_diagram/rtl_diagram.py [--config PATH] build PROJECT [--profile NAME]... [--verilator PATH] [--workdir PATH]
python3 tools/rtl_diagram/rtl_diagram.py [--config PATH] publish PROJECT [--workdir PATH]
python3 tools/rtl_diagram/rtl_diagram.py [--config PATH] check [PROJECT|all]
```

`--config` defaults to [`cfg/rtl_diagram.json`](../../../cfg/rtl_diagram.json)
and is resolved against the repository root, as is every path in it.
`list` and `plan` never run Verilator or write files. `build` writes only below
`WORKDIR/rtl_diagram/PROJECT/` (default `workdir/`). `publish` copies a fresh
build into the project's configured wiki directory. `check` compares published
models with the current sources and configuration.

Exit status: `0` success; `1` tool, elaboration or source failure; `2`
configuration or usage error; `3` stale or missing publication.
Verilator discovery is `--verilator`, then `VERILATOR`, then `PATH`; the
recorded command names the tool as `verilator`, never by an install path.

## Configuration schema (version 1)

| Field | Contract |
| --- | --- |
| `schema_version` | `1`. |
| `loc_metric` | `definition-span`; the only supported metric. |
| `area_scaling` | `min_area_px2`, `max_area_px2` (> min), `loc_scale` (positive integers) and positive `aspect_ratio`. |
| `sibling_link_max_fanout` | Positive integer; nets touching more sibling instances are not linked or used for ordering. |
| `projects` | Non-empty object keyed by `[a-z][a-z0-9]*`. |

Each project has `rtl_roots` (existing directories whose `.sv`/`.v` files
form the declared-module inventory), `wiki_dir` (publication directory) and a
non-empty `profiles` object keyed by `[a-z][a-z0-9-]*`. Each profile has:

| Field | Contract |
| --- | --- |
| `kind` | `simulation` or `synthesis`. |
| `summary` | Non-empty reviewed description shown in the viewer. |
| `top` | HDL identifier elaborated as `--top-module`. |
| `sources` | Exactly one owner: `{"registry": PATH, "target": NAME}` takes the target's ordered `sources` and `defines`; `{"json": PATH, "key": KEY}` takes a JSON list and, when that JSON names Quartus `settings`, imports the settings file's `VERILOG_MACRO` defines; `{"qsf": PATH}` takes every `*VERILOG_FILE` assignment resolved relative to the `.qsf` plus its `VERILOG_MACRO` defines. A `synthesis` profile must use a Quartus-owned list (`json` with settings or `qsf`), never a simulation registry target, because backend selection is by source list after the Intel/portable split. The Doom settings file is a fragment sourced by a generated QSF whose Python generator adds `SYNTHESIS=1` and `N2A_DISABLE_ASSERTIONS=1`; its synthesis profile declares both explicitly. Linux takes its `N2A_DISABLE_ASSERTIONS` macro directly from the checked-in DE2-115 QSF. Tests compare diagram defines with the macros the actual Quartus generators stage. |
| `defines` | Optional macro identifiers or `NAME=VALUE` pairs appended to the owner's defines (each becomes `-D`). |
| `opaque_modules` | Optional names with a reviewed stub under `tools/rtl_diagram/stubs/`: `altpll`, `altsyncram` and `sld_virtual_jtag` (the Intel Virtual JTAG behind `n2a_jtag_virtual`). The stub is appended to the sources and its module is marked opaque; the stubs declare parameter and port names only. The build fails when a declared opaque module has no elaborated instance, so a vendor boundary can never be advertised without appearing; `opaque_boundaries` records the instance count per declared name. |
| `timeout_seconds` | Optional positive bound for one Verilator run; default `30`. |
| `blocked` | Optional non-empty reason. The profile is documented but its elaboration is expected to fail; see [Blocked profiles](#blocked-profiles). |

Every source must exist, be repository-relative without `..`, end in `.sv`
or `.v`, and appear once. Unknown fields, unknown targets, missing files and
unreviewed opaque names fail before any Verilator run.

## Elaboration

For each profile the tool runs, from the repository root and within
`timeout_seconds`:

```text
verilator --json-only --timing --assert -Wno-fatal --top-module TOP --Mdir WORKDIR/rtl_diagram/PROJECT/verilator/PROFILE \
  --json-only-output .../TOP.tree.json --json-only-meta-output .../TOP.meta.json [-DDEFINE]... SOURCES... [STUBS...]
```

`--json-only` stops Verilator after parsing, linking, parameter resolution,
generate unrolling, dead-clone removal and width checking, and dumps the
remaining AST without inlining or C++ generation. `--timing --assert` mirror
the shared builder so the same source constructs are accepted.

Warning policy: `-Wno-fatal` exists solely so metadata extraction can finish;
it is never lint, timing or physical approval, which the shared builder and
its `--Wall` gate own. Every `%Warning` line, with its continuation notes, is
retained verbatim in the model (`verilator.warning_lines`, bounded at 400
lines with an explicit truncation marker) and printed by `build`; the count
is `verilator.warnings`. `%Error` lines and any other `%` diagnostic the tool
does not recognize are flagged in `verilator.diagnostics`, never omitted. The
policy text itself travels in `verilator.policy`. A nonzero exit or missing
output is a failure; a blocked profile still records its warnings and
diagnostics.

The tool reads the `NETLIST` root: every `MODULE` is a module specialization
(Verilator name, e.g. `n2a_sync_ram__D8`, with `origName` as the source
module), every `PACKAGE` is supplemental information. Starting at the top
module it collects `CELL` nodes recursively, accumulating named `GENBLOCK`
scopes into the instance path (`top.g_rep[2].u_l`), expanding a `CELL`
range into one instance per element (`u_arr[1]`, `u_arr[0]`), following each
cell's `modp` into its specialization, and stopping at recursive cells. Pin
expressions supply the parent-scope net names used for sibling links. The
instance count is bounded at 20,000. Module locations come from the AST
`loc` and the metadata file map; a location outside the profile sources is an
error.

## Source facts and metrics

`definition-span` LOC is the count of physical lines from the line holding a
definition's `module`/`package` keyword through its `endmodule`/`endpackage`
line inclusive, including blank and comment lines. The start line is the one
Verilator reported; the tool scans forward for the end keyword, ignoring
`//` comments. A definition without an end keyword is an error.

Each module records `source`, `line`, `end_line`, `loc`, `category`
(`product` under `src/PROJECT/`, `common` under `src/common/`,
`simulation-only` under any `dv/` or `tools/` path, `vendor-opaque` for stub
files, otherwise `other`), `instance_count`, `specialization` (the Verilator
suffix after `origName__`, empty when none) and a summary. The summary is the
curated text from `wiki/src/common/rtl-diagram/summaries.json` overridden by
`WIKI_DIR/summaries.json` when present; this is the reviewed TL;DR. Without
a curated entry the tool falls back to the `//` comment block directly above
the declaration (include lines and blank lines tolerated) or, failing that,
the comment lines contiguous with the declaration line; a block containing
a license, copyright or notice line is rejected as a file header and
separator-only rows are dropped, so port and body comments are never
promoted. The source of the summary (`curated`, `source-header`, `none`,
`opaque-boundary`) is recorded, `build` prints every module without a
curated entry and `stats.modules_without_curated_summary` lists them.
Opaque modules always carry the opaque-boundary text. The Linux and Doom
selected design definitions (including packages and simulation fixtures) must
all have nonempty curated summaries. Linux common-definition membership is
checked per profile: the board adds the Virtual JTAG wrapper to the shared
simulation set. Every curated name must still be declared in the project
inventory, selected sources or common RTL; obsolete fixture summaries are
removed rather than exempted.

The unreached inventory lexically scans every `.sv`/`.v` under `rtl_roots`
for `module` declarations and accounts for each definition by its identity,
the pair (module name, normalized source path): a definition is reached only
when an elaborated module has that `origName` in that file. Two backend files
declaring one module name (for example the portable and Intel clock
wrappers) are two definitions, so the unselected file is listed as unreached
in that profile. The project model lists, by the same identity, definitions
reached by no documented profile and those reached by at least one. Each profile records every input file with its SHA-256, line count and
role (`design`, `opaque-stub` or `include`) plus a `closure` record. For an
elaborated profile the closure comes from Verilator's metadata file map and
is complete; every name in that map is normalized (`./` segments, absolute
paths under the repository) and must exist inside the repository, otherwise
the build fails naming it. For a blocked profile the closure is a recursive
lexical scan of `` `include "..." `` directives (tried from the repository
root, then the including file's directory) that ignores preprocessor
conditions; it is recorded as `complete: false` with any unresolved include
strings, and is never presented as the elaborated closure.

## Layout

Box area for a module with `loc` lines is
`min + (max - min) * (1 - exp(-loc / loc_scale))` square pixels; width is
`sqrt(area * aspect_ratio)` and height `area / width`, both rounded to 0.01.
This is monotonic and bounded; every instance of one specialization has the
same size.

Instances are placed in rows by hierarchy depth, counted along
parent-instance edges (generate scopes add no level, so a child always sits
exactly one row below its parent), with a fixed vertical gap. The model's
`stats.max_depth` and each instance's `depth` use the same count.
Siblings are ordered by a greedy chain that keeps instances sharing parent-
scope nets adjacent (nets reaching more than `sibling_link_max_fanout`
siblings are ignored), breaking ties by elaboration order. Each subtree owns a
contiguous horizontal band equal to the larger of its box and its children's
bands plus gaps; parents are centered over their children. The result records
node rectangles, the sibling order per parent, sibling links with shared-net
counts and row extents. The tool fails if any two boxes overlap.

## Viewer

`build` writes `PROJECT-rtl-diagram.json` (the model, sorted keys, indented)
and `PROJECT-rtl-diagram.html`. The HTML inlines
[`viewer.html`](../../../tools/rtl_diagram/viewer/viewer.html),
[`viewer.css`](../../../tools/rtl_diagram/viewer/viewer.css) and
[`viewer.js`](../../../tools/rtl_diagram/viewer/viewer.js) and embeds the
model in a `type="application/json"` script block with `</`, `<!--`, U+2028
and U+2029 escaped as JSON `\u` sequences; the title is HTML-escaped. The
JavaScript builds every element with DOM APIs and `textContent`, never
`innerHTML`, so instance, module, path and summary strings cannot inject
markup. No external resource URL occurs in any fetchable position (element
`src`, `href` or `data` attributes, CSS `@import` or `url()`). The SVG
`xmlns` namespace identifier and the Verilator documentation links quoted
verbatim in retained diagnostic text are inert strings, not resources, and
are never loaded.

Behavior: a profile selector; a searchable SVG canvas with drag panning and
wheel zoom; one focusable `role="button"` group per instance showing instance
name, module (with `#specialization`), LOC, opaque marker and generate scope;
Bezier parent-child edges; optional dashed sibling links (toggle button or
`l`); row labels by depth; a side panel with Details (path, module,
specialization, category, opaque note, generate scope, definition span, LOC
with metric name, instantiation site, instance count, summary and its source,
parent, ordered children, other instances of the module, parent-scope nets),
Modules (sortable-by-LOC table), Packages, Unreached (per profile and across
profiles), Provenance (head, profile identity, source owner, defines, opaque
list, Verilator version, warnings, command, per-source hashes, statistics)
and Legend (colors, LOC metric, area formula and constants, link rule,
keyboard). Keys: `Tab` between boxes; `↑` parent, `↓` first child, `←`/`→`
siblings in layout order, `Enter` details, `z` zoom to subtree, `f` fit, `+`/`-`
zoom, `/` focus search, `Esc` clear. Search dims non-matching boxes and
`Enter` in the search field selects the first match. A URL fragment equal to
an instance path selects it on load.

## Blocked profiles

When a profile carries `blocked` and Verilator fails, `build` records the
profile with the reason, the `%Error` lines (bounded), the intended command,
Verilator version and source hashes, zero instances and every declared module
in `unreached_modules`; the viewer shows the reason instead of boxes. A
blocked profile that elaborates successfully fails the build so the
configuration cannot keep a stale excuse. Without `blocked`, any elaboration
failure fails the build.

## Publication and freshness

`publish` and `check` share one staleness function over the complete input
closure. A model is stale (status `3`) when any of these differ from the
current repository: the model schema version; the render identity hash over
LOC metric, area-scaling constants, sibling fanout, `rtl_roots` and
`wiki_dir`; the scanned RTL inventory hash over every declared module span
and the SHA-256 of every HDL file under `rtl_roots` (a module added or
removed is named in the reason); the configured profile set or
a build that omitted a profile (`complete` is false, so a `--profile` partial
build is never publishable); any profile's identity hash over top, kind,
defines, ordered sources, source owner, opaque list, blocked reason and
summary; the SHA-256 of any recorded input file, which is every file in
Verilator's metadata file map (sources, opaque stubs and every included
header such as `macros.vh`) plus the profile's own sources; or the SHA-256
or set of tool inputs (the viewer HTML/CSS/JS and the common and project
`summaries.json`). `publish` additionally requires both build outputs and
rejects data containing the repository root, the home directory or common
local path prefixes before copying both files to `WIKI_DIR`; `check` also
verifies the HTML exists and reports `fresh` or `STALE` per project. Tool
Python source changes that alter output without changing these inputs bump
the model schema version.

Committed publication assets are the two files per project under
`wiki/src/PROJECT/rtl-diagram/` plus the optional `summaries.json`; the
[DevOps output policy](../../bkm/bkm_devops.md#output-and-evidence) owns
whether that exception applies. Verilator side outputs stay under `workdir/`.

## Tests

```sh
python3 -B -m unittest tools.rtl_diagram.tests.test_config
PYTHONPYCACHEPREFIX=workdir/pycache python3 -m unittest discover -s tools/rtl_diagram/tests -v
```

A rendered-interaction gate,
[`tests/browser_gate.py`](../../../tools/rtl_diagram/tests/browser_gate.py),
drives an already-installed Chromium-based browser headless over the DevTools
pipe (no TCP debugging port, temporary profile under `workdir/`, `file://`
URLs only, 30 s budget, the browser's own session and process group
terminated and waited for, stderr kept as a log under `workdir/`, profile
removed afterwards). Page http(s) requests are intercepted through CDP Fetch
and failed, and any attempt fails the gate; this is request interception,
not an operating-system network sandbox. It checks one focusable box per
instance, click-to-details, arrow-key hierarchy navigation, search
focus/select/clear, inert keys on a blocked profile, a malformed URL
fragment, the absence of page errors and the absence of network requests.
Its unittest wrapper runs only when `RTL_DIAGRAM_BROWSER` names the browser
and is invoked through discovery, because the tests import their shared
`support` module from the tests directory:

```sh
RTL_DIAGRAM_BROWSER=/usr/bin/google-chrome PYTHONPYCACHEPREFIX=workdir/pycache \
  timeout 30 python3 -m unittest discover -s tools/rtl_diagram/tests -p test_browser_gate.py -v
```

`--dry-run` on `browser_gate.py` prints the exact launch line without
starting anything. Nothing is installed or downloaded by the gate.

The suite runs without Verilator using the recorded
[fixture](../../../tools/rtl_diagram/fixtures/README.md) and a fake front end
that copies it. It covers configuration validation and every source owner
kind, definition spans and the LOC metric, header-summary extraction,
repeated/generate/conditional/array/specialized instances, package
separation, unreached inventory, curated summaries, warning counting, failure
and timeout propagation, area monotonicity and bounds, non-overlap on small,
deep, wide and repeated hierarchies, deterministic layout and output,
net-driven sibling ordering, JSON/HTML escaping, absence of network assets and
`innerHTML`, keyboard hooks, blocked-profile recording and lie detection,
publish/check freshness rejection for header, source-list, define, top,
summary and viewer changes, partial-build publish refusal, profile-set drift
and local-path rejection.
