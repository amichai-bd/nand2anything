// #312 Quartus feasibility copy: the take (removal, compaction) is registered.
// MC pending reads: FIFO within a class, bounded demand bypass, stable owner IDs.
// The controller snapshots a selected request before presenting it to SDRAM
// and later removes that exact ID; new demand promotion cannot replace it.
`include "src/common/rtl/macros.vh"

module n2l_mc_read_queue #(
    parameter int DEPTH = 5,
    parameter int OWNER_W = 3,
    parameter int LINE_ADDR_W = 28
) (
    input logic clk, rst,
    input logic enqueue_valid,
    output logic enqueue_ready,
    input logic [LINE_ADDR_W-1:0] enqueue_line,
    input logic [OWNER_W-1:0] enqueue_owner,
    input logic enqueue_demand,
    input logic promote_valid,
    input logic [LINE_ADDR_W-1:0] promote_line,
    output logic candidate_valid,
    output logic [LINE_ADDR_W-1:0] candidate_line,
    output logic [OWNER_W-1:0] candidate_owner,
    output logic candidate_demand,
    input logic take_valid,
    input logic [OWNER_W-1:0] take_owner,
    output logic [$clog2(DEPTH+1)-1:0] count
);
    localparam int INDEX_W = (DEPTH > 1) ? $clog2(DEPTH) : 1;
    typedef struct packed {
        logic [LINE_ADDR_W-1:0] line;
        logic [OWNER_W-1:0] owner;
        logic demand;
    } t_entry;
    t_entry entries [0:DEPTH-1];
    t_entry next_entries [0:DEPTH-1];
    logic [$clog2(DEPTH+1)-1:0] next_count;
    logic [INDEX_W-1:0] selected_index, take_index, append_index;
    logic demand_found, store_found, take_found, duplicate_owner;
    logic [INDEX_W-1:0] demand_index, store_index;
    logic [1:0] demand_run, next_demand_run;
    logic push, change;
    // The removal is applied one cycle after the take (registered); the
    // candidate is hidden for that cycle (the MC is busy with it anyway)
    logic take_q, next_take_q;
    logic [OWNER_W-1:0] take_owner_q;
    assign next_take_q = take_valid;
    `N2A_DFF_RST(take_q, next_take_q, clk, rst)
    `N2A_DFF(take_owner_q, take_owner, clk)

    always_comb begin
        demand_found = 1'b0;
        store_found = 1'b0;
        demand_index = '0;
        store_index = '0;
        for (int i = 0; i < DEPTH; i++) begin
            if (i < int'(count)) begin
                if (entries[i].demand && !demand_found) begin
                    demand_found = 1'b1;
                    demand_index = INDEX_W'(i);
                end
                if (!entries[i].demand && !store_found) begin
                    store_found = 1'b1;
                    store_index = INDEX_W'(i);
                end
            end
        end
    end
    // Removal/duplicate checks may depend on a selected candidate. Keep
    // them outside the selection cone, which uses registered state only.
    always_comb begin
        take_found = 1'b0;
        duplicate_owner = 1'b0;
        take_index = '0;
        for (int i = 0; i < DEPTH; i++) begin
            if (i < int'(count)) begin
                if (entries[i].owner == take_owner_q) begin
                    take_found = 1'b1;
                    take_index = INDEX_W'(i);
                end
                if ((entries[i].owner == enqueue_owner) &&
                    !(take_q && (entries[i].owner == take_owner_q)))
                    duplicate_owner = 1'b1;
            end
        end
    end
    // The candidate is selected from the next state and registered (the
    // same choice the current-state selection makes one cycle later)
    logic n_demand_found, n_store_found;
    logic [INDEX_W-1:0] n_demand_index, n_store_index, n_selected_index;
    t_entry cand_q, next_cand;
    logic cand_valid_q, next_cand_valid;
    always_comb begin
        n_demand_found = 1'b0;
        n_store_found = 1'b0;
        n_demand_index = '0;
        n_store_index = '0;
        for (int i = 0; i < DEPTH; i++) begin
            if (i < int'(next_count)) begin
                if (next_entries[i].demand && !n_demand_found) begin
                    n_demand_found = 1'b1;
                    n_demand_index = INDEX_W'(i);
                end
                if (!next_entries[i].demand && !n_store_found) begin
                    n_store_found = 1'b1;
                    n_store_index = INDEX_W'(i);
                end
            end
        end
        n_selected_index = (n_demand_found && ((next_demand_run < 2) || !n_store_found)) ?
            n_demand_index : n_store_index;
        next_cand = next_entries[n_selected_index];
        // A take this cycle hides the candidate next cycle (removal pending)
        next_cand_valid = (next_count != '0) && !take_valid;
    end
    `N2A_DFF(cand_q, next_cand, clk)
    `N2A_DFF_RST(cand_valid_q, next_cand_valid, clk, rst)
    assign selected_index = (demand_found && ((demand_run < 2) || !store_found)) ?
        demand_index : store_index;
    assign candidate_valid = cand_valid_q;
    assign candidate_line = cand_q.line;
    assign candidate_owner = cand_q.owner;
    assign candidate_demand = cand_q.demand;
    assign enqueue_ready = (count < ($bits(count))'(DEPTH)) || take_q;
    assign push = enqueue_valid && enqueue_ready;
    assign append_index = INDEX_W'(count - ($bits(count))'(take_q));
    assign next_count = count + ($bits(count))'(push) - ($bits(count))'(take_q);
    assign next_demand_run = !take_q ? demand_run :
        (!entries[take_index].demand ? 2'd0 : ((demand_run < 2) ? demand_run + 1'b1 : demand_run));
    assign change = push || take_q || promote_valid;
    always_comb begin
        for (int i = 0; i < DEPTH; i++) begin
            next_entries[i] = entries[i];
            if (promote_valid && (i < int'(count)) && (entries[i].line == promote_line))
                next_entries[i].demand = 1'b1;
        end
        // Compact a removed owner without changing the relative order of
        // remaining requests. A held controller choice is removed by ID.
        for (int i = 0; i < DEPTH-1; i++) begin
            if (take_q && (i >= int'(take_index)))
                next_entries[i] = next_entries[i+1];
        end
        if (push) begin
            next_entries[append_index].line = enqueue_line;
            next_entries[append_index].owner = enqueue_owner;
            next_entries[append_index].demand = enqueue_demand ||
                (promote_valid && (promote_line == enqueue_line));
        end
    end
    `N2A_DFF_ARRAY_RST_EN(entries, next_entries, clk, change, rst)
    `N2A_DFF_RST(count, next_count, clk, rst)
    `N2A_DFF_RST(demand_run, next_demand_run, clk, rst)
    `N2A_ASSERT_PARAM(mc_read_queue_depth, DEPTH >= 2, "MC read queue requires at least two slots")
    `N2A_ASSERT_ERROR(mc_read_queue_count, clk, rst, count <= ($bits(count))'(DEPTH))
    `N2A_ASSERT_ERROR(mc_read_queue_take_owned, clk, rst, take_q |-> take_found)
    `N2A_ASSERT_ERROR_NEVER(mc_read_queue_duplicate_owner, clk, rst, push && duplicate_owner)
endmodule
