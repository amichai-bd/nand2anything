# Offline Cache Model Product Requirements

## Purpose

Cache geometry and policy choices (capacity, associativity, line size,
write allocation, prefetch, the split between instruction and data caches)
decide how much of a soft CPU's time is lost to memory. Changing RTL to try
each option costs hours of simulation per point. Engineers need a fast,
deterministic, project-neutral model that replays a recorded access stream
through many configurations in minutes, attributes the misses to named
address ranges, and estimates the stall cycles under a given memory latency,
so that only measured winners are implemented in RTL.

## User outcomes

The user can:

1. record an access stream from any project's simulation, convert it to one
   documented trace format (time, address, PC, read/write/fetch, size, and
   window markers such as frame boundaries), and replay it offline;
2. replay one I-cache plus D-cache configuration, varying capacity, ways,
   line size, LRU or tree-PLRU replacement, write-allocate versus
   write-no-allocate with a coalescing write buffer, and next-line prefetch
   into a small buffer with an optional same-page restriction;
3. get read misses, write misses, writebacks, prefetch and write-buffer
   activity, and estimated stall cycles per window, under a configurable
   per-line read and write cost on one shared memory channel;
4. attribute misses to address ranges given in configuration (optionally
   refined by the PC range that made the access), never to symbols hard-coded
   in the tool;
5. estimate the Intel M9K blocks a geometry needs, to check it against a
   board's embedded-memory budget;
6. run the model's unit tests in seconds.

Project wrappers (for example the nand2doom study) own capturing their
harness's stream, resolving their own address regions, measuring their
memory latencies and deciding which configurations to compare.

## Exclusions

The model is not cycle-accurate RTL. It models blocking caches with one CPU
access at a time and one memory transaction in flight; it does not model
pipeline overlap between a fetch miss and a data miss beyond their shared
channel, SDRAM bank or refresh state, or coherence. Its stall estimates are
planning projections that must be re-measured in RTL. It does not run
simulators, parse ELF files or know any project's address map.
