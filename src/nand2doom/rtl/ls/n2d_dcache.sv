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
//
// With PREFETCH_LINES set (1 or 2), every line the cache installs from
// memory or from the prefetch buffer requests the next sequential line as a
// low-priority prefetch into a PREFETCH_LINES-entry buffer. The cache keeps
// one line transaction: a presented prefetch holds until accepted, and a
// demand writeback or refill waits for its response. A miss whose line is
// buffered installs it from the buffer in the refill-request cycle instead of
// reading memory. A demand writeback drops a buffered copy of its line, and
// maintenance clears the buffer and discards a prefetch in flight.
module n2d_dcache #(
    // Supported geometries: 2 (16 KiB) and 4 (32 KiB) ways.
    parameter int unsigned WAYS = 4,
    // Prefetch buffer lines: 0 disables next-line prefetch.
    parameter int unsigned PREFETCH_LINES = 0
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
    // The presented line request is a prefetch: lowest arbitration priority.
    output logic         line_request_prefetch_o,
    input  logic         line_response_valid_i,
    input  logic [127:0] line_response_data_i,
    input  logic         line_response_error_i,

    input  logic         maintenance_valid_i,
    output logic         maintenance_ready_o,
    output logic         maintenance_done_o,
    output logic         maintenance_error_o,
    output logic         hit_event_o,
    output logic         miss_event_o,
    output logic         prefetch_issue_event_o,
    output logic         prefetch_useful_event_o,
    output logic         prefetch_drop_event_o
);
    localparam int unsigned SET_COUNT = 512;
    localparam int unsigned SET_WIDTH = 9;
    localparam int unsigned TAG_WIDTH = 13;
    localparam int unsigned WAY_WIDTH = $clog2(WAYS);
    // Tree pseudo-LRU: WAYS-1 node bits per set, heap-ordered from the root
    // (node n at bit n-1, children 2n and 2n+1). A node bit names the subtree
    // holding the next victim; a two-way set reduces to one victim bit.
    localparam int unsigned PLRU_WIDTH = WAYS - 1;
    localparam int unsigned LINE_WIDTH = 22;
    localparam bit PREFETCH = PREFETCH_LINES != 0;
    // Buffer storage keeps one slot when prefetch is disabled; it is never
    // loaded then, so synthesis removes it.
    localparam int unsigned BUFFER_SLOTS = PREFETCH ? PREFETCH_LINES : 1;
    localparam int unsigned SLOT_WIDTH = BUFFER_SLOTS > 1 ? $clog2(BUFFER_SLOTS) : 1;

    generate
    if (WAYS != 2 && WAYS != 4) begin : g_unsupported_ways
        $error("n2d_dcache supports WAYS of 2 or 4");
    end
    if (PREFETCH_LINES > 2) begin : g_unsupported_prefetch
        $error("n2d_dcache supports PREFETCH_LINES of 0, 1 or 2");
    end
    endgenerate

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
        // The one prefetch line transaction: presented until accepted, then
        // owed one response; discard drops that response (maintenance).
        logic                  prefetch_valid;
        logic                  prefetch_accepted;
        logic                  prefetch_discard;
        logic [LINE_WIDTH-1:0] prefetch_line;
        logic [BUFFER_SLOTS-1:0] buffer_valid;
        logic [BUFFER_SLOTS-1:0][LINE_WIDTH-1:0] buffer_line;
        logic [BUFFER_SLOTS-1:0][127:0] buffer_data;
        logic [SLOT_WIDTH-1:0] buffer_next;
        logic                  prefetch_issue_event;
        logic                  prefetch_useful_event;
        // Dropped lines not yet reported; one is reported per clock.
        logic [2:0]            prefetch_drop_backlog;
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
        miss_event: 1'b0,
        prefetch_valid: 1'b0,
        prefetch_accepted: 1'b0,
        prefetch_discard: 1'b0,
        prefetch_line: '0,
        buffer_valid: '0,
        buffer_line: '0,
        buffer_data: '0,
        buffer_next: '0,
        prefetch_issue_event: 1'b0,
        prefetch_useful_event: 1'b0,
        prefetch_drop_backlog: 3'b0};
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
    // The pseudo-LRU victim follows the node bits from the root.
    logic [WAY_WIDTH-1:0] plru_victim_way;
    always_comb begin
        int unsigned node;
        node = 1;
        plru_victim_way = '0;
        for (int level = 0; level < int'(WAY_WIDTH); level++) begin
            plru_victim_way = (plru_victim_way << 1) |
                WAY_WIDTH'(replacement_q[request_set][node - 1]);
            node = 2 * node + 32'(replacement_q[request_set][node - 1]);
        end
    end

    // At most one way holds a tag, so the hit way is the OR of the indices
    // of the hitting ways. The victim is the lowest invalid way, otherwise
    // the set's pseudo-LRU way.
    always_comb begin
        selected_hit_way = '0;
        selected_victim_way = plru_victim_way;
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

    // Prefetch buffer lookup for the captured request line. Only the
    // refill-request state consults it, after the arrays missed.
    logic [LINE_WIDTH-1:0] request_line;
    assign request_line = regs_q.request_address[25:4];
    logic [BUFFER_SLOTS-1:0] buffer_match;
    logic [SLOT_WIDTH-1:0] buffer_match_slot;
    always_comb begin
        buffer_match_slot = '0;
        for (int slot = 0; slot < int'(BUFFER_SLOTS); slot++) begin
            buffer_match[slot] = PREFETCH && regs_q.buffer_valid[slot] &&
                regs_q.buffer_line[slot] == request_line;
            if (buffer_match[slot]) buffer_match_slot = SLOT_WIDTH'(slot);
        end
    end
    // A buffered miss line installs in the refill-request cycle without a
    // line request; it is the same install as a refill from memory.
    logic buffer_refill;
    assign buffer_refill = regs_q.state == STATE_REFILL_REQUEST && (buffer_match != '0);
    logic refill_ok;
    assign refill_ok = (regs_q.state == STATE_REFILL_RESPONSE &&
        line_response_valid_i && !line_response_error_i) || buffer_refill;
    logic [127:0] refill_line;
    assign refill_line = buffer_refill ? regs_q.buffer_data[buffer_match_slot] :
        line_response_data_i;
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

    // A hit or an installing refill makes its way the most recently used:
    // every node on the way's path points at the other subtree.
    logic [WAY_WIDTH-1:0] touched_way;
    assign touched_way = lookup_hit ? selected_hit_way : regs_q.victim_way;
    always_comb begin
        int unsigned node;
        logic branch;
        node = 1;
        replacement_d = replacement_q;
        for (int level = 0; level < int'(WAY_WIDTH); level++) begin
            branch = touched_way[int'(WAY_WIDTH) - 1 - level];
            replacement_d[request_set][node - 1] = !branch;
            node = 2 * node + 32'(branch);
        end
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
        merged_refill_line = refill_line;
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
    // One line transaction at a time: a demand request is presented only
    // while no prefetch is presented or owed a response, and a presented
    // prefetch holds its payload until accepted.
    logic prefetch_present;
    assign prefetch_present = regs_q.prefetch_valid && !regs_q.prefetch_accepted;
    logic demand_request;
    assign demand_request = !regs_q.prefetch_valid &&
        ((regs_q.state == STATE_WRITEBACK_REQUEST) ||
         (regs_q.state == STATE_REFILL_REQUEST && !buffer_refill) ||
         (regs_q.state == STATE_MAINTENANCE_WRITEBACK_REQUEST));
    logic demand_request_ready;
    assign demand_request_ready = demand_request && line_request_ready_i;
    assign line_request_valid_o = prefetch_present || demand_request;
    assign line_request_prefetch_o = prefetch_present;
    assign line_request_write_o = !prefetch_present &&
        ((regs_q.state == STATE_WRITEBACK_REQUEST) ||
         (regs_q.state == STATE_MAINTENANCE_WRITEBACK_REQUEST));
    assign line_request_address_o = prefetch_present ? {regs_q.prefetch_line, 4'b0000} :
        (regs_q.state == STATE_REFILL_REQUEST) ?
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

    // Next-line prefetch, started by every install (refill or buffer) unless
    // maintenance is requested, a prefetch of another line is owed, or the
    // next line is already buffered or being prefetched.
    logic [LINE_WIDTH-1:0] next_line;
    assign next_line = request_line + 1'b1;
    logic prefetch_response;
    assign prefetch_response = regs_q.prefetch_valid && regs_q.prefetch_accepted &&
        line_response_valid_i;
    logic maintenance_start;
    assign maintenance_start = regs_q.state == STATE_IDLE && maintenance_valid_i;
    logic next_line_held;
    always_comb begin
        next_line_held = regs_q.prefetch_valid && regs_q.prefetch_line == next_line;
        for (int slot = 0; slot < int'(BUFFER_SLOTS); slot++) begin
            if (regs_q.buffer_valid[slot] && regs_q.buffer_line[slot] == next_line)
                next_line_held = 1'b1;
        end
    end
    logic start_prefetch;
    assign start_prefetch = PREFETCH && refill_ok && !maintenance_valid_i &&
        (!regs_q.prefetch_valid || prefetch_response) && !next_line_held;
    // A completed prefetch fills the buffer unless it failed or maintenance
    // discards it. The slot is the lowest free one (including the one a
    // buffer refill frees this cycle), otherwise the round-robin slot.
    logic buffer_load;
    assign buffer_load = prefetch_response && !line_response_error_i &&
        !regs_q.prefetch_discard && !maintenance_start;
    logic [BUFFER_SLOTS-1:0] buffer_free;
    assign buffer_free = ~regs_q.buffer_valid | (buffer_refill ? buffer_match : '0);
    logic [SLOT_WIDTH-1:0] load_slot;
    always_comb begin
        load_slot = regs_q.buffer_next;
        for (int slot = int'(BUFFER_SLOTS) - 1; slot >= 0; slot--) begin
            if (buffer_free[slot]) load_slot = SLOT_WIDTH'(slot);
        end
    end
    // A successful demand writeback drops a buffered copy of the victim line:
    // the buffer may have read it while the cache held it dirty.
    logic [LINE_WIDTH-1:0] victim_line;
    assign victim_line = {regs_q.victim_tag, request_set};
    logic [BUFFER_SLOTS-1:0] writeback_match;
    always_comb begin
        for (int slot = 0; slot < int'(BUFFER_SLOTS); slot++) begin
            writeback_match[slot] = writeback_ok && regs_q.buffer_valid[slot] &&
                regs_q.buffer_line[slot] == victim_line;
        end
    end
    // Lines dropped unused this clock: a discarded or failed response, a
    // replaced slot, a writeback match and the slots maintenance clears.
    logic [2:0] drop_count;
    always_comb begin
        drop_count = 3'(prefetch_response && !buffer_load) +
            3'(buffer_load && !buffer_free[load_slot]);
        for (int slot = 0; slot < int'(BUFFER_SLOTS); slot++) begin
            drop_count += 3'(writeback_match[slot]) +
                3'(maintenance_start && regs_q.buffer_valid[slot]);
        end
    end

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
        regs_d.prefetch_issue_event = start_prefetch;
        regs_d.prefetch_useful_event = buffer_refill;
        regs_d.prefetch_drop_backlog = regs_q.prefetch_drop_backlog -
            3'(regs_q.prefetch_drop_backlog != 3'b0) + drop_count;

        // Prefetch transaction: acceptance, then exactly one response.
        if (prefetch_present && line_request_ready_i) regs_d.prefetch_accepted = 1'b1;
        if (prefetch_response) begin
            regs_d.prefetch_valid = 1'b0;
            regs_d.prefetch_accepted = 1'b0;
            regs_d.prefetch_discard = 1'b0;
        end
        if (maintenance_start) begin
            regs_d.buffer_valid = '0;
            regs_d.prefetch_discard = regs_q.prefetch_valid && !prefetch_response;
        end
        regs_d.buffer_valid &= ~writeback_match;
        if (buffer_refill) regs_d.buffer_valid &= ~buffer_match;
        if (buffer_load) begin
            regs_d.buffer_valid[load_slot] = 1'b1;
            regs_d.buffer_line[load_slot] = regs_q.prefetch_line;
            regs_d.buffer_data[load_slot] = line_response_data_i;
            regs_d.buffer_next = SLOT_WIDTH'(BUFFER_SLOTS > 1 ? int'(load_slot) + 1 : 0);
        end
        if (start_prefetch) begin
            regs_d.prefetch_valid = 1'b1;
            regs_d.prefetch_accepted = 1'b0;
            regs_d.prefetch_discard = 1'b0;
            regs_d.prefetch_line = next_line;
        end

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
                if (demand_request_ready) regs_d.state = STATE_WRITEBACK_RESPONSE;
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
                if (buffer_refill) begin
                    regs_d.cpu_response_data = regs_q.request_write ? 32'b0 :
                        refill_line[request_word * 32 +: 32];
                    regs_d.cpu_response_valid = 1'b1;
                    regs_d.state = STATE_IDLE;
                end else if (demand_request_ready) begin
                    regs_d.state = STATE_REFILL_RESPONSE;
                end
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
                if (demand_request_ready) regs_d.state = STATE_MAINTENANCE_WRITEBACK_RESPONSE;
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
    assign prefetch_issue_event_o = regs_q.prefetch_issue_event;
    assign prefetch_useful_event_o = regs_q.prefetch_useful_event;
    assign prefetch_drop_event_o = regs_q.prefetch_drop_backlog != 3'b0;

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
    `N2A_ASSERT_CLOCKED_ERROR_UNGUARDED(clk_i, rst_i,
        !(regs_q.prefetch_valid && (regs_q.state == STATE_WRITEBACK_RESPONSE ||
          regs_q.state == STATE_REFILL_RESPONSE ||
          regs_q.state == STATE_MAINTENANCE_WRITEBACK_RESPONSE)),
        "D-cache prefetch owed while a demand line response is owed")
    `N2A_ASSERT_CLOCKED_ERROR_UNGUARDED(clk_i, rst_i,
        !line_response_valid_i || prefetch_response ||
        regs_q.state == STATE_WRITEBACK_RESPONSE ||
        regs_q.state == STATE_REFILL_RESPONSE ||
        regs_q.state == STATE_MAINTENANCE_WRITEBACK_RESPONSE,
        "D-cache line response without an accepted transaction")
    `N2A_ASSERT_CLOCKED_ERROR_UNGUARDED(clk_i, rst_i,
        {1'b0, regs_q.prefetch_drop_backlog} + {1'b0, drop_count} <= 4'd7,
        "D-cache prefetch drop backlog overflow")
    // Data requests are never withdrawn: an unaccepted request and its
    // payload stay presented until ready.
    `N2A_ASSERT_ERROR_STABLE_WHEN(data_request_held, clk_i, rst_i,
        cpu_request_valid_i && !cpu_request_ready_o,
        {cpu_request_valid_i, cpu_request_write_i, cpu_request_address_i,
         cpu_request_write_data_i, cpu_request_byte_enable_i})
endmodule
