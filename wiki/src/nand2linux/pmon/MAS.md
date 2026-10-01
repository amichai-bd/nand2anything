# PMON implementation

The [HAS](HAS.md) owns CSR addresses, event IDs and observable edge ordering.
`n2l_pkg::t_pmon_events` has one named boolean per event; `t_pmon_event` fixes
selector IDs and `t_pmon_cfg` stores a legalized selector. `pmon_selected` selects
one boolean with a finite case. Four 64-bit registers and four 6-bit selectors
live in `n2l_csr` beside the existing fixed counter state. A single macro clocks
each packed bank from explicit next-state logic with synchronous reset.

Control, MMU, I-cache, D-cache and memory-controller modules each publish a
combinational event struct with all unrelated fields zero. SoC combines the
three platform producers and passes their disjoint fields to CPU. CPU combines
control/MMU fields, adds fixed-source cycle and nontrap retirement events, and
passes the result to CSR. The OR is over disjoint fields, not a reduction of
multiple independently occurring events into one selector. There is no event
register between producer acceptance and bank sampling.

CSR address helpers include machine HPM counters, read aliases and selectors in
the existing counter-file hazard drain. Legalized writes carried by the retire
record update the corresponding bank member. Upper/lower writes replace only
the requested half of the old value, overriding that member's full increment.
The selector and inhibit next state cannot feed current-edge event selection.

Two passive MMU pending bits track whether the current fetch/data access already
started a logical miss. PTE retry does not clear them; advance/flush clears the
corresponding bit and fetch redirect clears the fetch bit. These bits influence
only PMON access/miss events. They never change walker state, TLB fill, request
qualification, trap results or CPU progress. WALK_ACTIVE includes the two PTE
response-alignment wait states: their edges remain part of the active walk even
though no PTE is issued or checked then. IDLE and held DONE do not count.

Consumers include canonical cached SoC, standalone ideal-memory CPU fixtures,
MMU epoch fixture and memory-controller fixtures. A standalone CPU supplies a
zero platform-event struct; this makes no cache/SDRAM measurement claim.
Physical resource/timing qualification is separate from focused Verilator DV.

The fetch adapter's two lifetime reservations bound I-TQ occupancy to at most
two of four entries. Its original ICACHE_QUEUE_BLOCKED predicate remains intact
and cannot fire for legal traffic. An assertion checks the TQ free-entry bound;
owner-credit backpressure is separately observable in DV, not a replacement event.
