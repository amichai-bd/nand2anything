# RTL Style Checker Product Requirements

## Purpose

The repository requires every product SystemVerilog file to follow one
register-macro style: blocking next-state logic plus canonical `N2A_*` macros,
`logic` nets, package-owned helpers, and macro-owned assertions and synthesis
selection. Reviewers and crewmates need a seconds-long, deterministic source
gate that finds a departure from that style before Verilator or a reviewer
does, without waiving product violations silently and without confusing
operators, strings, comments, or DV fixtures with product violations.

## User outcomes

The user can:

1. check one or more `src/<project>` trees and receive a nonzero status plus
   one `path:line: rule: text` line per violation;
2. print a per-project inventory of every rule count across the repository
   without failing, to schedule and track consumer migrations;
3. rely on the checker to distinguish `<=` comparisons from nonblocking
   assignments, ignore comments and string literals, exempt only the canonical
   macro definition bodies, allow package functions, allow DV fixtures to own
   processes, and accept a resolved bidirectional bus only when its owner has
   inventoried it;
4. run the checker's unit tests, which include adverse snippets for every
   rule, in well under a minute.

## Exclusions

The checker is lexical. It does not parse SystemVerilog, prove behavioral
equivalence, run Verilator, check placement of Linux/Doom files within
`rtl/{core,ls,other}`, or rewrite sources. Historical manifests, vendored
software, and third-party credits are outside `src/**/*.sv` scanning and are
never edited by it.
