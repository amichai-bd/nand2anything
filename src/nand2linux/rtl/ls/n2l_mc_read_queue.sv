// MC pending reads: FIFO within a class, bounded demand bypass, stable owner IDs.
// The controller snapshots a selected request before presenting it to SDRAM
// and later removes that exact ID; new demand promotion cannot replace it.
`include "src/common/rtl/macros.vh"

module n2l_mc_read_queue #(
    parameter bit REGISTERED_CANDIDATE = 1'b0,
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
    logic [INDEX_W-1:0] take_index, append_index;
    logic take_found, duplicate_owner;
    logic [1:0] demand_run, next_demand_run;
    logic push, change;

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
    // Fast MC timing: selection is computed from the queue's next state,
    // so registration adds no enqueue-to-candidate cycle. The legacy neutral
    // composition retains its original selection and take semantics.
    generate
        if (REGISTERED_CANDIDATE) begin : g_registered_candidate
            logic next_candidate_valid, next_candidate_demand;
            logic [LINE_ADDR_W-1:0] next_candidate_line;
            logic [OWNER_W-1:0] next_candidate_owner;
            logic found_demand, found_store;
            logic [INDEX_W-1:0] next_demand_index, next_store_index, next_selected;
            always_comb begin
                found_demand = 1'b0;
                found_store = 1'b0;
                next_demand_index = '0;
                next_store_index = '0;
                for (int i = 0; i < DEPTH; i++) begin
                    if (i < int'(next_count)) begin
                        if (next_entries[i].demand && !found_demand) begin
                            found_demand = 1'b1;
                            next_demand_index = INDEX_W'(i);
                        end
                        if (!next_entries[i].demand && !found_store) begin
                            found_store = 1'b1;
                            next_store_index = INDEX_W'(i);
                        end
                    end
                end
                next_selected = (found_demand && ((next_demand_run < 2) || !found_store)) ?
                    next_demand_index : next_store_index;
                next_candidate_valid = next_count != '0;
                next_candidate_line = next_entries[next_selected].line;
                next_candidate_owner = next_entries[next_selected].owner;
                next_candidate_demand = next_entries[next_selected].demand;
            end
            `N2A_DFF_RST(candidate_valid, next_candidate_valid, clk, rst)
            `N2A_DFF_RST(candidate_line, next_candidate_line, clk, rst)
            `N2A_DFF_RST(candidate_owner, next_candidate_owner, clk, rst)
            `N2A_DFF_RST(candidate_demand, next_candidate_demand, clk, rst)
        end else begin : g_legacy_candidate
            logic [INDEX_W-1:0] selected_index, demand_index, store_index;
            logic demand_found, store_found;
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
    assign selected_index = (demand_found && ((demand_run < 2) || !store_found)) ?
        demand_index : store_index;

            assign candidate_valid = count != '0;
            assign candidate_line = entries[selected_index].line;
            assign candidate_owner = entries[selected_index].owner;
            assign candidate_demand = entries[selected_index].demand;
        end
    endgenerate
    assign enqueue_ready = (count < ($bits(count))'(DEPTH)) || take_valid;
    assign push = enqueue_valid && enqueue_ready;
    assign append_index = INDEX_W'(count - ($bits(count))'(take_valid));
    assign next_count = count + ($bits(count))'(push) - ($bits(count))'(take_valid);
    assign next_demand_run = !take_valid ? demand_run :
        (!entries[take_index].demand ? 2'd0 : ((demand_run < 2) ? demand_run + 1'b1 : demand_run));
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
    `N2A_ASSERT_PARAM(mc_read_queue_depth, DEPTH >= 2, "MC read queue requires at least two slots")
    `N2A_ASSERT_ERROR(mc_read_queue_count, clk, rst, count <= ($bits(count))'(DEPTH))
    `N2A_ASSERT_ERROR(mc_read_queue_take_owned, clk, rst, take_valid |-> take_found)
    `N2A_ASSERT_ERROR_NEVER(mc_read_queue_duplicate_owner, clk, rst, push && duplicate_owner)
endmodule
