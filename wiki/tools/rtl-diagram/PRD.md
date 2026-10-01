# RTL Diagram Product Requirements

## Purpose

Readers of a project wiki need to see how the delivered hardware is actually
composed: which module instances exist once a named top is elaborated, how
they nest, how large each definition is, and where each one lives in source.
Directory listings and hand-drawn block diagrams drift from the RTL and hide
repeated or conditionally generated instances. The RTL diagram tool derives
the picture from the same Verilator front end that compiles the design and
publishes it as one offline HTML file per project.

## User outcomes

The user can:

1. open a project's diagram from its wiki entry, offline, without any network
   asset, and switch between that project's documented elaboration profiles;
2. see one clickable, keyboard-reachable box per elaborated module instance,
   including every repeated instance, generate-loop iteration and instance
   array element, arranged by real parent/child hierarchy;
3. read, for any box, the full instance path, module and parameter
   specialization, source file and definition line span, LOC, category,
   direct children, other instances of the same module, and a concise
   reviewed summary;
4. find instances by path or module name, and navigate parent, child and
   sibling boxes with the keyboard;
5. tell which project RTL modules are not reached from a profile's top, and
   which are unreached in every documented profile, without any invented
   instance;
6. see vendor primitives as explicitly opaque boundaries whose internals were
   not elaborated;
7. know the exact top, defines, source list owner, per-source SHA-256,
   Verilator version and command that produced a diagram, and have a fast
   command reject a published diagram whose sources have changed.

## Requirements

- Hierarchy comes only from Verilator elaboration metadata (`--json-only`).
  Lexical instance discovery is used solely to inventory declared-but-unreached
  modules and to measure definition spans; it never creates instances.
- Every documented profile names its top and takes its ordered source list
  from the owning fact (a registry target, a board JSON list, or a Quartus
  settings file). The diagram configuration never lists RTL files itself.
- Simulation and synthesis profiles are separate selectable views. Cached and
  retained Linux designs are separate profiles. Profiles are never merged into
  a composite design that was not elaborated.
- Box area grows monotonically with the module definition LOC under a
  documented, bounded formula so tiny modules stay clickable and large modules
  do not dominate. Repeated instances of one specialization share one size.
  LOC is shown exactly and defined in the legend; it is not resource count,
  timing or FPGA utilization.
- Placement is deterministic: identical inputs give identical output bytes.
  Boxes never overlap; children sit below their parent; siblings that share
  parent-scope nets are placed adjacently to shorten links and reduce
  crossings.
- The viewer is one self-contained HTML file with embedded CSS, JavaScript
  and JSON, no framework and no external request. Data is never interpreted
  as markup.
- Packages are reported as supplemental source information, not drawn as
  instances.
- A profile that the installed Verilator cannot elaborate is published as an
  explicit blocked profile with the tool's error excerpt, never as an empty or
  fabricated hierarchy, and the configuration must say so.
- Generation is bounded by an explicit per-profile timeout and runs only the
  Verilator front end: no C++ compilation, simulation or synthesis.
- Published assets contain no local machine paths and record the repository
  head they were generated from.

## Exclusions

- No RTL redesign, waveform or live hardware view.
- No claim about vendor megafunction internals, timing or utilization.
- No automatic regeneration in CI; freshness is checked, regeneration is an
  explicit reviewed action recorded in the owning issue/MR.
- No web framework, bundler, CDN or build step for the viewer.
