`include "src/common/rtl/macros.vh"

module n2d_icache (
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
    input  logic         line_response_valid_i,
    input  logic [127:0] line_response_data_i,
    input  logic         line_response_error_i,

    input  logic         maintenance_valid_i,
    output logic         maintenance_ready_o,
    output logic         maintenance_done_o,
    output logic         hit_event_o,
    output logic         miss_event_o
);
    localparam int unsigned SET_COUNT = 512;
    localparam int unsigned SET_WIDTH = 9;
    localparam int unsigned TAG_WIDTH = 13;

    typedef enum logic [2:0] {
        STATE_IDLE,
        STATE_READ,
        STATE_LOOKUP,
        STATE_LINE_REQUEST,
        STATE_LINE_RESPONSE,
        STATE_INVALIDATE
    } state_t;

    // Control state, captured request and registered CPU/maintenance
    // outputs (pulses reset low like every other field).
    typedef struct packed {
        state_t                state;
        logic [31:0]           request_address;
        logic                  victim_way;
        logic [SET_WIDTH-1:0]  invalidate_set;
        logic                  cpu_response_valid;
        logic [31:0]           cpu_response_data;
        logic                  cpu_response_error;
        logic                  maintenance_done;
        logic                  hit_event;
        logic                  miss_event;
    } regs_t;
    localparam regs_t REGS_RESET = '{
        state: STATE_IDLE,
        request_address: 32'b0,
        victim_way: 1'b0,
        invalidate_set: '0,
        cpu_response_valid: 1'b0,
        cpu_response_data: 32'b0,
        cpu_response_error: 1'b0,
        maintenance_done: 1'b0,
        hit_event: 1'b0,
        miss_event: 1'b0};
    regs_t regs_q, regs_d;

    logic [TAG_WIDTH-1:0] tag_read_q [0:1];
    logic [SET_COUNT-1:0] valid_q [0:1];
    logic [127:0] data_read_q [0:1];
    logic [SET_COUNT-1:0] replacement_q, replacement_d;

    logic [SET_WIDTH-1:0] request_set;
    logic [TAG_WIDTH-1:0] request_tag;
    logic [1:0]           request_word;
    logic                 hit_way0;
    logic                 hit_way1;
    logic                 selected_hit_way;
    logic refill_ok;
    assign refill_ok = regs_q.state == STATE_LINE_RESPONSE &&
        line_response_valid_i && !line_response_error_i;
    logic lookup_hit;
    assign lookup_hit = regs_q.state == STATE_LOOKUP && regs_q.request_address[31:26] == 0 &&
        regs_q.request_address[1:0] == 0 && (hit_way0 || hit_way1);
    logic invalidate;
    assign invalidate = regs_q.state == STATE_INVALIDATE;
    logic [SET_WIDTH-1:0] metadata_set;
    assign metadata_set = invalidate ? regs_q.invalidate_set : request_set;
    // Pseudo-LRU bit per set: points at the way to victimize next.
    always_comb begin
        replacement_d = replacement_q;
        replacement_d[metadata_set] = !invalidate &&
            ~(lookup_hit ? selected_hit_way : regs_q.victim_way);
    end
    logic replacement_update;
    assign replacement_update = invalidate || refill_ok || lookup_hit;
    `N2A_DFF_RST_EN(replacement_q, replacement_d, clk_i,
                    replacement_update, rst_i, '0)

    assign request_set = regs_q.request_address[12:4];
    assign request_tag = regs_q.request_address[25:13];
    assign request_word = regs_q.request_address[3:2];
    assign hit_way0 = valid_q[0][request_set] && (tag_read_q[0] == request_tag);
    assign hit_way1 = valid_q[1][request_set] && (tag_read_q[1] == request_tag);
    assign selected_hit_way = hit_way1;

    assign cpu_request_ready_o = (regs_q.state == STATE_IDLE) && !maintenance_valid_i;
    assign maintenance_ready_o = regs_q.state == STATE_IDLE;
    assign line_request_valid_o = regs_q.state == STATE_LINE_REQUEST;
    assign line_request_write_o = 1'b0;
    assign line_request_address_o = {regs_q.request_address[25:4], 4'b0000};
    assign line_request_write_data_o = 128'b0;
    assign line_request_byte_enable_o = 16'b0;

    // One synchronous read and one full-line write per way: infer simple
    // dual-port M9Ks. Only validity/control state resets, never RAM contents.
    genvar way;
    generate
    for (way = 0; way < 2; way = way + 1) begin : g_way
        // Each way owns its actual metadata registers; outer arrays are read views.
        logic [SET_COUNT-1:0] valid_state_q, valid_state_d;
        assign valid_q[way] = valid_state_q;
        logic valid_update;
        assign valid_update = invalidate || (refill_ok && regs_q.victim_way == 1'(way));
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
        assign refill_write = !rst_i && regs_q.state == STATE_LINE_RESPONSE &&
            line_response_valid_i && !line_response_error_i && regs_q.victim_way == 1'(way);
        logic [TAG_WIDTH+127:0] way_read;
        n2a_sync_ram #(.DATA_WIDTH(TAG_WIDTH + 128), .DEPTH(SET_COUNT)) u_way_ram (
            .clk_i(clk_i),
            .write_enable_i(refill_write),
            .address_i(request_set),
            .write_data_i({request_tag, line_response_data_i}),
            .read_data_o(way_read)
        );
        assign tag_read_q[way] = way_read[TAG_WIDTH+127:128];
        assign data_read_q[way] = way_read[127:0];
    end

    endgenerate

    // Pulse outputs default low every clock, including under reset, exactly
    // as the defaults are applied ahead of the reset value selection.
    always_comb begin
        regs_d = regs_q;
        regs_d.cpu_response_valid = 1'b0;
        regs_d.cpu_response_error = 1'b0;
        regs_d.maintenance_done = 1'b0;
        regs_d.hit_event = 1'b0;
        regs_d.miss_event = 1'b0;
        case (regs_q.state)
            STATE_IDLE: begin
                if (maintenance_valid_i) begin
                    regs_d.invalidate_set = '0;
                    regs_d.state = STATE_INVALIDATE;
                end else if (cpu_request_valid_i) begin
                    regs_d.request_address = cpu_request_address_i;
                    regs_d.state = STATE_READ;
                end
            end

            STATE_READ: regs_d.state = STATE_LOOKUP;

            STATE_LOOKUP: begin
                if ((regs_q.request_address[31:26] != 6'b0) ||
                    (regs_q.request_address[1:0] != 2'b0)) begin
                    regs_d.cpu_response_data = 32'b0;
                    regs_d.cpu_response_error = 1'b1;
                    regs_d.cpu_response_valid = 1'b1;
                    regs_d.state = STATE_IDLE;
                end else if (hit_way0 || hit_way1) begin
                    regs_d.cpu_response_data = data_read_q[selected_hit_way]
                        [request_word * 32 +: 32];
                    regs_d.cpu_response_valid = 1'b1;
                    regs_d.hit_event = 1'b1;
                    regs_d.state = STATE_IDLE;
                end else begin
                    if (!valid_q[0][request_set]) regs_d.victim_way = 1'b0;
                    else if (!valid_q[1][request_set]) regs_d.victim_way = 1'b1;
                    else regs_d.victim_way = replacement_q[request_set];
                    regs_d.miss_event = 1'b1;
                    regs_d.state = STATE_LINE_REQUEST;
                end
            end

            STATE_LINE_REQUEST: begin
                if (line_request_ready_i) regs_d.state = STATE_LINE_RESPONSE;
            end

            STATE_LINE_RESPONSE: begin
                if (line_response_valid_i) begin
                    if (line_response_error_i) begin
                        regs_d.cpu_response_data = 32'b0;
                        regs_d.cpu_response_error = 1'b1;
                    end else begin
                        regs_d.cpu_response_data = line_response_data_i[request_word * 32 +: 32];
                    end
                    regs_d.cpu_response_valid = 1'b1;
                    regs_d.state = STATE_IDLE;
                end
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
    assign cpu_response_valid_o = regs_q.cpu_response_valid;
    assign cpu_response_data_o = regs_q.cpu_response_data;
    assign cpu_response_error_o = regs_q.cpu_response_error;
    assign maintenance_done_o = regs_q.maintenance_done;
    assign hit_event_o = regs_q.hit_event;
    assign miss_event_o = regs_q.miss_event;
endmodule
