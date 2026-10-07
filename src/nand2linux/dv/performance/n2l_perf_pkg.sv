// Simulation-only performance telemetry definitions (DV only, never product RTL).
// Owner: wiki/src/nand2linux/perf/HAS.md. The exclusive CPI classes below are the
// stable raw-name ABI of perf_counters.txt; src/nand2linux/tools/n2l_perf_schema.py
// maps each class to its top-level group. Append new classes; never renumber.
package n2l_perf_pkg;
    localparam int PHASES = 16;     // phase banks; phase 15 is the warmup bank
    localparam int PHASE_W = 4;

    typedef enum logic [5:0] {
        CPI_STARTUP,            // no instruction has entered the pipeline since reset
        CPI_RETIRE,             // a non-trap instruction retired
        CPI_TRAP_RETIRE,        // a trap/interrupt event retired
        CPI_FE_L1,              // retained-buffer miss served by an I-cache lookup in flight
        CPI_FE_PROBE,           // retained-buffer miss waiting on the D-cache probe
        CPI_FE_MEM,             // retained-buffer miss waiting on SDRAM service/return
        CPI_FE_ADMIT,           // retained-buffer miss not yet admitted (owner/TQ/cache ready)
        CPI_FE_FENCE,           // fence.i drain/sweep
        CPI_FE_UNCACHED,        // I-cache disabled: uncached word fetch
        CPI_XLATE_ITLB,         // fetch waits for an I-TLB walk
        CPI_XLATE_DWALK,        // Q102 held by a data walk (walk_hold)
        CPI_XLATE_HELD,         // held lr/sc/amo translation (mmu_stall)
        CPI_XLATE_REPLAY,       // bubbles of a D-TLB-miss replay
        CPI_DCACHE_MISS,        // whole pipe frozen by a blocking D-cache read miss
        CPI_MEM_ADMIT,          // data access not admitted by the D-cache (dmem_stall)
        CPI_LOAD_USE,           // load-use replay hold
        CPI_MULDIV,             // multiply/divide in progress
        CPI_ATOMIC,             // atomic sequence in progress
        CPI_REDIRECT_BRANCH,    // taken branch/jump refill bubbles
        CPI_REDIRECT_TRAP,      // trap, interrupt or xret redirect bubbles
        CPI_REDIRECT_REFETCH,   // fence.i / sfence.vma / satp successor refetch
        CPI_REPLAY_OTHER,       // non-translation replay bubbles
        CPI_SERIAL_CSR,         // counter-file CSR serialization
        CPI_SERIAL_GUARD,       // unverified-Q103 guard serialization
        CPI_SERIAL_IRQ,         // interrupt-line settle serialization
        CPI_WFI,                // wfi waiting for an interrupt
        CPI_HALTED,             // debug halt
        CPI_OTHER,              // unattributed remainder
        CPI_STORE_QUOTA,        // whole pipe frozen by the four-store-miss quota
        CPI_VALID               // tag only: the slot holds an instruction
    } t_cpi_class;
    localparam int CPI_CLASSES = 29;  // CPI_STARTUP .. CPI_STORE_QUOTA; CPI_VALID is never counted

    // Optional event-stream record types (events.bin; n2l_perf_trace.svh)
    typedef enum logic [7:0] {
        EV_NONE, EV_IBUF_MISS, EV_IC_HIT, EV_IC_MISS, EV_IC_REFILL, EV_PF_ISSUE, EV_PF_USE,
        EV_PF_EVICT_UNUSED, EV_TLB_MISS, EV_WALK_START, EV_WALK_END, EV_DC_MISS, EV_TQ_ALLOC,
        EV_TQ_FREE, EV_MC_ENQ, EV_MC_GRANT, EV_MC_DONE, EV_SDRAM_CMD, EV_CPU_RESUME, EV_PHASE,
        EV_FETCH_REDIRECT, EV_IC_PROMOTE, EV_FENCE_I, EV_TLB_REF, EV_TLB_FILL, EV_TLB_FLUSH
    } t_event;
endpackage
