// Platform-level interrupt controller (PLIC): priorities, pending, enables,
// thresholds, claim/complete for hart 0 M (context 0) and S (context 1)
//----------------------------------------------------------
// 1. Hold the per-source priority, the per-context enable bits and threshold,
//    and the per-source gateway state behind the n2l_bus device window at
//    N2L_PLIC_BASE_ADDR (RISC-V PLIC 1.0 register layout).
// 2. Gate the level-sensitive sources: a source is pending while its level is
//    high and no claim of it is outstanding; a claim closes its gateway, the
//    matching complete reopens it (a still-high level pends again at once).
// 3. Serve the core (Q103H word request, Q104H word) and the host port; a read
//    of a context's claim/complete word is that context's claim.
// 4. Drive one external-interrupt line per context: context 0 is mip.MEIP,
//    context 1 the external half of mip.SEIP.
//----------------------------------------------------------
// Register words (window-local byte offset, cfg/memory_map.yaml
// registers.plic): priority[s] at +4*s for s in 1..PLIC_SOURCE_COUNT (word 0
// is source 0, "no interrupt", read-only zero), pending at +0x1000 (bits
// PLIC_SOURCE_COUNT:1, read-only), enable[c] at +0x2000 + 0x80*c, threshold[c]
// at +0x200000 + 0x1000*c, claim/complete[c] at +0x200004 + 0x1000*c. Priority
// and threshold are WARL to 0..PLIC_PRIORITY_MAX (the low PRIO_W bits land,
// the rest read zero); every other word of the window reads zero and ignores
// writes. Accesses are word-shaped: the positioned byte lanes are merged into
// the addressed word like the CLINT, so a narrower store lands its lanes and a
// narrower load of the claim word still claims. The lines reflect a core write
// or claim landing in the current cycle (write-through, like rv_clint), so the
// instruction after a PLIC store or claim already observes the new state
// (wiki/src/dv/golden-model.md "Interrupt Synchronization"). A core access is
// applied once, when ready_Q103H advances the slot, because a claim is not
// idempotent. Simulation-only: a real SoC reclocks the lines (roadmap M8).
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_plic
(
    input  logic                                   clk,
    input  logic                                   rst,
    input  logic                                   ready_Q103H,  // data response advance enable

    // Core word access (window-local word index from n2l_bus)
    input  n2l_pkg::t_mem_word_req                  req_Q103H,
    // Host/image-load word access, served every cycle
    input  n2l_pkg::t_mem_word_req                  host_req,

    output logic [n2l_pkg::RV_XLEN-1:0]             rd_word_Q104H,
    output logic [n2l_pkg::RV_XLEN-1:0]             host_rd_word,

    // Level-sensitive interrupt sources; bit 0 is source 0 ("no interrupt")
    // and is ignored, bit 1 is reserved for the 16550 UART (#44/#45)
    input  logic [n2l_pkg::PLIC_SOURCE_COUNT:0]     irq_sources,

    // Per-context external interrupt pending: [0] -> mip.MEIP, [1] -> mip.SEIP
    output logic [n2l_pkg::PLIC_CONTEXT_COUNT-1:0]  ctx_eip
);

    //----------------------------------------------------------
    // Geometry and register word indexes inside the window
    //----------------------------------------------------------

    localparam int N_SRC  = n2l_pkg::PLIC_SOURCE_COUNT;
    localparam int N_CTX  = n2l_pkg::PLIC_CONTEXT_COUNT;
    localparam int PRIO_W = $clog2(n2l_pkg::PLIC_PRIORITY_MAX + 1);
    localparam int ID_W   = $clog2(N_SRC + 1);


    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    // Index 0 is source 0 ("no interrupt"): never written, reads zero
    logic [PRIO_W-1:0]  priority_q [0:N_SRC];
    logic [PRIO_W-1:0]  next_priority [0:N_SRC];
    logic [N_SRC:1]     enable_q [0:N_CTX-1];
    logic [N_SRC:1]     next_enable [0:N_CTX-1];
    logic [PRIO_W-1:0]  threshold_q [0:N_CTX-1];
    logic [PRIO_W-1:0]  next_threshold [0:N_CTX-1];
    // Gateway in service: set by a claim, cleared by the matching complete
    logic [N_SRC:1]     claimed_q;
    logic [N_SRC:1]     next_claimed;
    logic [N_SRC:1]     pending;
    logic [N_SRC:1]     next_pending;
    logic [ID_W-1:0]    claim_id [0:N_CTX-1];
    // Sources taken into service by this cycle's claims (core or host)
    logic [N_SRC:1]     claim_set;
    logic               core_apply_Q103H;
    logic               core_claim_Q103H [0:N_CTX-1];
    logic               host_claim [0:N_CTX-1];

    // Core write first, host write second: a same-cycle collision lands in the
    // documented order (host after core), as in rv_clint
    n2l_pkg::t_mem_word_req write_reqs [0:1];
    logic                  write_apply [0:1];

    assign write_reqs[0]  = req_Q103H;
    assign write_reqs[1]  = host_req;
    // A held core slot re-presents its request; it lands once, on the advance
    assign core_apply_Q103H = ready_Q103H;
    assign write_apply[0] = core_apply_Q103H;
    assign write_apply[1] = 1'b1;

    //----------------------------------------------------------
    // Gateways and per-context selection (decode helpers: n2l_pkg::plic_*)
    //----------------------------------------------------------

    // Level-sensitive gateway: a source pends while its level is high and it
    // is not in service; a level that drops before the claim withdraws it
    assign pending = irq_sources[N_SRC:1] & ~claimed_q;

    // Highest-priority pending and enabled source of a context, lowest id on
    // a tie, zero when nothing qualifies (priority 0 never interrupts). The
    // threshold does not filter the claim (PLIC spec "Interrupt Claim
    // Process"), only the context's line below
    always_comb begin
        for (int c = 0; c < N_CTX; c++) begin
            claim_id[c] = n2l_pkg::plic_select_source(pending & enable_q[c], priority_q);
        end
    end

    //----------------------------------------------------------
    // Claims: a read of a context's claim word takes claim_id into service
    //----------------------------------------------------------

    always_comb begin
        for (int c = 0; c < N_CTX; c++) begin
            core_claim_Q103H[c] = req_Q103H.rd_en && core_apply_Q103H &&
                                  n2l_pkg::plic_is_claim_word(req_Q103H.word_idx, c);
            host_claim[c]       = host_req.rd_en && n2l_pkg::plic_is_claim_word(host_req.word_idx, c);
        end
    end

    //----------------------------------------------------------
    // Next-state: lane-merged register writes, claims, completes
    //----------------------------------------------------------

    always_comb begin
        logic [n2l_pkg::RV_XLEN-1:0] merged;
        logic [ID_W-1:0]            src;
        logic [ID_W-1:0]            complete_id;
        for (int s = 0; s <= N_SRC; s++) next_priority[s] = priority_q[s];
        for (int c = 0; c < N_CTX; c++) begin
            next_enable[c]    = enable_q[c];
            next_threshold[c] = threshold_q[c];
        end
        merged       = '0;
        src          = '0;
        complete_id  = '0;

        // Claims close the gateway of the selected source (core then host;
        // both contexts may claim in one cycle)
        claim_set = '0;
        for (int c = 0; c < N_CTX; c++) begin
            if ((core_claim_Q103H[c] || host_claim[c]) && (claim_id[c] != '0))
                claim_set[claim_id[c]] = 1'b1;
        end
        next_claimed = claimed_q | claim_set;

        for (int i = 0; i < 2; i++) begin
            if (write_reqs[i].wr_en && write_apply[i]) begin
                src = n2l_pkg::plic_priority_source(write_reqs[i].word_idx);
                // priority[src]: WARL to 0..PLIC_PRIORITY_MAX (low bits land)
                if (src != '0) begin
                    merged = n2l_pkg::mmio_merge_word(n2l_pkg::RV_XLEN'(next_priority[src]),
                                                     write_reqs[i].wr_word, write_reqs[i].lane_wr_en);
                    next_priority[src] = merged[PRIO_W-1:0];
                end
                for (int c = 0; c < N_CTX; c++) begin
                    // enable[c]: bit 0 (source 0) is read-only zero
                    if (n2l_pkg::plic_is_enable_word(write_reqs[i].word_idx, c)) begin
                        merged = n2l_pkg::mmio_merge_word(n2l_pkg::RV_XLEN'({next_enable[c], 1'b0}),
                                                         write_reqs[i].wr_word, write_reqs[i].lane_wr_en);
                        next_enable[c] = merged[N_SRC:1];
                    end
                    // threshold[c]: same WARL range as a priority
                    if (n2l_pkg::plic_is_threshold_word(write_reqs[i].word_idx, c)) begin
                        merged = n2l_pkg::mmio_merge_word(n2l_pkg::RV_XLEN'(next_threshold[c]),
                                                         write_reqs[i].wr_word, write_reqs[i].lane_wr_en);
                        next_threshold[c] = merged[PRIO_W-1:0];
                    end
                    // complete: reopen the gateway of a source enabled for the
                    // context; any other id is silently ignored (PLIC spec)
                    if (n2l_pkg::plic_is_claim_word(write_reqs[i].word_idx, c)) begin
                        merged = n2l_pkg::mmio_merge_word('0, write_reqs[i].wr_word,
                                                         write_reqs[i].lane_wr_en);
                        if ((merged <= n2l_pkg::RV_XLEN'(N_SRC)) && (merged != '0)) begin
                            complete_id = merged[ID_W-1:0];
                            if (enable_q[c][complete_id]) next_claimed[complete_id] = 1'b0;
                        end
                    end
                end
            end
        end
    end

    //----------------------------------------------------------
    // Interrupt lines: write-through so the successor of a PLIC access sees it
    //----------------------------------------------------------

    assign next_pending = irq_sources[N_SRC:1] & ~next_claimed;

    // A context's line: some pending source it enables outranks its threshold
    always_comb begin
        for (int c = 0; c < N_CTX; c++) begin
            ctx_eip[c] = n2l_pkg::plic_context_eip(next_pending, next_enable[c], next_priority, next_threshold[c]);
        end
    end

    //----------------------------------------------------------
    // Registers
    //----------------------------------------------------------

    `N2A_DFF_ARRAY_RST_EN(priority_q, next_priority, clk, 1'b1, rst)
    `N2A_DFF_ARRAY_RST_EN(enable_q, next_enable, clk, 1'b1, rst)
    `N2A_DFF_ARRAY_RST_EN(threshold_q, next_threshold, clk, 1'b1, rst)
    `N2A_DFF_RST(claimed_q, next_claimed, clk, rst)

    // Q103H -> Q104H: the word answers next cycle, like the flat RAM; the claim
    // value is the pre-claim selection
    logic [n2l_pkg::RV_XLEN-1:0] rd_word_Q104H_next;
    assign rd_word_Q104H_next = n2l_pkg::plic_read_word(req_Q103H.word_idx, priority_q, pending, enable_q, threshold_q, claim_id);
    `N2A_DFF_RST_EN(rd_word_Q104H, rd_word_Q104H_next, clk, ready_Q103H, rst, '0)
    logic [n2l_pkg::RV_XLEN-1:0] host_rd_word_next;
    assign host_rd_word_next = n2l_pkg::plic_read_word(host_req.word_idx, priority_q, pending, enable_q, threshold_q, claim_id);
    logic host_rd_word_update_enable;
    assign host_rd_word_update_enable = host_req.rd_en;
    `N2A_DFF_RST_EN(host_rd_word, host_rd_word_next, clk, host_rd_word_update_enable, rst, '0)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(plic_req_known, clk, rst, req_Q103H)
    `N2A_ASSERT_ERROR_KNOWN(plic_sources_known, clk, rst, irq_sources)
    `N2A_ASSERT_ERROR_KNOWN(plic_eip_known, clk, rst, ctx_eip)

    `N2A_ASSERT_ERROR_NEVER(plic_write_without_lanes, clk, rst,
                       req_Q103H.wr_en && (req_Q103H.lane_wr_en == n2l_pkg::MEM_BYTE_EN_NONE))
    `N2A_ASSERT_ERROR_NEVER(plic_host_write_without_lanes, clk, rst,
                       host_req.wr_en && (host_req.lane_wr_en == n2l_pkg::MEM_BYTE_EN_NONE))

    // The selected source of a context is a real candidate: pending, enabled,
    // and of non-zero priority
    generate
        // Quartus rejects an inline genvar declaration (#52 synthesis finding)
        genvar gc;
        for (gc = 0; gc < N_CTX; gc++) begin : gen_ctx_assert
            `N2A_ASSERT_ERROR(plic_claim_selects_candidate, clk, rst,
                         (claim_id[gc] != '0) |->
                             ((claim_id[gc] <= ID_W'(N_SRC)) && pending[claim_id[gc]] &&
                              enable_q[gc][claim_id[gc]] && (priority_q[claim_id[gc]] != '0)))
            // The write-through line publishes exactly the state that lands at
            // the next edge: last cycle's line is last cycle's sources against
            // the registers that have now landed
            `N2A_ASSERT_ERROR(plic_eip_lands_in_state, clk, rst,
                         $past(!rst) |->
                             ($past(ctx_eip[gc]) ==
                              n2l_pkg::plic_context_eip($past(irq_sources[N_SRC:1]) & ~claimed_q,
                                          enable_q[gc], priority_q, threshold_q[gc])))
        end
    endgenerate

    generate
        // Quartus rejects an inline genvar declaration (#52 synthesis finding)
        genvar gs;
        for (gs = 1; gs <= N_SRC; gs++) begin : gen_src_assert
            // A source enters service only through a claim that selected it
            // (and was pending, so not already in service), and a claim of it
            // puts it in service at the next edge
            `N2A_ASSERT_ERROR(plic_service_only_by_claim, clk, rst,
                         (claimed_q[gs] && !$past(claimed_q[gs])) |-> $past(claim_set[gs]))
            `N2A_ASSERT_ERROR(plic_claim_enters_service, clk, rst,
                         $past(!rst && claim_set[gs]) |-> claimed_q[gs])
            `N2A_ASSERT_ERROR_NEVER(plic_claim_of_source_in_service, clk, rst,
                               claim_set[gs] && claimed_q[gs])
        end
    endgenerate

endmodule
