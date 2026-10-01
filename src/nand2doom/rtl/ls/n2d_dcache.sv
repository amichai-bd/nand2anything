`include "src/common/rtl/macros.vh"

module n2d_dcache (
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

    typedef enum logic [3:0] {
        STATE_IDLE,
        STATE_READ,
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

    // Control state, captured request, victim capture, maintenance walk and
    // registered CPU/maintenance outputs (pulses reset low like every field).
    typedef struct packed {
        state_t                state;
        logic [31:2]           request_address;
        logic                  request_write;
        logic [31:0]           request_write_data;
        logic [3:0]            request_byte_enable;
        logic                  victim_way;
        logic [TAG_WIDTH-1:0]  victim_tag;
        logic [127:0]          victim_data;
        logic [SET_WIDTH-1:0]  maintenance_set;
        logic                  maintenance_way;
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
        victim_way: 1'b0,
        victim_tag: '0,
        victim_data: '0,
        maintenance_set: '0,
        maintenance_way: 1'b0,
        cpu_response_valid: 1'b0,
        cpu_response_data: 32'b0,
        cpu_response_error: 1'b0,
        maintenance_done: 1'b0,
        maintenance_error: 1'b0,
        hit_event: 1'b0,
        miss_event: 1'b0};
    regs_t regs_q, regs_d;

    logic [TAG_WIDTH-1:0] tag_read_q [0:1];
    logic [SET_COUNT-1:0] valid_q [0:1];
    logic [SET_COUNT-1:0] dirty_q [0:1];
    logic [127:0] data_read_q [0:1];
    logic [SET_COUNT-1:0] replacement_q, replacement_d;

    logic [SET_WIDTH-1:0] request_set;
    logic [TAG_WIDTH-1:0] request_tag;
    logic [1:0] request_word;
    logic hit_way0;
    logic hit_way1;
    logic selected_hit_way;
    logic selected_victim_way;
    logic [127:0] merged_refill_line;
    integer refill_lane;
    logic [127:0] merged_hit_line;
    logic maintenance_advance_set;
    logic lookup_hit;
    assign lookup_hit = regs_q.state == STATE_LOOKUP && regs_q.request_address[31:26] == 0 &&
        (hit_way0 || hit_way1);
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
    logic metadata_way;
    assign metadata_way = maintenance_clear ? regs_q.maintenance_way :
        lookup_hit ? selected_hit_way : regs_q.victim_way;
    logic valid_write;
    assign valid_write = refill_ok || maintenance_clear;
    logic dirty_write;
    assign dirty_write = valid_write || writeback_ok || (lookup_hit && regs_q.request_write);
    logic dirty_value;
    assign dirty_value = (refill_ok && regs_q.request_write) || (lookup_hit && regs_q.request_write);

    // Pseudo-LRU bit per set: points at the way to victimize next.
    always_comb begin
        replacement_d = replacement_q;
        replacement_d[request_set] = ~(lookup_hit ? selected_hit_way : regs_q.victim_way);
    end
    logic replacement_update;
    assign replacement_update = lookup_hit || refill_ok;
    `N2A_DFF_RST_EN(replacement_q, replacement_d, clk_i, replacement_update, rst_i, '0)

    // Read the next set while retiring the current way-one entry. This keeps
    // the clean maintenance walk at one entry per cycle with synchronous RAM.
    assign maintenance_advance_set = regs_q.maintenance_way &&
        ((regs_q.state == STATE_MAINTENANCE_SCAN &&
          !(valid_q[1][regs_q.maintenance_set] && dirty_q[1][regs_q.maintenance_set])) ||
         (regs_q.state == STATE_MAINTENANCE_WRITEBACK_RESPONSE &&
          line_response_valid_i && !line_response_error_i));

    assign request_set = regs_q.request_address[12:4];
    assign request_tag = regs_q.request_address[25:13];
    assign request_word = regs_q.request_address[3:2];
    assign hit_way0 = valid_q[0][request_set] && (tag_read_q[0] == request_tag);
    assign hit_way1 = valid_q[1][request_set] && (tag_read_q[1] == request_tag);
    assign selected_hit_way = hit_way1;
    assign selected_victim_way = !valid_q[0][request_set] ? 1'b0 :
                                 !valid_q[1][request_set] ? 1'b1 :
                                 replacement_q[request_set];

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
        merged_hit_line = data_read_q[selected_hit_way];
        for (int lane = 0; lane < 4; lane++) begin
            if (regs_q.request_byte_enable[lane])
                merged_hit_line[request_word * 32 + lane * 8 +: 8] =
                    regs_q.request_write_data[lane * 8 +: 8];
        end
    end

    assign cpu_request_ready_o = (regs_q.state == STATE_IDLE) && !maintenance_valid_i;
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
        data_read_q[regs_q.maintenance_way] : regs_q.victim_data;
    assign line_request_byte_enable_o = line_request_write_o ? 16'hffff : 16'h0000;

    // One synchronous read and one full-line write per way: infer simple
    // dual-port M9Ks. Only validity/control state resets, never RAM contents.
    genvar way;
    generate
    for (way = 0; way < 2; way = way + 1) begin : g_way
        // Decode one metadata write address per way, rather than synthesizing
        // several independently indexed write networks for the same bit array.
        // Each way owns its actual metadata registers; outer arrays are read views.
        logic [SET_COUNT-1:0] valid_state_q, valid_state_d;
        assign valid_q[way] = valid_state_q;
        logic valid_update;
        assign valid_update = (metadata_way == 1'(way)) && valid_write;
        logic [SET_COUNT-1:0] dirty_state_q, dirty_state_d;
        assign dirty_q[way] = dirty_state_q;
        logic dirty_update;
        assign dirty_update = (metadata_way == 1'(way)) && dirty_write;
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
        logic [SET_WIDTH-1:0] read_set;
        assign read_set = (regs_q.state >= STATE_MAINTENANCE_READ) ?
            regs_q.maintenance_set + 9'(maintenance_advance_set) : request_set;
        logic refill_write;
        assign refill_write = !rst_i && regs_q.state == STATE_REFILL_RESPONSE &&
            line_response_valid_i && !line_response_error_i && regs_q.victim_way == 1'(way);
        logic hit_write;
        assign hit_write = !rst_i && regs_q.state == STATE_LOOKUP && regs_q.request_write &&
            regs_q.request_address[31:26] == 0 && (hit_way0 || hit_way1) &&
            selected_hit_way == 1'(way);
        logic [127:0] write_line;
        assign write_line = refill_write ? merged_refill_line : merged_hit_line;
        // The maintenance walk reads a different set than the one being
        // written, so data and tag are simple dual-port instances.
        n2a_sdp_ram #(.DATA_WIDTH(128), .DEPTH(SET_COUNT)) u_data_ram (
            .clk_i(clk_i),
            .write_enable_i(refill_write || hit_write),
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
    // as the former process cleared them ahead of its reset branch.
    always_comb begin
        regs_d = regs_q;
        regs_d.cpu_response_valid = 1'b0;
        regs_d.cpu_response_error = 1'b0;
        regs_d.maintenance_done = 1'b0;
        regs_d.maintenance_error = 1'b0;
        regs_d.hit_event = 1'b0;
        regs_d.miss_event = 1'b0;
        case (regs_q.state)
            STATE_IDLE: begin
                if (maintenance_valid_i) begin
                    regs_d.maintenance_set = '0;
                    regs_d.maintenance_way = 1'b0;
                    regs_d.state = STATE_MAINTENANCE_READ;
                end else if (cpu_request_valid_i) begin
                    regs_d.request_address = cpu_request_address_i[31:2];
                    regs_d.request_write = cpu_request_write_i;
                    regs_d.request_write_data = cpu_request_write_data_i;
                    regs_d.request_byte_enable = cpu_request_byte_enable_i;
                    regs_d.state = STATE_READ;
                end
            end

            STATE_READ: regs_d.state = STATE_LOOKUP;

            STATE_LOOKUP: begin
                if (regs_q.request_address[31:26] != 6'b0) begin
                    regs_d.cpu_response_data = 32'b0;
                    regs_d.cpu_response_error = 1'b1;
                    regs_d.cpu_response_valid = 1'b1;
                    regs_d.state = STATE_IDLE;
                end else if (hit_way0 || hit_way1) begin
                    if (regs_q.request_write) begin
                        regs_d.cpu_response_data = 32'b0;
                    end else begin
                        regs_d.cpu_response_data = data_read_q[selected_hit_way]
                            [request_word * 32 +: 32];
                    end
                    regs_d.cpu_response_valid = 1'b1;
                    regs_d.hit_event = 1'b1;
                    regs_d.state = STATE_IDLE;
                end else begin
                    regs_d.victim_way = selected_victim_way;
                    regs_d.victim_tag = tag_read_q[selected_victim_way];
                    regs_d.victim_data = data_read_q[selected_victim_way];
                    regs_d.miss_event = 1'b1;
                    if (valid_q[selected_victim_way][request_set] &&
                        dirty_q[selected_victim_way][request_set]) begin
                        regs_d.state = STATE_WRITEBACK_REQUEST;
                    end else begin
                        regs_d.state = STATE_REFILL_REQUEST;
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
                    if (regs_q.maintenance_way) begin
                        if (regs_q.maintenance_set == 9'd511) begin
                            regs_d.maintenance_done = 1'b1;
                            regs_d.state = STATE_IDLE;
                        end else begin
                            regs_d.maintenance_set = regs_q.maintenance_set + 1'b1;
                            regs_d.maintenance_way = 1'b0;
                        end
                    end else begin
                        regs_d.maintenance_way = 1'b1;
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
                        if (regs_q.maintenance_way) begin
                            if (regs_q.maintenance_set == 9'd511) begin
                                regs_d.maintenance_done = 1'b1;
                                regs_d.state = STATE_IDLE;
                            end else begin
                                regs_d.maintenance_set = regs_q.maintenance_set + 1'b1;
                                regs_d.maintenance_way = 1'b0;
                                regs_d.state = STATE_MAINTENANCE_SCAN;
                            end
                        end else begin
                            regs_d.maintenance_way = 1'b1;
                            regs_d.state = STATE_MAINTENANCE_SCAN;
                        end
                    end
                end
            end

            default: regs_d.state = STATE_IDLE;
        endcase
    end

    `N2A_DFF_RST_VAL(regs_q, regs_d, clk_i, rst_i, REGS_RESET)
    assign cpu_response_valid_o = regs_q.cpu_response_valid;
    assign cpu_response_data_o = regs_q.cpu_response_data;
    assign cpu_response_error_o = regs_q.cpu_response_error;
    assign maintenance_done_o = regs_q.maintenance_done;
    assign maintenance_error_o = regs_q.maintenance_error;
    assign hit_event_o = regs_q.hit_event;
    assign miss_event_o = regs_q.miss_event;

    // Former in-process diagnostic at the IDLE request capture: same clock,
    // same guard path, same $error action, always present.
    `N2A_ASSERT_CLOCKED_ERROR_WHEN_UNGUARDED(clk_i, rst_i,
        (regs_q.state == STATE_IDLE) && !maintenance_valid_i && cpu_request_valid_i,
        !$isunknown(cpu_request_address_i[1:0]),
        "D-cache request byte offset is unknown")
endmodule
