`include "src/common/rtl/macros.vh"

// Blocking 16 KiB two-way instruction cache with a one-edge hit and an
// optional next-line prefetch into a one-line buffer.
//
// The accept edge reads both ways' packed {tag, line} words at the set taken
// directly from the request address. The following cycle (LOOKUP) compares
// tags and drives a hit response combinationally from the RAM outputs; on a
// hit, ready stays high so the next request may be accepted on the edge that
// samples this response. A miss drops ready, refills one line and returns the
// word through a registered response; a locally failed request (outside the
// 26-bit space or unaligned) also responds through that register.
//
// With PREFETCH set, every demand line that misses the arrays (refilled,
// taken from the buffer, or adopted from an in-flight prefetch) requests the
// next sequential line as a low-priority prefetch. One line transaction is
// tracked at a time: a demand miss to the line being prefetched adopts that
// transaction, any other demand miss waits for it. A completed prefetch
// fills the buffer, which LOOKUP checks beside the arrays; a buffer hit
// installs the line into the arrays (FILL) and responds one edge later.
// Maintenance clears the buffer and discards the response of a prefetch in
// flight, so it never waits for a prefetch.
module n2d_icache #(
    // Product compositions set 1; 0 keeps the plain blocking cache.
    parameter int unsigned PREFETCH = 0
) (
    input  logic         clk_i,
    input  logic         rst_i,

    input  logic         cpu_request_valid_i,
    output logic         cpu_request_ready_o,
    input  logic [31:0]  cpu_request_address_i,
    output logic         cpu_response_valid_o,
    output logic [31:0]  cpu_response_data_o,
    output logic         cpu_response_error_o,

    output logic         line_request_valid_o,
    input  logic         line_request_ready_i,
    output logic         line_request_write_o,
    output logic [25:0]  line_request_address_o,
    output logic [127:0] line_request_write_data_o,
    output logic [15:0]  line_request_byte_enable_o,
    // The presented line request is a prefetch: arbitration lowest priority.
    output logic         line_request_prefetch_o,
    input  logic         line_response_valid_i,
    input  logic [127:0] line_response_data_i,
    input  logic         line_response_error_i,

    input  logic         maintenance_valid_i,
    output logic         maintenance_ready_o,
    output logic         maintenance_done_o,
    output logic         hit_event_o,
    output logic         miss_event_o,
    output logic         prefetch_issue_event_o,
    output logic         prefetch_useful_event_o,
    output logic         prefetch_drop_event_o
);
    localparam int unsigned SET_COUNT = 512;
    localparam int unsigned SET_WIDTH = 9;
    localparam int unsigned TAG_WIDTH = 13;
    localparam int unsigned LINE_WIDTH = 22;

    typedef enum logic [2:0] {
        STATE_IDLE,
        STATE_LOOKUP,
        STATE_MISS,
        STATE_FILL,
        STATE_INVALIDATE
    } state_t;

    // Control state, captured request, the one line transaction, the
    // prefetch buffer and registered (miss/error) CPU and maintenance outputs
    // (pulses reset low like every other field).
    typedef struct packed {
        state_t                state;
        logic [31:0]           request_address;
        logic                  victim_way;
        logic [SET_WIDTH-1:0]  invalidate_set;
        logic                  txn_valid;
        logic                  txn_accepted;
        logic                  txn_prefetch;
        logic                  txn_discard;
        logic [LINE_WIDTH-1:0] txn_line;
        logic                  buffer_valid;
        logic [LINE_WIDTH-1:0] buffer_line;
        logic [127:0]          buffer_data;
        logic                  cpu_response_valid;
        logic [31:0]           cpu_response_data;
        logic                  cpu_response_error;
        logic                  maintenance_done;
        logic                  hit_event;
        logic                  miss_event;
        logic                  prefetch_issue_event;
        logic                  prefetch_useful_event;
        logic                  prefetch_drop_event;
        logic                  prefetch_drop_carry;
    } regs_t;
    localparam regs_t REGS_RESET = '{
        state: STATE_IDLE,
        request_address: 32'b0,
        victim_way: 1'b0,
        invalidate_set: '0,
        txn_valid: 1'b0,
        txn_accepted: 1'b0,
        txn_prefetch: 1'b0,
        txn_discard: 1'b0,
        txn_line: '0,
        buffer_valid: 1'b0,
        buffer_line: '0,
        buffer_data: 128'b0,
        cpu_response_valid: 1'b0,
        cpu_response_data: 32'b0,
        cpu_response_error: 1'b0,
        maintenance_done: 1'b0,
        hit_event: 1'b0,
        miss_event: 1'b0,
        prefetch_issue_event: 1'b0,
        prefetch_useful_event: 1'b0,
        prefetch_drop_event: 1'b0,
        prefetch_drop_carry: 1'b0};
    regs_t regs_q, regs_d;

    logic [TAG_WIDTH-1:0] tag_read_q [0:1];
    logic [SET_COUNT-1:0] valid_q [0:1];
    logic [127:0] data_read_q [0:1];
    logic [SET_COUNT-1:0] replacement_q, replacement_d;

    logic [SET_WIDTH-1:0]  request_set;
    logic [TAG_WIDTH-1:0]  request_tag;
    logic [LINE_WIDTH-1:0] request_line;
    logic [1:0]            request_word;
    logic                  hit_way0;
    logic                  hit_way1;
    logic                  selected_hit_way;
    logic                  lookup;
    logic                  lookup_hit;
    logic                  lookup_array_miss;
    logic                  buffer_hit;
    logic                  adopt;
    logic                  adopt_fill;
    logic                  lookup_miss;
    logic [31:0]           hit_word;
    logic                  request_accept;
    logic                  request_address_error;
    logic                  txn_response;
    logic                  demand_response;
    logic                  prefetch_response;
    logic                  refill_ok;
    logic                  fill;
    logic                  install;
    logic [127:0]          install_data;
    logic                  invalidate;
    logic                  maintenance_start;
    logic [SET_WIDTH-1:0]  ram_set;

    assign request_set = regs_q.request_address[12:4];
    assign request_tag = regs_q.request_address[25:13];
    assign request_line = regs_q.request_address[25:4];
    assign request_word = regs_q.request_address[3:2];
    assign hit_way0 = valid_q[0][request_set] && (tag_read_q[0] == request_tag);
    assign hit_way1 = valid_q[1][request_set] && (tag_read_q[1] == request_tag);
    assign selected_hit_way = hit_way1;
    assign lookup = regs_q.state == STATE_LOOKUP;
    assign lookup_hit = lookup && (hit_way0 || hit_way1);
    assign lookup_array_miss = lookup && !(hit_way0 || hit_way1);
    // The buffer only ever holds a line while PREFETCH is set.
    assign buffer_hit = lookup_array_miss && regs_q.buffer_valid &&
        regs_q.buffer_line == request_line;
    // A demand miss to the line being prefetched adopts that transaction; if
    // its response arrives in this very cycle the line goes through the
    // buffer and FILL instead. A failing response is not adopted, so the
    // demand retries and reports its own error.
    assign adopt = lookup_array_miss && !buffer_hit && regs_q.txn_valid &&
        regs_q.txn_prefetch && !regs_q.txn_discard && regs_q.txn_line == request_line &&
        !(line_response_valid_i && line_response_error_i);
    assign adopt_fill = adopt && line_response_valid_i;
    assign lookup_miss = lookup_array_miss && !buffer_hit;
    assign hit_word = data_read_q[selected_hit_way][request_word * 32 +: 32];
    assign txn_response = regs_q.txn_valid && line_response_valid_i;
    assign demand_response = txn_response && !regs_q.txn_prefetch;
    assign prefetch_response = txn_response && regs_q.txn_prefetch;
    assign refill_ok = demand_response && !line_response_error_i;
    assign fill = regs_q.state == STATE_FILL;
    assign install = refill_ok || fill;
    assign install_data = fill ? regs_q.buffer_data : line_response_data_i;
    assign invalidate = regs_q.state == STATE_INVALIDATE;

    // A request is accepted from idle, or on the edge that samples a hit.
    // Ready never depends on request valid, so withdrawing an unaccepted
    // instruction request has no effect.
    assign cpu_request_ready_o = !maintenance_valid_i &&
        ((regs_q.state == STATE_IDLE) || lookup_hit);
    assign request_accept = cpu_request_valid_i && cpu_request_ready_o;
    assign request_address_error = (cpu_request_address_i[31:26] != 6'b0) ||
        (cpu_request_address_i[1:0] != 2'b0);
    // Maintenance never waits for a prefetch: an outstanding one is
    // discarded on arrival instead.
    assign maintenance_ready_o = regs_q.state == STATE_IDLE;
    assign maintenance_start = (regs_q.state == STATE_IDLE) && maintenance_valid_i;
    // A presented request is held, payload and priority, until accepted.
    assign line_request_valid_o = regs_q.txn_valid && !regs_q.txn_accepted;
    assign line_request_write_o = 1'b0;
    assign line_request_address_o = {regs_q.txn_line, 4'b0000};
    assign line_request_write_data_o = 128'b0;
    assign line_request_byte_enable_o = 16'b0;
    assign line_request_prefetch_o = regs_q.txn_prefetch;

    // The RAM address comes straight from the request address so the accept
    // edge performs the read; only an install addresses the captured set.
    assign ram_set = (regs_q.state == STATE_MISS || fill) ? request_set :
        cpu_request_address_i[12:4];

    logic [SET_WIDTH-1:0] metadata_set;
    assign metadata_set = invalidate ? regs_q.invalidate_set : request_set;
    // Pseudo-LRU bit per set: points at the way to victimize next.
    always_comb begin
        replacement_d = replacement_q;
        replacement_d[metadata_set] = !invalidate &&
            ~(lookup_hit ? selected_hit_way : regs_q.victim_way);
    end
    logic replacement_update;
    assign replacement_update = invalidate || install || lookup_hit;
    `N2A_DFF_RST_EN(replacement_q, replacement_d, clk_i,
                    replacement_update, rst_i, '0)

    // One synchronous read and one full-line write per way: infer simple
    // dual-port M9Ks. Only validity/control state resets, never RAM contents.
    genvar way;
    generate
    for (way = 0; way < 2; way = way + 1) begin : g_way
        // Each way owns its actual metadata registers; outer arrays are read views.
        logic [SET_COUNT-1:0] valid_state_q, valid_state_d;
        assign valid_q[way] = valid_state_q;
        logic valid_update;
        assign valid_update = invalidate || (install && regs_q.victim_way == 1'(way));
        always_comb begin
            valid_state_d = valid_state_q;
            valid_state_d[metadata_set] = !invalidate;
        end
        `N2A_DFF_RST_EN(valid_state_q, valid_state_d, clk_i,
                        valid_update, rst_i, '0)
        // Tag and line share one write enable and the read address equals the
        // write address, so one packed {tag, line} word per set keeps the
        // single-port shape (common memory contract, SHARED_CONTRACTS.md).
        logic refill_write;
        assign refill_write = !rst_i && install && regs_q.victim_way == 1'(way);
        logic [TAG_WIDTH+127:0] way_write;
        assign way_write = {request_tag, install_data};
        logic [TAG_WIDTH+127:0] way_read;
        n2a_sync_ram #(.DATA_WIDTH(TAG_WIDTH + 128), .DEPTH(SET_COUNT)) u_way_ram (
            .clk_i(clk_i),
            .write_enable_i(refill_write),
            .address_i(ram_set),
            .write_data_i(way_write),
            .read_data_o(way_read)
        );
        assign tag_read_q[way] = way_read[TAG_WIDTH+127:128];
        assign data_read_q[way] = way_read[127:0];
    end

    endgenerate

    // Prefetch of the line after the current demand line, started when the
    // demand line is installed (refill or buffer). It is skipped while
    // maintenance is requested, while the port is still owned, or when the
    // buffer already holds that line.
    logic [LINE_WIDTH-1:0] next_line;
    logic                  port_free;
    logic                  start_prefetch;
    logic                  buffer_load;
    logic                  response_drop;
    logic                  buffer_replace_drop;
    logic                  buffer_clear_drop;
    assign next_line = request_line + 1'b1;
    // A transaction ending this cycle frees the port for the next edge.
    assign port_free = !regs_q.txn_valid || txn_response;
    assign start_prefetch = (PREFETCH != 0) && install && port_free &&
        !maintenance_valid_i &&
        !(regs_q.buffer_valid && regs_q.buffer_line == next_line);
    // A completed prefetch fills the buffer unless it failed, maintenance
    // discards it, or a coincident buffer hit still needs the old line.
    assign buffer_load = prefetch_response && !line_response_error_i &&
        !regs_q.txn_discard && !maintenance_start && !buffer_hit;
    assign response_drop = prefetch_response && !buffer_load;
    assign buffer_replace_drop = buffer_load && regs_q.buffer_valid;
    assign buffer_clear_drop = maintenance_start && regs_q.buffer_valid;

    // Pulse outputs default low every clock, including under reset, exactly
    // as the defaults are applied ahead of the reset value selection.
    always_comb begin
        regs_d = regs_q;
        regs_d.cpu_response_valid = 1'b0;
        regs_d.cpu_response_error = 1'b0;
        regs_d.maintenance_done = 1'b0;
        regs_d.hit_event = lookup_hit;
        // Any array miss, including those the prefetch buffer serves.
        regs_d.miss_event = lookup_array_miss;
        regs_d.prefetch_issue_event = start_prefetch;
        regs_d.prefetch_useful_event = buffer_hit || adopt;
        // At most two lines drop in one cycle (an arriving response and the
        // buffer cleared by maintenance); the second is reported next cycle.
        regs_d.prefetch_drop_event = response_drop || buffer_replace_drop ||
            buffer_clear_drop || regs_q.prefetch_drop_carry;
        regs_d.prefetch_drop_carry = response_drop && buffer_clear_drop;

        // Line transaction: acceptance, then exactly one response.
        if (line_request_valid_o && line_request_ready_i) regs_d.txn_accepted = 1'b1;
        if (txn_response) begin
            regs_d.txn_valid = 1'b0;
            regs_d.txn_accepted = 1'b0;
            regs_d.txn_prefetch = 1'b0;
            regs_d.txn_discard = 1'b0;
        end
        if (buffer_hit) regs_d.buffer_valid = 1'b0;
        if (buffer_load) begin
            regs_d.buffer_valid = 1'b1;
            regs_d.buffer_line = regs_q.txn_line;
            regs_d.buffer_data = line_response_data_i;
        end
        if (adopt && !adopt_fill) regs_d.txn_prefetch = 1'b0;
        if (adopt_fill) regs_d.buffer_valid = 1'b0;
        if (start_prefetch) begin
            regs_d.txn_valid = 1'b1;
            regs_d.txn_accepted = 1'b0;
            regs_d.txn_prefetch = 1'b1;
            regs_d.txn_discard = 1'b0;
            regs_d.txn_line = next_line;
        end

        case (regs_q.state)
            STATE_IDLE, STATE_LOOKUP: begin
                if (lookup_array_miss) begin
                    if (!valid_q[0][request_set]) regs_d.victim_way = 1'b0;
                    else if (!valid_q[1][request_set]) regs_d.victim_way = 1'b1;
                    else regs_d.victim_way = replacement_q[request_set];
                    regs_d.state = (buffer_hit || adopt_fill) ? STATE_FILL : STATE_MISS;
                    if (lookup_miss && !adopt && port_free) begin
                        // Own demand transaction, presented from the next edge.
                        regs_d.txn_valid = 1'b1;
                        regs_d.txn_accepted = 1'b0;
                        regs_d.txn_prefetch = 1'b0;
                        regs_d.txn_discard = 1'b0;
                        regs_d.txn_line = request_line;
                    end
                end else if (lookup && !request_accept) begin
                    regs_d.state = STATE_IDLE;
                end else if (maintenance_start) begin
                    regs_d.invalidate_set = '0;
                    regs_d.buffer_valid = 1'b0;
                    regs_d.txn_discard = regs_q.txn_valid && !txn_response;
                    regs_d.state = STATE_INVALIDATE;
                end
                if (request_accept) begin
                    regs_d.request_address = cpu_request_address_i;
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

            STATE_MISS: begin
                if (demand_response) begin
                    if (line_response_error_i) begin
                        regs_d.cpu_response_data = 32'b0;
                        regs_d.cpu_response_error = 1'b1;
                    end else begin
                        regs_d.cpu_response_data = line_response_data_i[request_word * 32 +: 32];
                    end
                    regs_d.cpu_response_valid = 1'b1;
                    regs_d.state = STATE_IDLE;
                end else if (port_free && !(regs_q.txn_valid && !regs_q.txn_prefetch)) begin
                    // Own demand transaction, once a prefetch frees the port.
                    regs_d.txn_valid = 1'b1;
                    regs_d.txn_accepted = 1'b0;
                    regs_d.txn_prefetch = 1'b0;
                    regs_d.txn_discard = 1'b0;
                    regs_d.txn_line = request_line;
                end
            end

            STATE_FILL: begin
                regs_d.cpu_response_data = regs_q.buffer_data[request_word * 32 +: 32];
                regs_d.cpu_response_valid = 1'b1;
                regs_d.state = STATE_IDLE;
            end

            STATE_INVALIDATE: begin
                if (regs_q.invalidate_set == 9'd511) begin
                    regs_d.maintenance_done = 1'b1;
                    regs_d.state = STATE_IDLE;
                end else begin
                    regs_d.invalidate_set = regs_q.invalidate_set + 1'b1;
                end
            end

            default: regs_d.state = STATE_IDLE;
        endcase
    end

    `N2A_DFF_RST_VAL(regs_q, regs_d, clk_i, rst_i, REGS_RESET)
    // A hit responds combinationally in LOOKUP; a refill, buffer fill or
    // local error responds from the registered fields. They never coincide.
    assign cpu_response_valid_o = lookup_hit || regs_q.cpu_response_valid;
    assign cpu_response_data_o = lookup_hit ? hit_word : regs_q.cpu_response_data;
    assign cpu_response_error_o = regs_q.cpu_response_error;
    assign maintenance_done_o = regs_q.maintenance_done;
    assign hit_event_o = regs_q.hit_event;
    assign miss_event_o = regs_q.miss_event;
    assign prefetch_issue_event_o = regs_q.prefetch_issue_event;
    assign prefetch_useful_event_o = regs_q.prefetch_useful_event;
    assign prefetch_drop_event_o = regs_q.prefetch_drop_event;

    `N2A_ASSERT_CLOCKED_ERROR_UNGUARDED(clk_i, rst_i,
        !(lookup_hit && regs_q.cpu_response_valid),
        "I-cache hit and registered response coincide")
    `N2A_ASSERT_CLOCKED_ERROR_UNGUARDED(clk_i, rst_i,
        !line_response_valid_i || (regs_q.txn_valid && regs_q.txn_accepted),
        "I-cache line response without an accepted transaction")
    `N2A_ASSERT_CLOCKED_ERROR_UNGUARDED(clk_i, rst_i,
        !(regs_q.txn_valid && !regs_q.txn_prefetch) || regs_q.state == STATE_MISS,
        "I-cache demand transaction outside the miss state")
    `N2A_ASSERT_CLOCKED_ERROR_UNGUARDED(clk_i, rst_i,
        !(regs_q.prefetch_drop_carry && (response_drop || buffer_replace_drop ||
          buffer_clear_drop)),
        "I-cache prefetch drop carry coincides with another drop")
endmodule
