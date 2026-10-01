`include "src/common/rtl/macros.vh"

module n2d_sdram_controller #(
    parameter int unsigned POWERUP_CYCLES = 5000,
    parameter int unsigned REFRESH_CYCLES = 195,
    parameter int unsigned REFRESH_RESERVE_CYCLES = 64
) (
    input  logic         clk_i,
    input  logic         reset_i,
    input  logic         request_valid_i,
    output logic         request_ready_o,
    input  logic         request_write_i,
    input  logic [25:0]  request_address_i,
    input  logic [127:0] request_write_data_i,
    input  logic [15:0]  request_byte_enable_i,
    output logic         response_valid_o,
    output logic [127:0] response_data_o,
    output logic         response_error_o,
    output logic         init_done_o,

    output logic [12:0]  sdram_address_o,
    output logic [1:0]   sdram_bank_o,
    output logic         sdram_cke_o,
    output logic         sdram_cs_n_o,
    output logic         sdram_ras_n_o,
    output logic         sdram_cas_n_o,
    output logic         sdram_we_n_o,
    output logic [1:0]   sdram_dqm_o,
    output logic [15:0]  sdram_dq_o,
    output logic         sdram_dq_oe_o,
    input  logic [15:0]  sdram_dq_i
);
    typedef enum logic [4:0] {
        ST_POWERUP, ST_INIT_PRE, ST_INIT_PRE_WAIT, ST_INIT_REF1,
        ST_INIT_REF1_WAIT, ST_INIT_REF2, ST_INIT_REF2_WAIT, ST_INIT_MRS,
        ST_INIT_MRS_WAIT, ST_IDLE, ST_ACTIVE, ST_RCD_WAIT, ST_READ_CMD,
        ST_READ_WAIT, ST_READ_CAPTURE, ST_WRITE_CMD, ST_WRITE_NEXT,
        ST_WRITE_RECOVERY, ST_PRECHARGE, ST_PRECHARGE_WAIT, ST_REFRESH,
        ST_REFRESH_WAIT, ST_RESPOND
    } state_t;
    // Controller state, captured request, read capture and registered
    // response/init outputs.
    typedef struct packed {
        state_t        state;
        logic [12:0]   wait_count;
        logic [8:0]    refresh;
        logic          refresh_tracking;
        logic          write;
        logic [25:1]   address;
        logic [127:0]  write_data;
        logic [15:0]   byte_enable;
        logic [127:0]  read_data;
        logic [3:0]    beat;
        logic          init_done;
        logic          response_valid;
        logic [127:0]  response_data;
        logic          response_error;
    } regs_t;
    localparam regs_t REGS_RESET = '{
        state: ST_POWERUP, wait_count: '0, refresh: '0,
        refresh_tracking: 1'b0, write: 1'b0, address: '0, write_data: '0,
        byte_enable: '0, read_data: '0, beat: '0, init_done: 1'b0,
        response_valid: 1'b0, response_data: '0, response_error: 1'b0};
    regs_t regs_q, regs_d;
    localparam logic [12:0] POWERUP_LIMIT = 13'(POWERUP_CYCLES - 1);
    localparam logic [8:0] REFRESH_LIMIT = 9'(REFRESH_CYCLES - 1);
    localparam logic [8:0] REFRESH_START =
        9'(REFRESH_CYCLES - REFRESH_RESERVE_CYCLES);

    logic [9:0] beat_column;
    assign beat_column = regs_q.address[10:1] + {6'b0, regs_q.beat};
    // Board reset release consumes this level. Register it so state-encoding
    // transitions during ordinary transactions cannot glitch an async reset.
    assign request_ready_o = (regs_q.state == ST_IDLE) && (regs_q.refresh < REFRESH_START);

    always_comb begin
        sdram_address_o = 13'b0;
        sdram_bank_o = regs_q.address[25:24];
        sdram_cke_o = 1'b1;
        sdram_cs_n_o = 1'b0;
        sdram_ras_n_o = 1'b1;
        sdram_cas_n_o = 1'b1;
        sdram_we_n_o = 1'b1;
        sdram_dqm_o = 2'b00;
        sdram_dq_o = regs_q.write_data[regs_q.beat*16 +: 16];
        sdram_dq_oe_o = 1'b0;
        case (regs_q.state)
            ST_INIT_PRE, ST_PRECHARGE: begin
                sdram_address_o[10] = 1'b1;
                sdram_ras_n_o = 1'b0; sdram_we_n_o = 1'b0;
            end
            ST_INIT_REF1, ST_INIT_REF2, ST_REFRESH: begin
                sdram_ras_n_o = 1'b0; sdram_cas_n_o = 1'b0;
            end
            ST_INIT_MRS: begin
                // Sequential burst, burst length one, CAS latency two.
                sdram_address_o = 13'h020;
                sdram_bank_o = 2'b00;
                sdram_ras_n_o = 1'b0; sdram_cas_n_o = 1'b0; sdram_we_n_o = 1'b0;
            end
            ST_ACTIVE: begin
                sdram_address_o = regs_q.address[23:11];
                sdram_bank_o = regs_q.address[25:24];
                sdram_ras_n_o = 1'b0;
            end
            ST_READ_CMD: begin
                sdram_address_o[9:0] = beat_column;
                sdram_address_o[10] = 1'b0;
                sdram_cas_n_o = 1'b0;
            end
            ST_WRITE_CMD: begin
                sdram_address_o[9:0] = beat_column;
                sdram_address_o[10] = 1'b0;
                sdram_cas_n_o = 1'b0; sdram_we_n_o = 1'b0;
                sdram_dqm_o = ~regs_q.byte_enable[regs_q.beat*2 +: 2];
                sdram_dq_oe_o = 1'b1;
            end
            default: begin end
        endcase
    end

    assign init_done_o = regs_q.init_done;
    assign response_valid_o = regs_q.response_valid;
    assign response_data_o = regs_q.response_data;
    assign response_error_o = regs_q.response_error;

    always_comb begin
        regs_d = regs_q;
        regs_d.response_valid = 1'b0;
        regs_d.response_error = 1'b0;
        if (regs_q.refresh_tracking && regs_q.state != ST_REFRESH && regs_q.state != ST_INIT_REF2) begin
            if (regs_q.refresh <= REFRESH_LIMIT) regs_d.refresh = regs_q.refresh + 1'b1;
        end
        case (regs_q.state)
            ST_POWERUP: begin
                if (regs_q.wait_count == POWERUP_LIMIT) begin regs_d.wait_count = '0; regs_d.state = ST_INIT_PRE; end
                else regs_d.wait_count = regs_q.wait_count + 1'b1;
            end
            ST_INIT_PRE: regs_d.state = ST_INIT_PRE_WAIT;
            ST_INIT_PRE_WAIT: if (regs_q.wait_count == 1) begin regs_d.wait_count = '0; regs_d.state = ST_INIT_REF1; end else regs_d.wait_count = regs_q.wait_count + 1'b1;
            ST_INIT_REF1: regs_d.state = ST_INIT_REF1_WAIT;
            ST_INIT_REF1_WAIT: if (regs_q.wait_count == 1) begin regs_d.wait_count = '0; regs_d.state = ST_INIT_REF2; end else regs_d.wait_count = regs_q.wait_count + 1'b1;
            ST_INIT_REF2: begin
                regs_d.refresh = '0;
                regs_d.refresh_tracking = 1'b1;
                regs_d.state = ST_INIT_REF2_WAIT;
            end
            ST_INIT_REF2_WAIT: if (regs_q.wait_count == 1) begin regs_d.wait_count = '0; regs_d.state = ST_INIT_MRS; end else regs_d.wait_count = regs_q.wait_count + 1'b1;
            ST_INIT_MRS: regs_d.state = ST_INIT_MRS_WAIT;
            ST_INIT_MRS_WAIT: if (regs_q.wait_count == 1) begin
                regs_d.wait_count = '0;
                regs_d.init_done = 1'b1;
                regs_d.state = ST_IDLE;
            end else regs_d.wait_count = regs_q.wait_count + 1'b1;
            ST_IDLE: begin
                if (regs_q.refresh >= REFRESH_START) begin
                    regs_d.state = ST_REFRESH;
                end else if (request_valid_i) begin
                    if ((request_address_i[3:0] != 4'b0) ||
                        (!request_write_i && request_byte_enable_i != 16'b0)) begin
                        regs_d.response_error = 1'b1;
                        regs_d.response_valid = 1'b1;
                    end else begin
                        regs_d.write = request_write_i;
                        regs_d.address = request_address_i[25:1];
                        regs_d.write_data = request_write_data_i;
                        regs_d.byte_enable = request_byte_enable_i;
                        regs_d.read_data = '0;
                        regs_d.beat = '0;
                        regs_d.state = ST_ACTIVE;
                    end
                end
            end
            ST_ACTIVE: regs_d.state = ST_RCD_WAIT;
            ST_RCD_WAIT: if (regs_q.wait_count == 1) begin regs_d.wait_count = '0; regs_d.state = regs_q.write ? ST_WRITE_CMD : ST_READ_CMD; end else regs_d.wait_count = regs_q.wait_count + 1'b1;
            ST_READ_CMD: begin regs_d.wait_count = '0; regs_d.state = ST_READ_WAIT; end
            // The READ command is captured at T0; enter capture at T1 and
            // sample in ST_READ_CAPTURE at T2 for CAS latency two.
            ST_READ_WAIT: regs_d.state = ST_READ_CAPTURE;
            ST_READ_CAPTURE: begin
                regs_d.read_data[regs_q.beat*16 +: 16] = sdram_dq_i;
                if (regs_q.beat == 7) regs_d.state = ST_PRECHARGE;
                else begin regs_d.beat = regs_q.beat + 1'b1; regs_d.state = ST_READ_CMD; end
            end
            ST_WRITE_CMD: regs_d.state = ST_WRITE_NEXT;
            ST_WRITE_NEXT: begin
                if (regs_q.beat == 7) begin regs_d.wait_count = '0; regs_d.state = ST_WRITE_RECOVERY; end
                else begin regs_d.beat = regs_q.beat + 1'b1; regs_d.state = ST_WRITE_CMD; end
            end
            ST_WRITE_RECOVERY: if (regs_q.wait_count == 1) begin regs_d.wait_count = '0; regs_d.state = ST_PRECHARGE; end else regs_d.wait_count = regs_q.wait_count + 1'b1;
            ST_PRECHARGE: regs_d.state = ST_PRECHARGE_WAIT;
            ST_PRECHARGE_WAIT: if (regs_q.wait_count == 1) begin regs_d.wait_count = '0; regs_d.state = ST_RESPOND; end else regs_d.wait_count = regs_q.wait_count + 1'b1;
            ST_REFRESH: begin regs_d.refresh = '0; regs_d.state = ST_REFRESH_WAIT; end
            ST_REFRESH_WAIT: if (regs_q.wait_count == 1) begin regs_d.wait_count = '0; regs_d.state = ST_IDLE; end else regs_d.wait_count = regs_q.wait_count + 1'b1;
            ST_RESPOND: begin
                regs_d.response_data = regs_q.write ? 128'b0 : regs_q.read_data;
                regs_d.response_valid = 1'b1;
                regs_d.state = ST_IDLE;
            end
            default: begin regs_d.state = ST_POWERUP; regs_d.init_done = 1'b0; end
        endcase
    end

    `N2A_DFF_RST_VAL(regs_q, regs_d, clk_i, reset_i, REGS_RESET)

    `N2A_ASSERT_CLOCKED(clk_i, reset_i, !(sdram_dq_oe_o && regs_q.state != ST_WRITE_CMD))
    `N2A_ASSERT_CLOCKED_FATAL_WHEN(clk_i, reset_i, regs_q.refresh_tracking,
        regs_q.refresh <= REFRESH_LIMIT, "SDRAM refresh deadline exceeded")
    // A newly presented request may differ from the preceding idle payload.
    // Stability is required only after a request was stalled at an edge.
    `N2A_ASSERT_PROPERTY(sdram_stalled_request_stable, clk_i, reset_i,
        (request_valid_i && !request_ready_o) |=>
        (request_valid_i && $stable({request_write_i, request_address_i,
                                    request_write_data_i, request_byte_enable_i})))
    `N2A_ASSERT_INITIAL(REFRESH_CYCLES > REFRESH_RESERVE_CYCLES)
endmodule
