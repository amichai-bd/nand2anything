// nand2linux warm-reset supervisor (wiki/src/nand2linux/reset/)
//----------------------------------------------------------
// 1. Present the reserved warm-reset register block on the n2l_bus device
//    window contract (window-local word index, positioned byte lanes, one
//    Q104H word answer, host word answered next cycle): CAPABILITY at +0x00
//    (read-only constant), STATUS at +0x04 (read-only), REQUEST at +0x08
//    (write-only, keyed). Every other word of the window reads zero and
//    ignores writes. No read has a side effect.
// 2. Accept exactly one request: a full-word write (all four positioned
//    lanes) of REQUEST_KEY to the REQUEST word while the supervisor is READY
//    and the platform reports cold readiness. A held or repeated request is
//    not accepted again until the whole sequence has completed.
// 3. Run the finite staged sequence of the reset MAS: stop admission
//    (quiesce_req), wait for the integration-owned producers_stopped, park
//    the SDRAM command engine (mem_quiesce, commit_pending), take the
//    registered memory_safe offer with a one-cycle reset_commit, assert the
//    functional reset rst_warm for at least RESET_PULSE_CYCLES and until the
//    engine reports reinit_done, release, and re-admit only after cold_ready.
//    Admission stays stopped (quiesce_req) and the old epoch stays
//    quarantined (epoch_blocked) through RELEASE_WAIT until readiness: no
//    producer runs and no memory transaction may exist between the commit
//    and the first new-epoch instruction.
// 4. Every wait is bounded; expiry latches FAULT (sticky until the cold
//    reset), keeps admission blocked, never asserts reset_commit late and
//    never retries. External cold reset (rst_cold) clears everything.
//----------------------------------------------------------
// Reset-domain ownership: this module lives in the cold-reset domain only
// (rst_cold = KEY0 / PLL-lock loss through the SoC synchroniser). It must
// never be reset by its own rst_warm output, or the accepted request is lost
// before it takes effect and the sequence can loop. rst_warm is a
// synchronous level in the SoC clock domain; the integration owner passes
// it through one synchroniser per consumer clock domain (n2l_reset_sync /
// n2a_reset_sync) and decides its relation to sdram_rst (reset MAS,
// "Integration boundary"). The PLL and FPGA configuration are never touched.
//
// Timing (all registered, SoC clock):
//   t   : accepted write in Q103H (ready_Q103H high)   -> phase QUIESCE at t+1
//   t+1 : quiesce_req high (the bus DONE reply of the write is in Q104H
//         at t+1; the reply itself is not delayed or suppressed)
//   S2  : producers_stopped sampled high in cycle u   -> SAFE_WAIT at u+1
//   S4  : memory_safe(v) && commit_pending(v)         -> reset_commit high
//         in cycle v+1 only; RESET_HOLD and rst_warm high from v+2
//   S5  : rst_warm held >= RESET_PULSE_CYCLES cycles and until reinit_done
//         has been sampled high at least once, then RELEASE_WAIT
//   S6  : cold_ready sampled high                     -> READY
// Bound rule (same as the Python model): an exit condition sampled in the
// BOUND-th cycle of a phase still exits; without it the phase enters FAULT
// at that edge. No bound value here is proven; the integration owner
// derives them (reset MAS "Bounds").
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_warm_reset #(
    // The exact request key ("WARM"), owned by the memory map
    parameter logic [31:0] REQUEST_KEY = n2l_pkg::N2L_WARM_RESET_REQUEST_KEY,
    // Capability word: a proposal (reset MAS "Register block"), not an ABI
    parameter logic [31:0] CAPABILITY  = 32'h5752_0100,
    // Finite bounds in SoC clocks. Provisional placeholders: none is a
    // proven bound (reset MAS "Bounds"); the integration owner overrides them.
    parameter int unsigned QUIESCE_BOUND_CYCLES = 2048,
    parameter int unsigned SAFE_BOUND_CYCLES    = 256,
    parameter int unsigned RESET_PULSE_CYCLES   = 16,
    parameter int unsigned REINIT_BOUND_CYCLES  = 8192,
    parameter int unsigned READY_BOUND_CYCLES   = 8192
)
(
    input  logic                         clk,
    // Cold reset only (button / PLL-lock loss), never this module's rst_warm
    input  logic                         rst_cold,

    // n2l_bus device window: core Q103H word request answered in Q104H,
    // host word request answered the next cycle (the CLINT/PLIC contract)
    input  logic                         ready_Q103H,
    input  n2l_pkg::t_mem_word_req        req_Q103H,
    input  n2l_pkg::t_mem_word_req        host_req,
    output logic [n2l_pkg::RV_XLEN-1:0]   rd_word_Q104H,
    output logic [n2l_pkg::RV_XLEN-1:0]   host_rd_word,

    // Platform handshake (integration obligations, reset MAS)
    // S0: memory initialised and both caches swept; a request is refused
    //     (not latched) while low
    input  logic                         cold_ready,
    // S1: stop new admission at every producer (OR into debug_halt_req,
    //     host-arm refusal, cache admission stop)
    output logic                         quiesce_req,
    // S2: no admitted work remains anywhere (integration-owned AND term)
    input  logic                         producers_stopped,
    // S3: SDRAM command engine finishes its phase and parks in SAFE_HOLD
    output logic                         mem_quiesce,
    // S4: defer optional refresh; the engine's registered safe offer; the
    //     one-cycle commit the engine consumes in SAFE_HOLD
    output logic                         commit_pending,
    input  logic                         memory_safe,
    output logic                         reset_commit,
    // S5: functional reset level for every warm-reset consumer
    output logic                         rst_warm,
    // S5/S6: engine finished REINIT (level or pulse; sampled at least once)
    input  logic                         reinit_done,
    // Old-epoch quarantine from the commit through complete functional
    // release (readiness); low during the pre-commit drain
    output logic                         epoch_blocked,
    // Sticky fail-closed latch and the busy level for status/LEDs
    output logic                         warm_failed,
    output logic                         warm_busy
);
    import n2l_pkg::t_warm_reset_phase;
    import n2l_pkg::PHASE_READY;
    import n2l_pkg::PHASE_QUIESCE;
    import n2l_pkg::PHASE_SAFE_WAIT;
    import n2l_pkg::PHASE_RESET_HOLD;
    import n2l_pkg::PHASE_RELEASE_WAIT;
    import n2l_pkg::PHASE_FAULT;

    //----------------------------------------------------------
    // Register block layout (window-local word indexes)
    //----------------------------------------------------------

    // Offsets owned by the memory map (regions.n2l_warm_reset / registers.n2l_warm_reset)
    localparam logic [n2l_pkg::RV_ADDR_W-1:0] CAPABILITY_WORD = n2l_pkg::N2L_WARM_RESET_CAPABILITY_OFFSET >> 2;
    localparam logic [n2l_pkg::RV_ADDR_W-1:0] STATUS_WORD     = n2l_pkg::N2L_WARM_RESET_STATUS_OFFSET >> 2;
    localparam logic [n2l_pkg::RV_ADDR_W-1:0] REQUEST_WORD    = n2l_pkg::N2L_WARM_RESET_REQUEST_OFFSET >> 2;

    // STATUS bit positions (reset MAS "Register block")
    localparam int STATUS_PHASE_LSB   = 0;   // [3:0]
    localparam int STATUS_BUSY_BIT    = 4;
    localparam int STATUS_FAULT_BIT   = 5;
    localparam int STATUS_READY_BIT   = 6;   // a request would be accepted now
    localparam int STATUS_RST_BIT     = 7;   // rst_warm level

    //----------------------------------------------------------
    // Phases
    //----------------------------------------------------------
    // n2l_pkg::t_warm_reset_phase (imported above)

    `N2A_ASSERT_PARAM(g_quiesce_bound, QUIESCE_BOUND_CYCLES >= 1,
        "n2l_warm_reset QUIESCE_BOUND_CYCLES must be positive")
    // The registered engine recurrence needs three SAFE_WAIT cycles to commit
    // (pending seen, offer registered, commit registered); a shorter bound
    // can never commit and always faults (reset MAS "Bounds")
    `N2A_ASSERT_PARAM(g_safe_bound, SAFE_BOUND_CYCLES >= 3,
        "n2l_warm_reset SAFE_BOUND_CYCLES must cover the registered offer/commit (>= 3)")
    `N2A_ASSERT_PARAM(g_reset_pulse, RESET_PULSE_CYCLES >= 2,
        "n2l_warm_reset RESET_PULSE_CYCLES must cover a two-stage synchroniser")
    `N2A_ASSERT_PARAM(g_reinit_bound, REINIT_BOUND_CYCLES >= RESET_PULSE_CYCLES,
        "n2l_warm_reset REINIT_BOUND_CYCLES must not be shorter than the pulse")
    `N2A_ASSERT_PARAM(g_ready_bound, READY_BOUND_CYCLES >= 1,
        "n2l_warm_reset READY_BOUND_CYCLES must be positive")

    //----------------------------------------------------------
    // State
    //----------------------------------------------------------

    t_warm_reset_phase phase_q;
    t_warm_reset_phase phase_d;
    // Cycles spent in the current phase (saturating, wide enough for any bound)
    logic [31:0]  elapsed_q;
    logic [31:0]  elapsed_d;
    // One-shot commit: high for exactly one cycle after a qualified offer
    logic         reset_commit_q;
    logic         reset_commit_d;
    // reinit_done seen at least once during RESET_HOLD
    logic         reinit_seen_q;
    logic         reinit_seen_d;
    // Fail-closed output levels latched at FAULT entry
    logic         fault_mem_quiesce_q;
    logic         fault_mem_quiesce_d;
    logic         fault_rst_warm_q;
    logic         fault_rst_warm_d;
    // FAULT entered at or after the commit: the old epoch stays quarantined
    logic         fault_epoch_q;
    logic         fault_epoch_d;

    logic         accepting;
    logic         core_request;
    logic         host_request;
    logic         request_accept;
    logic         phase_busy;
    logic         timeout;
    logic [31:0]  bound;
    logic [31:0]  status_word;
    logic [31:0]  core_read_word;
    logic [31:0]  host_read_word;

    //----------------------------------------------------------
    // Request decode: exact word, all four positioned lanes, exact key
    //----------------------------------------------------------

    // The core arm lands once, under ready_Q103H, like the 16550: a request
    // held across a stall is one transaction, not a repeated write
    assign core_request = ready_Q103H && req_Q103H.wr_en &&
                          (req_Q103H.word_idx == REQUEST_WORD) &&
                          (req_Q103H.lane_wr_en == n2l_pkg::MEM_BYTE_EN_WORD) &&
                          (req_Q103H.wr_word == REQUEST_KEY);
    assign host_request = host_req.wr_en &&
                          (host_req.word_idx == REQUEST_WORD) &&
                          (host_req.lane_wr_en == n2l_pkg::MEM_BYTE_EN_WORD) &&
                          (host_req.wr_word == REQUEST_KEY);
    assign accepting      = (phase_q == PHASE_READY) && cold_ready;
    assign request_accept = accepting && (core_request || host_request);

    //----------------------------------------------------------
    // Sequencer
    //----------------------------------------------------------

    always_comb begin
        case (phase_q)
            PHASE_QUIESCE:      bound = 32'(QUIESCE_BOUND_CYCLES);
            PHASE_SAFE_WAIT:    bound = 32'(SAFE_BOUND_CYCLES);
            PHASE_RESET_HOLD:   bound = 32'(REINIT_BOUND_CYCLES);
            PHASE_RELEASE_WAIT: bound = 32'(READY_BOUND_CYCLES);
            default:            bound = 32'hffff_ffff;
        endcase
    end
    // This is the BOUND-th cycle of the phase (elapsed_q counts from 0)
    assign timeout = (elapsed_q + 32'd1) >= bound;

    always_comb begin
        phase_d             = phase_q;
        elapsed_d           = (elapsed_q == 32'hffff_ffff) ? elapsed_q : elapsed_q + 32'd1;
        reset_commit_d      = 1'b0;
        reinit_seen_d       = reinit_seen_q;
        fault_mem_quiesce_d = fault_mem_quiesce_q;
        fault_rst_warm_d    = fault_rst_warm_q;
        fault_epoch_d       = fault_epoch_q;

        case (phase_q)
            PHASE_READY: begin
                elapsed_d     = '0;
                reinit_seen_d = 1'b0;
                if (request_accept) phase_d = PHASE_QUIESCE;
            end
            // S1/S2: admission stopped; wait for the drain of admitted work
            PHASE_QUIESCE: begin
                if (producers_stopped) begin
                    phase_d   = PHASE_SAFE_WAIT;
                    elapsed_d = '0;
                end else if (timeout) begin
                    phase_d             = PHASE_FAULT;
                    fault_mem_quiesce_d = 1'b0;
                    fault_rst_warm_d    = 1'b0;
                end
            end
            // S3/S4: engine parked; take the registered offer once
            PHASE_SAFE_WAIT: begin
                reset_commit_d = memory_safe && commit_pending && !reset_commit_q;
                if (reset_commit_q) begin
                    phase_d   = PHASE_RESET_HOLD;
                    elapsed_d = '0;
                end else if (timeout) begin
                    phase_d             = PHASE_FAULT;
                    reset_commit_d      = 1'b0;
                    fault_mem_quiesce_d = 1'b1;
                    fault_rst_warm_d    = 1'b0;
                end
            end
            // S5: functional reset held for the pulse and until REINIT is done
            PHASE_RESET_HOLD: begin
                reinit_seen_d = reinit_seen_q || reinit_done;
                if (((elapsed_q + 32'd1) >= 32'(RESET_PULSE_CYCLES)) && reinit_seen_d) begin
                    phase_d   = PHASE_RELEASE_WAIT;
                    elapsed_d = '0;
                end else if (timeout) begin
                    phase_d             = PHASE_FAULT;
                    fault_mem_quiesce_d = 1'b0;
                    fault_rst_warm_d    = 1'b1;
                    fault_epoch_d       = 1'b1;
                end
            end
            // S6: released; re-admit only after the platform is cold-ready again
            PHASE_RELEASE_WAIT: begin
                if (cold_ready) begin
                    phase_d   = PHASE_READY;
                    elapsed_d = '0;
                end else if (timeout) begin
                    phase_d             = PHASE_FAULT;
                    fault_mem_quiesce_d = 1'b0;
                    fault_rst_warm_d    = 1'b0;
                    fault_epoch_d       = 1'b1;
                end
            end
            // Sticky until the cold reset
            PHASE_FAULT: begin
                elapsed_d = elapsed_q;
            end
            default: begin
                phase_d = PHASE_FAULT;
            end
        endcase
    end

    `N2A_DFF_RST_VAL(phase_q, phase_d, clk, rst_cold, PHASE_READY)
    `N2A_DFF_RST(elapsed_q, elapsed_d, clk, rst_cold)
    `N2A_DFF_RST(reset_commit_q, reset_commit_d, clk, rst_cold)
    `N2A_DFF_RST(reinit_seen_q, reinit_seen_d, clk, rst_cold)
    `N2A_DFF_RST(fault_mem_quiesce_q, fault_mem_quiesce_d, clk, rst_cold)
    `N2A_DFF_RST(fault_rst_warm_q, fault_rst_warm_d, clk, rst_cold)
    `N2A_DFF_RST(fault_epoch_q, fault_epoch_d, clk, rst_cold)

    //----------------------------------------------------------
    // Outputs (pure functions of the registered phase)
    //----------------------------------------------------------

    assign phase_busy     = (phase_q != PHASE_READY);
    // Admission stays stopped from acceptance through readiness (RELEASE_WAIT
    // included) and in every fault
    assign quiesce_req    = phase_busy;
    // Decode the next phase into explicit next-edge level registers. These
    // preserve the phase recurrence without adding a supervisor cycle, and
    // retain single-cycle 10 ns paths into the related memory domain.
    logic mem_quiesce_d, commit_pending_d;
    assign mem_quiesce_d = (phase_d == PHASE_SAFE_WAIT) ||
                           ((phase_d == PHASE_FAULT) && fault_mem_quiesce_d);
    assign commit_pending_d = (phase_d == PHASE_SAFE_WAIT) && !reset_commit_d;
    `N2A_DFF_RST(mem_quiesce, mem_quiesce_d, clk, rst_cold)
    `N2A_DFF_RST(commit_pending, commit_pending_d, clk, rst_cold)
    assign reset_commit   = reset_commit_q;
    assign rst_warm       = (phase_q == PHASE_RESET_HOLD) ||
                            ((phase_q == PHASE_FAULT) && fault_rst_warm_q);
    // Old-epoch quarantine: from the commit (RESET_HOLD) through complete
    // functional release (RELEASE_WAIT ends at readiness), held in a fault
    // entered at or after the commit; never during the pre-commit drain
    assign epoch_blocked  = (phase_q == PHASE_RESET_HOLD) || (phase_q == PHASE_RELEASE_WAIT) ||
                            ((phase_q == PHASE_FAULT) && fault_epoch_q);
    assign warm_failed    = (phase_q == PHASE_FAULT);
    assign warm_busy      = phase_busy;

    //----------------------------------------------------------
    // Register reads (side-effect free)
    //----------------------------------------------------------

    always_comb begin
        status_word = '0;
        status_word[STATUS_PHASE_LSB +: 4] = phase_q;
        status_word[STATUS_BUSY_BIT]       = phase_busy;
        status_word[STATUS_FAULT_BIT]      = warm_failed;
        status_word[STATUS_READY_BIT]      = accepting;
        status_word[STATUS_RST_BIT]        = rst_warm;
    end

    always_comb begin
        case (req_Q103H.word_idx)
            CAPABILITY_WORD: core_read_word = CAPABILITY;
            STATUS_WORD:     core_read_word = status_word;
            default:         core_read_word = '0;   // REQUEST and reserved words read zero
        endcase
        case (host_req.word_idx)
            CAPABILITY_WORD: host_read_word = CAPABILITY;
            STATUS_WORD:     host_read_word = status_word;
            default:         host_read_word = '0;
        endcase
    end

    // Q103H -> Q104H: the word answers next cycle, like the CLINT
    `N2A_DFF_RST_EN(rd_word_Q104H, core_read_word, clk, ready_Q103H, rst_cold, '0)
    logic host_rd_word_update_enable;
    assign host_rd_word_update_enable = host_req.rd_en;
    `N2A_DFF_RST_EN(host_rd_word, host_read_word, clk, host_rd_word_update_enable, rst_cold, '0)

    // The core request's read bit has no consumer here (a read is answered
    // from the word index alone); witnessed explicitly (project idiom)
    logic unused_record_fields;
    assign unused_record_fields = ^{req_Q103H.rd_en};

    //----------------------------------------------------------
    // Assertions (local invariants of the reset MAS)
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(warm_reset_phase_known, clk, rst_cold, phase_q)
    `N2A_ASSERT_ERROR_KNOWN(warm_reset_req_known, clk, rst_cold, req_Q103H)
    `N2A_ASSERT_ERROR_KNOWN(warm_reset_host_req_known, clk, rst_cold, host_req)
    `N2A_ASSERT_ERROR_KNOWN(warm_reset_handshake_known, clk, rst_cold,
                            {ready_Q103H, cold_ready, producers_stopped, memory_safe, reinit_done})
    // The commit is a one-cycle pulse and follows a qualified offer only
    `N2A_ASSERT_ERROR_NEVER(warm_reset_commit_two_cycles, clk, rst_cold,
                            reset_commit && $past(reset_commit))
    `N2A_ASSERT_ERROR(warm_reset_commit_follows_offer, clk, rst_cold,
                      reset_commit |-> ($past(memory_safe) && $past(commit_pending) &&
                                        ($past(phase_q) == PHASE_SAFE_WAIT)))
    // The functional reset is never asserted in the commit cycle or before it
    `N2A_ASSERT_ERROR_NEVER(warm_reset_rst_during_commit, clk, rst_cold, reset_commit && rst_warm)
    `N2A_ASSERT_ERROR(warm_reset_rst_only_in_hold_or_fault, clk, rst_cold,
                      rst_warm |-> ((phase_q == PHASE_RESET_HOLD) || (phase_q == PHASE_FAULT)))
    // A request is accepted only in READY with cold readiness
    `N2A_ASSERT_ERROR(warm_reset_accept_only_ready, clk, rst_cold,
                      request_accept |-> ((phase_q == PHASE_READY) && cold_ready))
    // FAULT is sticky within a cold-reset epoch. A reset edge samples the
    // old FAULT before clearing it, so exclude that history after release.
    `N2A_ASSERT_ERROR(warm_reset_fault_sticky, clk, rst_cold,
                      ($past(phase_q == PHASE_FAULT) && $past(!rst_cold)) |->
                          ((phase_q == PHASE_FAULT) && quiesce_req && !reset_commit))
    // The pulse is honoured: no release before RESET_PULSE_CYCLES cycles of hold
    `N2A_ASSERT_ERROR(warm_reset_pulse_honoured, clk, rst_cold,
                      ((phase_q == PHASE_RELEASE_WAIT) && ($past(phase_q) == PHASE_RESET_HOLD)) |->
                          ($past(elapsed_q) + 32'd1 >= 32'(RESET_PULSE_CYCLES)))
    // No late commit: a timeout in SAFE_WAIT never coincides with a commit
    `N2A_ASSERT_ERROR_NEVER(warm_reset_late_commit, clk, rst_cold,
                            (phase_q == PHASE_FAULT) && reset_commit)
    // Quarantine covers every cycle of the functional reset and the release
    // wait, never the drain before the commit; admission stays stopped while busy
    `N2A_ASSERT_ERROR(warm_reset_epoch_covers_release, clk, rst_cold,
                      (rst_warm || (phase_q == PHASE_RELEASE_WAIT)) |-> epoch_blocked)
    `N2A_ASSERT_ERROR_NEVER(warm_reset_epoch_before_commit, clk, rst_cold,
                            epoch_blocked && ((phase_q == PHASE_QUIESCE) || (phase_q == PHASE_SAFE_WAIT)))
    `N2A_ASSERT_ERROR(warm_reset_busy_stops_admission, clk, rst_cold, warm_busy |-> quiesce_req)

endmodule
