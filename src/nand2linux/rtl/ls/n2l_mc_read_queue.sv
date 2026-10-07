// MC pending reads: FIFO within a class, demand bypass (bounded by
// DEMAND_RUN_LIMIT consecutive demand grants, or unbounded at 0), stable owner IDs.
// The controller snapshots a selected request before presenting it to SDRAM
// and later removes that exact ID; new demand promotion cannot replace it.
`include "src/common/rtl/macros.vh"

module n2l_mc_read_queue #(
    parameter int DEPTH = 5,
    // After this many consecutive demand grants the oldest non-demand entry
    // is the candidate (D store-fill progress); 0: demand is always first
    // (I prefetches never hide a demand)
    parameter int DEMAND_RUN_LIMIT = 2,
    // The oldest entry (index 0, arrival order) becomes the candidate once it
    // has waited this many cycles, bounding every individual entry; 0: off
    parameter int OLDEST_AGE_LIMIT = 0,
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
    // Some queued entry is demand (the candidate may be a quota-selected
    // non-demand entry ahead of it)
    output logic demand_waiting,
    input logic take_valid,
    input logic [OWNER_W-1:0] take_owner,
    // Demand class of the entry `take_owner` removes (its own bit, which a
    // same-edge promotion of its line also sets)
    output logic take_demand,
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
    // Consecutive demand grants, saturating at DEMAND_RUN_LIMIT
    localparam int RUN_W = (DEMAND_RUN_LIMIT > 1) ? $clog2(DEMAND_RUN_LIMIT + 1) : 1;
    logic [RUN_W-1:0] demand_run, next_demand_run;
    logic push, change;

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
                if (entries[i].owner == take_owner) begin
                    take_found = 1'b1;
                    take_index = INDEX_W'(i);
                end
                if ((entries[i].owner == enqueue_owner) &&
                    !(take_valid && (entries[i].owner == take_owner)))
                    duplicate_owner = 1'b1;
            end
        end
    end
    assign candidate_valid = count != '0;
    // Age of the oldest entry: cycles since it reached index 0 (reset when
    // the queue is empty or index 0 is taken)
    localparam int OLD_W = 8;
    logic [OLD_W-1:0] oldest_age, next_oldest_age;
    logic oldest_aged;
    assign oldest_aged = (OLDEST_AGE_LIMIT != 0) && (count != '0) &&
                         (32'(oldest_age) >= 32'(OLDEST_AGE_LIMIT));
    assign next_oldest_age = ((count == '0) || (take_valid && (take_index == '0))) ? '0 :
                             ((oldest_age != '1) ? oldest_age + 1'b1 : oldest_age);
    assign selected_index = oldest_aged ? '0 :
        (demand_found && ((DEMAND_RUN_LIMIT == 0) ||
                              (32'(demand_run) < 32'(DEMAND_RUN_LIMIT)) || !store_found)) ?
        demand_index : store_index;
    assign take_demand = entries[take_index].demand ||
        (promote_valid && (entries[take_index].line == promote_line));
    assign candidate_line = entries[selected_index].line;
    assign candidate_owner = entries[selected_index].owner;
    assign candidate_demand = entries[selected_index].demand;
    assign demand_waiting = demand_found;
    assign enqueue_ready = (count < ($bits(count))'(DEPTH)) || take_valid;
    assign push = enqueue_valid && enqueue_ready;
    assign append_index = INDEX_W'(count - ($bits(count))'(take_valid));
    assign next_count = count + ($bits(count))'(push) - ($bits(count))'(take_valid);
    assign next_demand_run = !take_valid ? demand_run :
        (!entries[take_index].demand ? '0 :
         ((int'(demand_run) < DEMAND_RUN_LIMIT) ? demand_run + 1'b1 : demand_run));
    assign change = push || take_valid || promote_valid;
    always_comb begin
        for (int i = 0; i < DEPTH; i++) begin
            next_entries[i] = entries[i];
            if (promote_valid && (i < int'(count)) && (entries[i].line == promote_line))
                next_entries[i].demand = 1'b1;
        end
        // Compact a removed owner without changing the relative order of
        // remaining requests. A held controller choice is removed by ID.
        for (int i = 0; i < DEPTH-1; i++) begin
            if (take_valid && (i >= int'(take_index)))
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
    `N2A_DFF_RST(oldest_age, next_oldest_age, clk, rst)
    `N2A_ASSERT_PARAM(mc_read_queue_depth, DEPTH >= 2, "MC read queue requires at least two slots")
    `N2A_ASSERT_PARAM(mc_read_queue_demand_limit, DEMAND_RUN_LIMIT >= 0,
        "MC read queue DEMAND_RUN_LIMIT is a grant count (0: no limit)")
    `N2A_ASSERT_PARAM(mc_read_queue_oldest_limit, (OLDEST_AGE_LIMIT >= 0) && (OLDEST_AGE_LIMIT < 255),
        "MC read queue OLDEST_AGE_LIMIT is a cycle count below the 8-bit age (0: off)")
    `N2A_ASSERT_ERROR(mc_read_queue_count, clk, rst, count <= ($bits(count))'(DEPTH))
    `N2A_ASSERT_ERROR(mc_read_queue_take_owned, clk, rst, take_valid |-> take_found)
    `N2A_ASSERT_ERROR_NEVER(mc_read_queue_duplicate_owner, clk, rst, push && duplicate_owner)
endmodule
