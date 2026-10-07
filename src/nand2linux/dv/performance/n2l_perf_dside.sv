// Simulation-only data-side telemetry: D-cache accesses, the transaction
// queue, fill owners and admission (wiki/src/nand2linux/perf/HAS.md groups 5-6).
// Read-only observation of n2l_dcache and n2l_dcache_tq.

module n2l_perf_dside #(
    parameter int SET_W = 8,
    parameter int TQ = 8
) (
    input  logic clk,
    input  logic rst,
    input  logic en,
    input  logic [n2l_perf_pkg::PHASE_W-1:0] phase,
    input  logic dump,
    input  int   fd,
    input  logic bypass,
    // accesses and pipe answers
    input  logic read_access,          // PMON DCACHE_READ_ACCESS
    input  logic read_miss,            // PMON DCACHE_READ_MISS (core + PTE)
    input  logic pte_read_miss,
    input  logic answered,             // answered_Q3H
    input  logic [2:0] iss_tag,
    input  logic iss_read,
    input  logic iss_write,
    input  logic iss_merged,
    input  logic pipe_hit,
    input  logic pipe_miss,
    input  logic [27:0] iss_line,
    input  logic refill,               // fm2cache_rd_rsp.valid
    input  logic writeback,            // evict_request
    // fence.i clean: started, busy cycles, a clean's write-back
    input  logic clean_start,
    input  logic clean_busy,
    input  logic clean_writeback,
    input  logic req_merged,
    input  logic [TQ-1:0] rd_forward,
    input  logic mem_hold,
    input  logic store_quota_hold,
    // admission (Q102 lookup)
    input  logic lookup_valid,
    input  logic lookup_is_ram,
    input  logic lookup_pte,
    input  logic lookup_atomic,
    input  logic ready_q102,
    input  logic credit_blocked,       // ordinary_ram_admission_blocked
    input  logic cache_ready,
    input  logic [3:0] tq_free_count,
    input  logic miss_now,
    input  logic hold_wait,
    input  logic store_hold,
    input  logic fill_busy,            // fill_outstanding || fm_buf_valid || fill_request || pending count
    input  logic warm_match,
    // transaction queue and fill owners
    input  logic [TQ-1:0] tq_free,
    input  logic [2:0] tq_state [TQ],
    input  logic [TQ-1:0] tq_rd,       // entry rd_indication
    input  logic [TQ-1:0] tq_wr,       // entry wr_indication
    input  logic [3:0] pending_store_lines,
    input  logic [TQ-1:0] fill_owned,
    input  logic [2:0] fill_q_count,
    input  logic fill_offer,           // fill_req.valid
    input  logic fill_ready,
    input  logic [2:0] fill_id,
    input  logic [27:0] fill_line,
    input  logic fill_late,
    input  logic [2:0] fill_late_id,
    output logic [3:0] admit_reason
);
    localparam logic [2:0] S_IDLE = 3'd0, S_WAIT_FILL = 3'd2;
    localparam logic [2:0] TAG_CORE = 3'd0, TAG_PTE = 3'd1, TAG_WARM = 3'd2;  // (3: the I-cache probe, retired by #242)
    logic fill_accept, recent_hit, recent_seq, blocked;
    logic unused_iss_line_tag;
    assign unused_iss_line_tag = ^iss_line[27:SET_W];
    logic [31:0] unused_hold_run, unused_quota_run;
    logic [31:0] fill_start [8];
    logic [31:0] now;
    logic [TQ-1:0] went_fill, rd_seen, wr_seen;
    logic [31:0] life [TQ];

    assign fill_accept = fill_offer && fill_ready;
    assign blocked = !bypass && lookup_valid && lookup_is_ram && !ready_q102;

    localparam int NB = 35;
    localparam string NAMES [NB] = '{
        "dc.read_access", "dc.read_miss", "dc.pte_read", "dc.pte_read_miss",
        "dc.core_read_lookup", "dc.core_read_hit", "dc.core_read_miss",
        "dc.write_lookup", "dc.write_hit", "dc.write_miss", "dc.write_miss_merged",
        "dc.refill", "dc.writeback", "dc.same_line_merge", "dc.store_load_forward",
        "dc.warm_lookup", "dc.iprobe_lookup", "dc.iprobe_hit",
        "dc.fill_accept", "dc.fill_accept_seq", "dc.fill_accept_recent",
        "dc.admit_blocked", "dc.admit_blocked.pipeline_credit", "dc.admit_blocked.tq_not_ready",
        "dc.admit_blocked.tq_free", "dc.admit_blocked.miss_hold", "dc.admit_blocked.store_hold",
        "dc.admit_blocked.fill_drain", "dc.admit_blocked.atomic_warm", "dc.admit_blocked.other",
        "dc.warm_miss", "dc.clean", "dc.clean_busy", "dc.clean_writeback",
        "dc.read_miss_merged"
    };
    logic [NB-1:0] inc;
    always_comb begin
        logic pte_or_atomic;
        logic [3:0] reason;
        pte_or_atomic = lookup_pte || lookup_atomic;
        // First matching n2l_dcache ready_Q102H term (cache mode).
        if (credit_blocked && !pte_or_atomic) reason = 4'd0;
        else if (!cache_ready) reason = 4'd1;
        else if (tq_free_count < 4'd2) reason = 4'd2;
        else if (miss_now || hold_wait) reason = 4'd3;
        else if (store_hold) reason = 4'd4;
        else if (pte_or_atomic && fill_busy) reason = 4'd5;
        else if (lookup_atomic && !warm_match) reason = 4'd6;
        else reason = 4'd7;
        admit_reason = reason;
        inc = '0;
        inc[0] = read_access;
        inc[1] = read_miss;
        inc[2] = answered && iss_read && iss_tag == TAG_PTE;
        inc[3] = pte_read_miss;
        inc[4] = answered && iss_read && iss_tag == TAG_CORE;
        inc[5] = answered && iss_read && iss_tag == TAG_CORE && pipe_hit;
        inc[6] = answered && iss_read && iss_tag == TAG_CORE && pipe_miss;
        inc[7] = answered && iss_write && iss_tag == TAG_CORE;
        inc[8] = answered && iss_write && iss_tag == TAG_CORE && pipe_hit;
        inc[9] = answered && iss_write && iss_tag == TAG_CORE && pipe_miss;
        inc[10] = answered && iss_write && iss_tag == TAG_CORE && pipe_miss && iss_merged;
        inc[11] = refill;
        inc[12] = writeback;
        inc[13] = req_merged;
        inc[14] = |rd_forward;
        inc[15] = answered && iss_tag == TAG_WARM;
        inc[16] = 1'b0;  // dc.iprobe_lookup: retired by #242, kept at 0 for comparable summaries
        inc[17] = 1'b0;  // dc.iprobe_hit: retired by #242
        inc[18] = fill_accept;
        inc[19] = fill_accept && recent_seq;
        inc[20] = fill_accept && recent_hit;
        inc[21] = blocked;
        for (int r = 0; r < 8; r++) inc[22 + r] = blocked && reason == 4'(r);
        inc[30] = answered && iss_tag == TAG_WARM && pipe_miss;
        inc[31] = clean_start;
        inc[32] = clean_busy;
        inc[33] = clean_writeback;
        // A read miss that joins a fill already in flight requests no new fill
        inc[34] = read_miss && iss_merged;
    end
    n2l_perf_bank #(.N(NB), .NAMES(NAMES)) u_bank (.clk, .en, .phase, .inc, .dump, .fd);

    n2l_perf_recent #(.DEPTH(32)) u_recent (.clk, .rst, .push(fill_accept), .line(fill_line),
        .hit(recent_hit), .seq(recent_seq));

    // Blocking read-miss and store-quota holds: their run lengths are the
    // CPU-visible miss latency distributions.
    n2l_perf_burst #(.NAME("dc.read_hold")) u_hold (
        .clk, .en, .phase, .cond(mem_hold && !store_quota_hold), .dump, .fd, .run_length(unused_hold_run));
    n2l_perf_burst #(.NAME("dc.store_quota_hold")) u_quota (
        .clk, .en, .phase, .cond(mem_hold && store_quota_hold), .dump, .fd, .run_length(unused_quota_run));

    n2l_perf_occupancy #(.NAME("dtq.entries"), .CAPACITY(TQ)) u_tq (
        .clk, .en, .phase, .occupancy(32'(TQ - $countones(tq_free))), .dump, .fd);
    n2l_perf_occupancy #(.NAME("dtq.free_after_lookup"), .CAPACITY(TQ)) u_tq_free (
        .clk, .en, .phase, .occupancy(32'(tq_free_count)), .dump, .fd);
    n2l_perf_occupancy #(.NAME("dtq.pending_store_lines"), .CAPACITY(TQ)) u_stores (
        .clk, .en, .phase, .occupancy(32'(pending_store_lines)), .dump, .fd);
    n2l_perf_occupancy #(.NAME("dc.fill_owners"), .CAPACITY(TQ)) u_owners (
        .clk, .en, .phase, .occupancy(32'($countones(fill_owned))), .dump, .fd);
    n2l_perf_occupancy #(.NAME("dc.fill_offer_queue"), .CAPACITY(5)) u_offers (
        .clk, .en, .phase, .occupancy(32'(fill_q_count)), .dump, .fd);
    logic [31:0] wait_fill_n;
    always_comb begin : wait_fill_count
        int waiting;
        waiting = 0;
        for (int i = 0; i < TQ; i++) if (tq_state[i] == S_WAIT_FILL) waiting++;
        wait_fill_n = 32'(waiting);
    end
    n2l_perf_occupancy #(.NAME("dtq.wait_fill"), .CAPACITY(TQ)) u_waitfill (
        .clk, .en, .phase, .occupancy(wait_fill_n), .dump, .fd);
    n2l_perf_hist #(.NAME("dc.miss_set"), .BINS(1 << SET_W), .LOG2(1'b0)) u_set (
        .clk, .en, .phase, .valid(answered && pipe_miss && (iss_tag == TAG_CORE || iss_tag == TAG_PTE)),
        .value(32'(iss_line[SET_W-1:0])), .dump, .fd);

    // Fill service latency: MC acceptance of a fill offer to its late response,
    // keyed by the producer identity the MC returns.
    always @(posedge clk) begin
        if (rst) now <= 0; else now <= now + 1;
        if (fill_accept) fill_start[fill_id] <= now;
    end
    n2l_perf_hist #(.NAME("dc.fill_latency"), .BINS(130), .LOG2(1'b0)) u_fill_lat (
        .clk, .en, .phase, .valid(fill_late), .value(now - fill_start[fill_late_id]), .dump, .fd);

    // Entry lifetimes (allocation to release); store-miss lifetime is the
    // lifetime of a write-only entry that waited for a fill.
    for (genvar i = 0; i < TQ; i++) begin : g_entry
        logic release_now;
        assign release_now = (life[i] != 0) && tq_state[i] == S_IDLE;
        always @(posedge clk) begin
            if (rst) begin
                life[i] <= 0;
                went_fill[i] <= 1'b0;
                rd_seen[i] <= 1'b0;
                wr_seen[i] <= 1'b0;
            end else begin
                life[i] <= (tq_state[i] == S_IDLE) ? 0 : life[i] + 1;
                went_fill[i] <= (tq_state[i] == S_IDLE) ? 1'b0 : (went_fill[i] || tq_state[i] == S_WAIT_FILL);
                rd_seen[i] <= (tq_state[i] == S_IDLE) ? 1'b0 : (rd_seen[i] || tq_rd[i]);
                wr_seen[i] <= (tq_state[i] == S_IDLE) ? 1'b0 : (wr_seen[i] || tq_wr[i]);
            end
        end
        n2l_perf_hist #(.NAME("dtq.entry_life"), .BINS(130), .LOG2(1'b0)) u_life (
            .clk, .en, .phase, .valid(release_now), .value(life[i]), .dump, .fd);
        n2l_perf_hist #(.NAME("dtq.store_miss_life"), .BINS(130), .LOG2(1'b0)) u_store (
            .clk, .en, .phase, .valid(release_now && went_fill[i] && wr_seen[i] && !rd_seen[i]), .value(life[i]), .dump, .fd);
    end
endmodule
