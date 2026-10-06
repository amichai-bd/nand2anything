`include "src/common/rtl/macros.vh"

// Blocking write-back, write-allocate data cache with a one-edge hit: 512
// sets of 16-byte lines and WAYS ways (2 = 16 KiB, 4 = 32 KiB), replaced by
// invalid-first, then tree pseudo-LRU. A board top selects WAYS.
//
// The accept edge reads every way's tag and data RAMs at the set taken
// directly from the request address. The following cycle (LOOKUP) compares
// tags and drives a hit response combinationally; on a hit, ready stays high
// so the next request may be accepted on the edge that samples this response.
// A store hit merges its bytes into the line already read and writes the full
// line on that same edge, so there is no read-modify-write bubble. Because a
// request accepted on that edge reads the old RAM word, a one-entry forward
// record substitutes the written line in the immediately following lookup.
// A miss drops ready, writes back a dirty victim, refills, and completes
// through a registered response, as does a request outside the SDRAM space.
module n2d_dcache #(
    // Supported geometries: 2 (16 KiB) and 4 (32 KiB) ways.
    parameter int unsigned WAYS = 4
) (
    input  logic         clk_i,
    input  logic         rst_i,

    input  logic         cpu_request_valid_i,
    output logic         cpu_request_ready_o,
    input  logic         cpu_request_write_i,
    input  logic [31:0]  cpu_request_address_i,
    input  logic [31:0]  cpu_request_write_data_i,
    input  logic [3:0]   cpu_request_byte_enable_i,
    output logic         cpu_response_valid_o,
    output logic [31:0]  cpu_response_data_o,
    output logic         cpu_response_error_o,

    output logic         line_request_valid_o,
    input  logic         line_request_ready_i,
    output logic         line_request_write_o,
    output logic [25:0]  line_request_address_o,
    output logic [127:0] line_request_write_data_o,
    output logic [15:0]  line_request_byte_enable_o,
    input  logic         line_response_valid_i,
    input  logic [127:0] line_response_data_i,
    input  logic         line_response_error_i,

    input  logic         maintenance_valid_i,
    output logic         maintenance_ready_o,
    output logic         maintenance_done_o,
    output logic         maintenance_error_o,
    output logic         hit_event_o,
    output logic         miss_event_o
);
    localparam int unsigned SET_COUNT = 512;
    localparam int unsigned SET_WIDTH = 9;
    localparam int unsigned TAG_WIDTH = 13;
    localparam int unsigned WAY_WIDTH = $clog2(WAYS);
    // Tree pseudo-LRU: WAYS-1 node bits per set, heap-ordered from the root
    // (node n at bit n-1, children 2n and 2n+1). A node bit names the subtree
    // holding the next victim; a two-way set reduces to one victim bit.
    localparam int unsigned PLRU_WIDTH = WAYS - 1;

    generate
    if (WAYS != 2 && WAYS != 4) begin : g_unsupported_ways
        $error("n2d_dcache supports WAYS of 2 or 4");
    end
    endgenerate

    function automatic logic [WAY_WIDTH-1:0] plru_victim(input logic [PLRU_WIDTH-1:0] bits);
        int unsigned node;
        logic [WAY_WIDTH-1:0] victim;
        node = 1;
        victim = '0;
        for (int level = 0; level < int'(WAY_WIDTH); level++) begin
            victim = (victim << 1) | WAY_WIDTH'(bits[node - 1]);
            node = 2 * node + 32'(bits[node - 1]);
        end
        return victim;
    endfunction

    // Point every node on the touched way's path at the other subtree.
    function automatic logic [PLRU_WIDTH-1:0] plru_touch(
            input logic [PLRU_WIDTH-1:0] bits, input logic [WAY_WIDTH-1:0] touched);
        int unsigned node;
        logic [PLRU_WIDTH-1:0] result;
        logic branch;
        node = 1;
        result = bits;
        for (int level = 0; level < int'(WAY_WIDTH); level++) begin
            branch = touched[int'(WAY_WIDTH) - 1 - level];
            result[node - 1] = !branch;
            node = 2 * node + 32'(branch);
        end
        return result;
    endfunction

    // The maintenance states stay last: the RAM read address selects the
    // walk set for every state at or after STATE_MAINTENANCE_READ.
    typedef enum logic [3:0] {
        STATE_IDLE,
        STATE_LOOKUP,
        STATE_WRITEBACK_REQUEST,
        STATE_WRITEBACK_RESPONSE,
        STATE_REFILL_REQUEST,
        STATE_REFILL_RESPONSE,
        STATE_MAINTENANCE_READ,
        STATE_MAINTENANCE_SCAN,
        STATE_MAINTENANCE_WRITEBACK_REQUEST,
        STATE_MAINTENANCE_WRITEBACK_RESPONSE
    } state_t;

    // Control state, captured request, victim capture, the store-hit forward
    // record, the maintenance walk and registered (miss/error) CPU and
    // maintenance outputs (pulses reset low like every field).
    // line_buffer holds the dirty victim on a miss; after a store hit it holds
    // the written line for the forward record. The two uses never overlap: a
    // miss captures its victim on the edge that ends the forwarded lookup.
    typedef struct packed {
        state_t                state;
        logic [31:2]           request_address;
        logic                  request_write;
        logic [31:0]           request_write_data;
        logic [3:0]            request_byte_enable;
        logic [WAY_WIDTH-1:0]  victim_way;
        logic [TAG_WIDTH-1:0]  victim_tag;
        logic [127:0]          line_buffer;
        logic                  forward_valid;
        logic [WAY_WIDTH-1:0]  forward_way;
        logic [SET_WIDTH-1:0]  forward_set;
        logic [SET_WIDTH-1:0]  maintenance_set;
        logic [WAY_WIDTH-1:0]  maintenance_way;
        logic                  cpu_response_valid;
        logic [31:0]           cpu_response_data;
        logic                  cpu_response_error;
        logic                  maintenance_done;
        logic                  maintenance_error;
        logic                  hit_event;
        logic                  miss_event;
    } regs_t;
    localparam regs_t REGS_RESET = '{
        state: STATE_IDLE,
        request_address: 30'b0,
        request_write: 1'b0,
        request_write_data: 32'b0,
        request_byte_enable: 4'b0,
        victim_way: '0,
        victim_tag: '0,
        line_buffer: '0,
        forward_valid: 1'b0,
        forward_way: '0,
        forward_set: '0,
        maintenance_set: '0,
        maintenance_way: '0,
        cpu_response_valid: 1'b0,
        cpu_response_data: 32'b0,
        cpu_response_error: 1'b0,
        maintenance_done: 1'b0,
        maintenance_error: 1'b0,
        hit_event: 1'b0,
        miss_event: 1'b0};
    regs_t regs_q, regs_d;

    logic [TAG_WIDTH-1:0] tag_read_q [0:WAYS-1];
    logic [SET_COUNT-1:0] valid_q [0:WAYS-1];
    logic [SET_COUNT-1:0] dirty_q [0:WAYS-1];
    logic [127:0] data_read_q [0:WAYS-1];
    logic [127:0] lookup_line [0:WAYS-1];
    logic [SET_COUNT-1:0][PLRU_WIDTH-1:0] replacement_q, replacement_d;

    logic [SET_WIDTH-1:0] request_set;
    logic [TAG_WIDTH-1:0] request_tag;
    logic [1:0] request_word;
    logic [WAYS-1:0] hit_ways;
    logic [WAY_WIDTH-1:0] selected_hit_way;
    logic [WAY_WIDTH-1:0] selected_victim_way;
    logic [127:0] merged_refill_line;
    integer refill_lane;
    logic [127:0] merged_hit_line;
    logic [31:0] hit_word;
    logic maintenance_advance_set;
    logic lookup;
    logic lookup_hit;
    logic lookup_miss;
    logic store_hit;
    logic request_accept;
    logic request_address_error;
    logic [SET_WIDTH-1:0] accept_set;

    assign request_set = regs_q.request_address[12:4];
    assign request_tag = regs_q.request_address[25:13];
    assign request_word = regs_q.request_address[3:2];
    assign accept_set = cpu_request_address_i[12:4];
    // At most one way holds a tag, so the hit way is the OR of the indices
    // of the hitting ways. The victim is the lowest invalid way, otherwise
    // the set's pseudo-LRU way.
    always_comb begin
        selected_hit_way = '0;
        selected_victim_way = plru_victim(replacement_q[request_set]);
        for (int way_index = WAYS - 1; way_index >= 0; way_index--) begin
            hit_ways[way_index] = valid_q[way_index][request_set] &&
                (tag_read_q[way_index] == request_tag);
            if (hit_ways[way_index]) selected_hit_way |= WAY_WIDTH'(way_index);
            if (!valid_q[way_index][request_set])
                selected_victim_way = WAY_WIDTH'(way_index);
        end
    end
    assign lookup = regs_q.state == STATE_LOOKUP;
    assign lookup_hit = lookup && (hit_ways != '0);
    assign lookup_miss = lookup && (hit_ways == '0);
    assign store_hit = lookup_hit && regs_q.request_write;

    // Store-hit write forward: the line written on the previous edge replaces
    // the old RAM word that this lookup read for the same set and way.
    genvar fwd_way;
    generate
    for (fwd_way = 0; fwd_way < WAYS; fwd_way = fwd_way + 1) begin : g_forward
        logic forward_match;
        assign forward_match = regs_q.forward_valid &&
            (regs_q.forward_set == request_set) &&
            (regs_q.forward_way == WAY_WIDTH'(fwd_way));
        assign lookup_line[fwd_way] = forward_match ? regs_q.line_buffer :
            data_read_q[fwd_way];
    end
    endgenerate
    assign hit_word = lookup_line[selected_hit_way][request_word * 32 +: 32];

    logic refill_ok;
    assign refill_ok = regs_q.state == STATE_REFILL_RESPONSE &&
        line_response_valid_i && !line_response_error_i;
    logic writeback_ok;
    assign writeback_ok = regs_q.state == STATE_WRITEBACK_RESPONSE &&
        line_response_valid_i && !line_response_error_i;
    logic maintenance_clear;
    assign maintenance_clear = (regs_q.state == STATE_MAINTENANCE_SCAN &&
         !(valid_q[regs_q.maintenance_way][regs_q.maintenance_set] &&
           dirty_q[regs_q.maintenance_way][regs_q.maintenance_set])) ||
        (regs_q.state == STATE_MAINTENANCE_WRITEBACK_RESPONSE &&
         line_response_valid_i && !line_response_error_i);
    logic [SET_WIDTH-1:0] metadata_set;
    assign metadata_set = maintenance_clear ? regs_q.maintenance_set : request_set;
    logic [WAY_WIDTH-1:0] metadata_way;
    assign metadata_way = maintenance_clear ? regs_q.maintenance_way :
        lookup_hit ? selected_hit_way : regs_q.victim_way;
    logic valid_write;
    assign valid_write = refill_ok || maintenance_clear;
    logic dirty_write;
    assign dirty_write = valid_write || writeback_ok || store_hit;
    logic dirty_value;
    assign dirty_value = (refill_ok && regs_q.request_write) || store_hit;

    // A hit or an installing refill makes its way the most recently used.
    always_comb begin
        replacement_d = replacement_q;
        replacement_d[request_set] = plru_touch(replacement_q[request_set],
            lookup_hit ? selected_hit_way : regs_q.victim_way);
    end
    logic replacement_update;
    assign replacement_update = lookup_hit || refill_ok;
    `N2A_DFF_RST_EN(replacement_q, replacement_d, clk_i, replacement_update, rst_i, '0)

    // Read the next set while retiring the current last-way entry. This keeps
    // the clean maintenance walk at one entry per cycle with synchronous RAM.
    logic maintenance_last_way;
    assign maintenance_last_way = regs_q.maintenance_way == WAY_WIDTH'(WAYS - 1);
    logic maintenance_last_set;
    assign maintenance_last_set = regs_q.maintenance_set == SET_WIDTH'(SET_COUNT - 1);
    assign maintenance_advance_set = maintenance_last_way && maintenance_clear;

    always_comb begin
        merged_refill_line = line_response_data_i;
        for (refill_lane = 0; refill_lane < 4; refill_lane = refill_lane + 1) begin
            if (regs_q.request_write && regs_q.request_byte_enable[refill_lane]) begin
                merged_refill_line[(request_word * 32) + (refill_lane * 8) +: 8] =
                    regs_q.request_write_data[refill_lane * 8 +: 8];
            end
        end
    end

    always_comb begin
        merged_hit_line = lookup_line[selected_hit_way];
        for (int lane = 0; lane < 4; lane++) begin
            if (regs_q.request_byte_enable[lane])
                merged_hit_line[request_word * 32 + lane * 8 +: 8] =
                    regs_q.request_write_data[lane * 8 +: 8];
        end
    end

    // A request is accepted from idle, or on the edge that samples a hit.
    assign cpu_request_ready_o = !maintenance_valid_i &&
        ((regs_q.state == STATE_IDLE) || lookup_hit);
    assign request_accept = cpu_request_valid_i && cpu_request_ready_o;
    assign request_address_error = cpu_request_address_i[31:26] != 6'b0;
    assign maintenance_ready_o = regs_q.state == STATE_IDLE;
    assign line_request_valid_o = (regs_q.state == STATE_WRITEBACK_REQUEST) ||
                                  (regs_q.state == STATE_REFILL_REQUEST) ||
                                  (regs_q.state == STATE_MAINTENANCE_WRITEBACK_REQUEST);
    assign line_request_write_o = (regs_q.state == STATE_WRITEBACK_REQUEST) ||
                                  (regs_q.state == STATE_MAINTENANCE_WRITEBACK_REQUEST);
    assign line_request_address_o = (regs_q.state == STATE_REFILL_REQUEST) ?
        {regs_q.request_address[25:4], 4'b0000} :
        (regs_q.state == STATE_MAINTENANCE_WRITEBACK_REQUEST) ?
        {tag_read_q[regs_q.maintenance_way], regs_q.maintenance_set, 4'b0000} :
        {regs_q.victim_tag[12:0], request_set, 4'b0000};
    assign line_request_write_data_o = !line_request_write_o ? 128'b0 :
        (regs_q.state == STATE_MAINTENANCE_WRITEBACK_REQUEST) ?
        data_read_q[regs_q.maintenance_way] : regs_q.line_buffer;
    assign line_request_byte_enable_o = line_request_write_o ? 16'hffff : 16'h0000;

    // The CPU-side read address comes straight from the request address so
    // the accept edge performs the read. The maintenance walk reads its own
    // set; refill and store-hit writes use the captured request set.
    logic [SET_WIDTH-1:0] maintenance_read_set;
    assign maintenance_read_set = regs_q.maintenance_set + 9'(maintenance_advance_set);
    logic [SET_WIDTH-1:0] read_set;
    assign read_set = (regs_q.state >= STATE_MAINTENANCE_READ) ?
        maintenance_read_set : accept_set;

    // One synchronous read and one full-line write per way: infer simple
    // dual-port M9Ks. Only validity/control state resets, never RAM contents.
    genvar way;
    generate
    for (way = 0; way < WAYS; way = way + 1) begin : g_way
        // Decode one metadata write address per way, rather than synthesizing
        // several independently indexed write networks for the same bit array.
        // Each way owns its actual metadata registers; outer arrays are read views.
        logic [SET_COUNT-1:0] valid_state_q, valid_state_d;
        assign valid_q[way] = valid_state_q;
        logic valid_update;
        assign valid_update = (metadata_way == WAY_WIDTH'(way)) && valid_write;
        logic [SET_COUNT-1:0] dirty_state_q, dirty_state_d;
        assign dirty_q[way] = dirty_state_q;
        logic dirty_update;
        assign dirty_update = (metadata_way == WAY_WIDTH'(way)) && dirty_write;
        always_comb begin
            valid_state_d = valid_state_q;
            valid_state_d[metadata_set] = refill_ok;
            dirty_state_d = dirty_state_q;
            dirty_state_d[metadata_set] = dirty_value;
        end
        `N2A_DFF_RST_EN(valid_state_q, valid_state_d, clk_i,
                        valid_update, rst_i, '0)
        `N2A_DFF_RST_EN(dirty_state_q, dirty_state_d, clk_i,
                        dirty_update, rst_i, '0)
        logic refill_write;
        assign refill_write = !rst_i && refill_ok && regs_q.victim_way == WAY_WIDTH'(way);
        logic hit_write;
        assign hit_write = !rst_i && store_hit && selected_hit_way == WAY_WIDTH'(way);
        logic data_write;
        assign data_write = refill_write || hit_write;
        logic [127:0] write_line;
        assign write_line = refill_write ? merged_refill_line : merged_hit_line;
        // The maintenance walk and the next request read a different set
        // than the one being written, so data and tag are simple dual-port.
        n2a_sdp_ram #(.DATA_WIDTH(128), .DEPTH(SET_COUNT)) u_data_ram (
            .clk_i(clk_i),
            .write_enable_i(data_write),
            .write_address_i(request_set),
            .write_data_i(write_line),
            .read_address_i(read_set),
            .read_data_o(data_read_q[way])
        );
        n2a_sdp_ram #(.DATA_WIDTH(TAG_WIDTH), .DEPTH(SET_COUNT)) u_tag_ram (
            .clk_i(clk_i),
            .write_enable_i(refill_write),
            .write_address_i(request_set),
            .write_data_i(request_tag),
            .read_address_i(read_set),
            .read_data_o(tag_read_q[way])
        );
    end

    endgenerate

    // Pulse outputs default low every clock, including under reset, exactly
    // as the defaults are applied ahead of the reset value selection.
    always_comb begin
        regs_d = regs_q;
        regs_d.cpu_response_valid = 1'b0;
        regs_d.cpu_response_error = 1'b0;
        regs_d.maintenance_done = 1'b0;
        regs_d.maintenance_error = 1'b0;
        regs_d.hit_event = lookup_hit;
        regs_d.miss_event = lookup_miss;
        regs_d.forward_valid = 1'b0;
        case (regs_q.state)
            STATE_IDLE, STATE_LOOKUP: begin
                if (lookup_miss) begin
                    regs_d.victim_way = selected_victim_way;
                    regs_d.victim_tag = tag_read_q[selected_victim_way];
                    regs_d.line_buffer = lookup_line[selected_victim_way];
                    if (valid_q[selected_victim_way][request_set] &&
                        dirty_q[selected_victim_way][request_set]) begin
                        regs_d.state = STATE_WRITEBACK_REQUEST;
                    end else begin
                        regs_d.state = STATE_REFILL_REQUEST;
                    end
                end else begin
                    if (store_hit) begin
                        regs_d.line_buffer = merged_hit_line;
                        regs_d.forward_valid = 1'b1;
                        regs_d.forward_way = selected_hit_way;
                        regs_d.forward_set = request_set;
                    end
                    if (lookup && !request_accept) begin
                        regs_d.state = STATE_IDLE;
                    end else if (!lookup && maintenance_valid_i) begin
                        regs_d.maintenance_set = '0;
                        regs_d.maintenance_way = '0;
                        regs_d.state = STATE_MAINTENANCE_READ;
                    end
                end
                if (request_accept) begin
                    regs_d.request_address = cpu_request_address_i[31:2];
                    regs_d.request_write = cpu_request_write_i;
                    regs_d.request_write_data = cpu_request_write_data_i;
                    regs_d.request_byte_enable = cpu_request_byte_enable_i;
                    if (request_address_error) begin
                        regs_d.cpu_response_data = 32'b0;
                        regs_d.cpu_response_error = 1'b1;
                        regs_d.cpu_response_valid = 1'b1;
                        regs_d.state = STATE_IDLE;
                    end else begin
                        regs_d.state = STATE_LOOKUP;
                    end
                end
            end

            STATE_WRITEBACK_REQUEST: begin
                if (line_request_ready_i) regs_d.state = STATE_WRITEBACK_RESPONSE;
            end

            STATE_WRITEBACK_RESPONSE: begin
                if (line_response_valid_i) begin
                    if (line_response_error_i) begin
                        regs_d.cpu_response_data = 32'b0;
                        regs_d.cpu_response_error = 1'b1;
                        regs_d.cpu_response_valid = 1'b1;
                        regs_d.state = STATE_IDLE;
                    end else begin
                        regs_d.state = STATE_REFILL_REQUEST;
                    end
                end
            end

            STATE_REFILL_REQUEST: begin
                if (line_request_ready_i) regs_d.state = STATE_REFILL_RESPONSE;
            end

            STATE_REFILL_RESPONSE: begin
                if (line_response_valid_i) begin
                    if (line_response_error_i) begin
                        regs_d.cpu_response_data = 32'b0;
                        regs_d.cpu_response_error = 1'b1;
                    end else begin
                        regs_d.cpu_response_data = regs_q.request_write ? 32'b0 :
                            line_response_data_i[request_word * 32 +: 32];
                    end
                    regs_d.cpu_response_valid = 1'b1;
                    regs_d.state = STATE_IDLE;
                end
            end

            STATE_MAINTENANCE_READ: regs_d.state = STATE_MAINTENANCE_SCAN;

            STATE_MAINTENANCE_SCAN: begin
                regs_d.state = STATE_MAINTENANCE_SCAN;
                if (valid_q[regs_q.maintenance_way][regs_q.maintenance_set] &&
                    dirty_q[regs_q.maintenance_way][regs_q.maintenance_set]) begin
                    regs_d.state = STATE_MAINTENANCE_WRITEBACK_REQUEST;
                end else begin
                    if (maintenance_last_way) begin
                        if (maintenance_last_set) begin
                            regs_d.maintenance_done = 1'b1;
                            regs_d.state = STATE_IDLE;
                        end else begin
                            regs_d.maintenance_set = regs_q.maintenance_set + 1'b1;
                            regs_d.maintenance_way = '0;
                        end
                    end else begin
                        regs_d.maintenance_way = regs_q.maintenance_way + 1'b1;
                    end
                end
            end

            STATE_MAINTENANCE_WRITEBACK_REQUEST: begin
                if (line_request_ready_i) regs_d.state = STATE_MAINTENANCE_WRITEBACK_RESPONSE;
            end

            STATE_MAINTENANCE_WRITEBACK_RESPONSE: begin
                if (line_response_valid_i) begin
                    if (line_response_error_i) begin
                        regs_d.maintenance_error = 1'b1;
                        regs_d.maintenance_done = 1'b1;
                        regs_d.state = STATE_IDLE;
                    end else begin
                        if (maintenance_last_way) begin
                            if (maintenance_last_set) begin
                                regs_d.maintenance_done = 1'b1;
                                regs_d.state = STATE_IDLE;
                            end else begin
                                regs_d.maintenance_set = regs_q.maintenance_set + 1'b1;
                                regs_d.maintenance_way = '0;
                                regs_d.state = STATE_MAINTENANCE_SCAN;
                            end
                        end else begin
                            regs_d.maintenance_way = regs_q.maintenance_way + 1'b1;
                            regs_d.state = STATE_MAINTENANCE_SCAN;
                        end
                    end
                end
            end

            default: regs_d.state = STATE_IDLE;
        endcase
    end

    `N2A_DFF_RST_VAL(regs_q, regs_d, clk_i, rst_i, REGS_RESET)
    // A hit responds combinationally in LOOKUP (stores return zero data); a
    // refill or local error responds from the registered fields. They never
    // coincide.
    assign cpu_response_valid_o = lookup_hit || regs_q.cpu_response_valid;
    assign cpu_response_data_o = lookup_hit ?
        (regs_q.request_write ? 32'b0 : hit_word) : regs_q.cpu_response_data;
    assign cpu_response_error_o = regs_q.cpu_response_error;
    assign maintenance_done_o = regs_q.maintenance_done;
    assign maintenance_error_o = regs_q.maintenance_error;
    assign hit_event_o = regs_q.hit_event;
    assign miss_event_o = regs_q.miss_event;

    // Diagnostic at the request capture: request clock, unguarded by reset,
    // $error action, always present.
    `N2A_ASSERT_CLOCKED_ERROR_WHEN_UNGUARDED(clk_i, rst_i, request_accept,
        !$isunknown(cpu_request_address_i[1:0]),
        "D-cache request byte offset is unknown")
    `N2A_ASSERT_CLOCKED_ERROR_UNGUARDED(clk_i, rst_i,
        !(lookup_hit && regs_q.cpu_response_valid),
        "D-cache hit and registered response coincide")
    `N2A_ASSERT_CLOCKED_ERROR_UNGUARDED(clk_i, rst_i, !lookup || $onehot0(hit_ways),
        "D-cache tag present in more than one way")
    // Data requests are never withdrawn: an unaccepted request and its
    // payload stay presented until ready.
    `N2A_ASSERT_ERROR_STABLE_WHEN(data_request_held, clk_i, rst_i,
        cpu_request_valid_i && !cpu_request_ready_o,
        {cpu_request_valid_i, cpu_request_write_i, cpu_request_address_i,
         cpu_request_write_data_i, cpu_request_byte_enable_i})
endmodule
