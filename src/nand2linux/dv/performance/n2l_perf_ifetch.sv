// Simulation-only front-end telemetry: retained fetch buffer, I-cache and
// instruction prefetch lifecycle (wiki/src/nand2linux/perf/HAS.md groups 2-4).
// Every input is a read-only observation of n2l_icache; the monitor keeps its
// own per-slot bookkeeping (use, words used, prefetch origin) and never feeds
// anything back.

module n2l_perf_ifetch #(
    parameter int SET_W = 8
) (
    input  logic clk,
    input  logic rst,
    input  logic en,
    input  logic [n2l_perf_pkg::PHASE_W-1:0] phase,
    input  logic dump,
    input  int   fd,
    // fetch side
    input  logic fetch_rd_en,
    input  logic ready,
    input  logic bypass,
    input  logic invalidate,
    input  logic inv_busy,
    input  logic fetch_redirect,
    input  logic [27:0] fetch_line,
    input  logic [1:0] fetch_word,
    // retained buffer
    input  logic [n2l_cache_pkg::FETCH_RETAINED_LINES-1:0] buf_valid,
    input  logic [n2l_cache_pkg::FETCH_RETAINED_LINES-1:0] buf_prefetched,
    input  logic buf_hit_any,
    input  logic [n2l_cache_pkg::FETCH_SLOT_W-1:0] buf_hit_slot,
    input  logic buf_write,
    input  logic [n2l_cache_pkg::FETCH_SLOT_W-1:0] buf_write_slot,
    input  logic buf_write_match,
    input  logic buf_write_prefetched,
    input  logic [27:0] buf_write_line,
    input  logic last_consumed,
    input  logic [n2l_cache_pkg::FETCH_RETAINED_LINES-1:0] last_hit,
    // owners and cache service
    input  logic [2:0] owner_state [2],
    input  logic [1:0] owner_speculative,
    input  logic [1:0] owner_demand,
    input  logic free_owner_valid,
    input  logic speculative_pending,
    input  logic cache_ready,
    input  logic [2:0] tq_free_count,
    input  logic demand_need,
    input  logic demand_issue,
    input  logic prefetch_issue,
    input  logic ahead_issue, ahead_hit, ahead_cancel, ahead_consumed, ahead_transfer,
    input  logic [1:0] ahead_valid,
    input  logic demand_hit_now,
    input  logic prefetch_hit_now,
    input  logic demand_miss,
    input  logic prefetch_miss,
    input  logic [27:0] miss_line,
    input  logic fill_lands,
    input  logic fill_is_prefetch,
    input  logic ram_accept,
    input  logic [27:0] ram_line
);
    localparam logic [2:0] OWN_FREE = 3'd0, OWN_LOOKUP = 3'd1, OWN_WAIT_RAM = 3'd4;
    logic consumed, insert, evict, prefetch_consumed, redirect_pending, redirect_first;
    logic [n2l_cache_pkg::FETCH_RETAINED_LINES-1:0] used;
    logic [3:0] words [n2l_cache_pkg::FETCH_RETAINED_LINES];
    logic [3:0] alloc_spec;   // monitor copy: owner allocated as a prefetch
    logic [2:0] prev_state [2];
    logic [1:0] prev_demand;
    logic [31:0] life [2];
    logic recent_hit, recent_seq;
    logic unused_miss_line_tag;
    assign unused_miss_line_tag = ^miss_line[27:SET_W];
    logic [31:0] unused_wait_run;

    assign consumed = !bypass && fetch_rd_en && ready;
    assign insert = buf_write && !buf_write_match;
    assign evict = insert && buf_valid[buf_write_slot];
    // n2l_icache count_prefetch_hit: a slot consumed last edge clears its marker now
    assign prefetch_consumed = consumed && buf_hit_any && buf_prefetched[buf_hit_slot] &&
                               !(last_consumed && last_hit[buf_hit_slot]);
    assign redirect_first = redirect_pending && fetch_rd_en;

    localparam int NB = 34;
    localparam string NAMES [NB] = '{
        "ifetch.qualified", "ifetch.buf_hit", "ifetch.buf_miss_delivery", "ifetch.wait",
        "ifetch.buf_insert", "ifetch.buf_evict", "ifetch.buf_evict_unused", "pf.invalidated_unused",
        "ifetch.redirect_target_hit", "ifetch.redirect_target_miss",
        "ic.demand_lookup", "ic.demand_hit", "ic.demand_miss", "ic.refill", "ic.refill_prefetch",
        "ic.probe_issue", "ic.probe_hit", "ic.far_read", "ic.far_read_seq", "ic.far_read_recent",
        "ic.invalidate", "ic.demand_block_owner", "ic.demand_block_cache", "ic.demand_behind_speculation",
        "pf.issue", "pf.cache_hit", "pf.refill_required", "pf.complete", "pf.buffer_insert",
        "pf.consumed", "pf.promoted", "pf.evicted_unused", "pf.prefetch_miss", "ifetch.wait_after_miss"
    };
    logic [NB-1:0] inc;
    always_comb begin
        logic refill_spec, complete_spec, promoted;
        refill_spec = 1'b0; complete_spec = 1'b0; promoted = 1'b0;
        for (int i = 0; i < 2; i++) begin
            if (prev_state[i] == OWN_LOOKUP && owner_state[i] == OWN_WAIT_RAM && alloc_spec[i]) refill_spec = 1'b1;
            if (prev_state[i] != OWN_FREE && owner_state[i] == OWN_FREE && alloc_spec[i]) complete_spec = 1'b1;
            if (owner_state[i] != OWN_FREE && prev_state[i] != OWN_FREE && alloc_spec[i] &&
                owner_demand[i] && !prev_demand[i]) promoted = 1'b1;
        end
        inc = '0;
        inc[0] = consumed;
        inc[1] = consumed && buf_hit_any;
        inc[2] = consumed && !buf_hit_any;
        inc[3] = fetch_rd_en && !ready;
        inc[4] = insert;
        inc[5] = evict;
        inc[6] = evict && !used[buf_write_slot];
        inc[7] = invalidate && |(buf_prefetched & buf_valid);
        inc[8] = redirect_first && buf_hit_any;
        inc[9] = redirect_first && !buf_hit_any;
        inc[10] = demand_issue;
        inc[11] = demand_hit_now;
        inc[12] = demand_miss;
        inc[13] = fill_lands;
        inc[14] = fill_lands && fill_is_prefetch;
        inc[15] = 1'b0;  // ic.probe_issue: the D-cache probe was retired by #242
        inc[16] = 1'b0;  // ic.probe_hit: retired by #242
        inc[17] = ram_accept;
        inc[18] = ram_accept && recent_seq;
        inc[19] = ram_accept && recent_hit;
        inc[20] = invalidate;
        inc[21] = !bypass && !inv_busy && demand_need && !free_owner_valid;
        inc[22] = !bypass && !inv_busy && demand_need && free_owner_valid && (!cache_ready || tq_free_count < 3'd2);
        inc[23] = !bypass && !inv_busy && demand_need && !demand_issue && speculative_pending;
        inc[24] = prefetch_issue;
        inc[25] = prefetch_hit_now;
        inc[26] = refill_spec;
        inc[27] = complete_spec;
        inc[28] = insert && buf_write_prefetched;
        inc[29] = prefetch_consumed;
        inc[30] = promoted;
        inc[31] = evict && buf_prefetched[buf_write_slot];
        inc[32] = prefetch_miss;
        inc[33] = fetch_rd_en && !ready && !buf_hit_any;
    end
    localparam int NA = 5;
    localparam string AHEAD_NAMES [NA] = '{
        "ahead.lookup", "ahead.hit", "ahead.drop_miss", "ahead.consumed", "ahead.to_retained"
    };
    logic [NA-1:0] ahead_inc;
    assign ahead_inc = {ahead_transfer, ahead_consumed, ahead_cancel, ahead_hit, ahead_issue};
    n2l_perf_bank #(.N(NA), .NAMES(AHEAD_NAMES)) u_ahead (
        .clk, .en, .phase, .inc(ahead_inc), .dump, .fd);
    n2l_perf_occupancy #(.NAME("ahead.lines"), .CAPACITY(2)) u_ahead_lines (
        .clk, .en, .phase, .occupancy(32'($countones(ahead_valid))), .dump, .fd);
    n2l_perf_bank #(.N(NB), .NAMES(NAMES)) u_bank (.clk, .en, .phase, .inc, .dump, .fd);

    // Per-slot use and word coverage; the inserting delivery counts as a use.
    always @(posedge clk) begin
        if (rst) begin
            used <= '0;
            foreach (words[i]) words[i] <= '0;
            redirect_pending <= 1'b0;
            alloc_spec <= '0;
            prev_demand <= '0;
            foreach (prev_state[i]) prev_state[i] <= OWN_FREE;
            foreach (life[i]) life[i] <= 0;
        end else begin
            if (consumed && buf_hit_any) begin
                used[buf_hit_slot] <= 1'b1;
                words[buf_hit_slot][fetch_word] <= 1'b1;
            end
            if (insert) begin
                used[buf_write_slot] <= consumed && !buf_hit_any && buf_write_line == fetch_line;
                words[buf_write_slot] <= (consumed && !buf_hit_any && buf_write_line == fetch_line) ?
                                         4'(1) << fetch_word : 4'b0;
            end
            if (invalidate) used <= '0;
            redirect_pending <= fetch_redirect ? 1'b1 : (fetch_rd_en ? 1'b0 : redirect_pending);
            for (int i = 0; i < 2; i++) begin
                prev_state[i] <= owner_state[i];
                if (owner_state[i] != OWN_FREE && prev_state[i] == OWN_FREE)
                    alloc_spec[i] <= owner_speculative[i];
                life[i] <= (owner_state[i] == OWN_FREE) ? 0 : life[i] + 1;
            end
            prev_demand <= owner_demand;
        end
    end

    n2l_perf_recent #(.DEPTH(32)) u_recent (.clk, .rst, .push(ram_accept), .line(ram_line),
        .hit(recent_hit), .seq(recent_seq));

    // Words of a line consumed before eviction; buffer valid-line occupancy.
    n2l_perf_hist #(.NAME("ifetch.evict_words_used"), .BINS(5), .LOG2(1'b0)) u_words (
        .clk, .en, .phase, .valid(evict),
        .value(32'($countones(words[buf_write_slot]))), .dump, .fd);
    n2l_perf_hist #(.NAME("ifetch.hit_slot"), .BINS(n2l_cache_pkg::FETCH_RETAINED_LINES), .LOG2(1'b0)) u_slot (
        .clk, .en, .phase, .valid(consumed && buf_hit_any), .value(32'(buf_hit_slot)), .dump, .fd);
    n2l_perf_occupancy #(.NAME("ifetch.buf_lines"), .CAPACITY(n2l_cache_pkg::FETCH_RETAINED_LINES)) u_lines (
        .clk, .en, .phase, .occupancy(32'($countones(buf_valid))), .dump, .fd);
    n2l_perf_occupancy #(.NAME("ic.owners"), .CAPACITY(2)) u_owners (
        .clk, .en, .phase,
        .occupancy(32'(owner_state[0] != OWN_FREE) + 32'(owner_state[1] != OWN_FREE)), .dump, .fd);
    n2l_perf_occupancy #(.NAME("ic.tq"), .CAPACITY(4)) u_tq (
        .clk, .en, .phase, .occupancy(32'd4 - 32'(tq_free_count)), .dump, .fd);
    n2l_perf_burst #(.NAME("ifetch.wait")) u_wait (
        .clk, .en, .phase, .cond(fetch_rd_en && !ready), .dump, .fd, .run_length(unused_wait_run));
    n2l_perf_hist #(.NAME("ic.miss_set"), .BINS(1 << SET_W), .LOG2(1'b0)) u_set (
        .clk, .en, .phase, .valid(demand_miss || prefetch_miss),
        .value(32'(miss_line[SET_W-1:0])), .dump, .fd);
    // Owner lifetime from allocation to release, split by original identity
    // (per-owner instances share a name; the parser adds them).
    for (genvar i = 0; i < 2; i++) begin : g_life
        logic release_now;
        assign release_now = prev_state[i] != OWN_FREE && owner_state[i] == OWN_FREE;
        n2l_perf_hist #(.NAME("ic.demand_owner_life"), .BINS(130), .LOG2(1'b0)) u_demand (
            .clk, .en, .phase, .valid(release_now && !alloc_spec[i]), .value(life[i]), .dump, .fd);
        n2l_perf_hist #(.NAME("ic.prefetch_owner_life"), .BINS(130), .LOG2(1'b0)) u_prefetch (
            .clk, .en, .phase, .valid(release_now && alloc_spec[i]), .value(life[i]), .dump, .fd);
    end
    // Prefetched lines still unconsumed in the buffer when the counters are dumped.
    always @(posedge clk)
        if (dump) $fwrite(fd, "C pf.unused_at_cutoff %0d %0d\n", phase,
                          $countones(buf_prefetched & buf_valid));
endmodule
