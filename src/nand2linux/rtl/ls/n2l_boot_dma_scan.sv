`include "src/common/rtl/macros.vh"

// Read backing SDRAM after all writes drain. Every declared byte contributes
// to its role's CRC128-N2P; bytes beyond a short final line are ignored.
module n2l_boot_dma_scan #(
    parameter int READ_TIMEOUT_CYCLES = 125_000
) (
    input  logic         clk,
    input  logic         rst,
    input  logic         manifest_valid,
    input  logic [31:0]  generation,
    input  logic [31:0]  firmware_len,
    input  logic [31:0]  kernel_len,
    input  logic [31:0]  dtb_len,
    input  logic [127:0] firmware_expected,
    input  logic [127:0] kernel_expected,
    input  logic [127:0] dtb_expected,
    input  logic         writes_drained,
    input  logic         image_complete,
    input  logic         mutation,
    input  logic         protocol_fault,
    input  logic         scan_start,
    output logic         scan_ready,
    output logic         scan_busy,
    output logic         scan_valid,
    input  logic         scan_ack,
    output logic         verified,
    output logic [31:0]  verified_generation,
    output logic [127:0] firmware_actual,
    output logic [127:0] kernel_actual,
    output logic [127:0] dtb_actual,
    output logic         request_valid,
    output logic         request_write,
    output logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0] request_address,
    output logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0] request_data,
    output logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0] request_mask,
    input  logic         request_ready,
    input  logic         response_valid,
    input  logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0] response_data,
    input  logic         sdram_idle,
    input  logic         sdram_initialized,
    output logic         fault,
    output logic [31:0]  line_reads,
    output logic [31:0]  wait_cycles
);
    typedef enum logic [2:0] {
        SC_IDLE, SC_REQ, SC_WAIT, SC_BYTES, SC_DONE
    } t_phase;

    typedef struct packed {
        t_phase phase;
        logic [1:0] role;
        logic [31:0] offset;
        logic [31:0] epoch;
        logic [2:0][31:0] lengths;
        logic [2:0][127:0] expected;
        logic [2:0][127:0] actual;
        logic [127:0] crc;
        logic [127:0] line_data;
        logic [4:0] line_count;
        logic [4:0] byte_index;
        logic all_match;
        logic verified;
        logic [17:0] wait_age;
        logic [31:0] line_reads;
        logic [31:0] wait_cycles;
        logic fault;
    } t_state;

    localparam t_state RESET_STATE = '{phase:SC_IDLE, default:'0};
    t_state state_q;
    t_state state_d;
    logic [31:0] role_base;
    logic [31:0] remaining;
    logic lengths_ok;
    logic manifest_same;

    `N2A_ASSERT_PARAM(g_read_timeout,
        READ_TIMEOUT_CYCLES >= 2 && READ_TIMEOUT_CYCLES <= 262_143,
        "n2l_boot_dma_scan read timeout must fit 18 bits")

    always_comb begin
        role_base = n2l_pkg::N2L_FIRMWARE_BASE_ADDR;
        case (state_q.role)
            2'd1: role_base = n2l_pkg::N2L_KERNEL_BASE_ADDR;
            2'd2: role_base = n2l_pkg::N2L_DTB_BASE_ADDR;
            default: ;
        endcase
    end
    assign remaining = state_q.lengths[state_q.role] - state_q.offset;
    assign lengths_ok =
        firmware_len != 32'b0 &&
        firmware_len <= n2l_pkg::N2L_FIRMWARE_SIZE_BYTES &&
        kernel_len != 32'b0 &&
        kernel_len <= n2l_pkg::N2L_KERNEL_SIZE_BYTES &&
        dtb_len != 32'b0 &&
        dtb_len <= n2l_pkg::N2L_DTB_SIZE_BYTES;
    assign manifest_same = manifest_valid && generation == state_q.epoch &&
        {dtb_len, kernel_len, firmware_len} == state_q.lengths &&
        {dtb_expected, kernel_expected, firmware_expected} == state_q.expected;

    assign scan_busy = state_q.phase != SC_IDLE;
    assign scan_ready = state_q.phase == SC_IDLE && writes_drained &&
                        image_complete &&
                        !state_q.fault &&
                        !mutation && !protocol_fault && sdram_idle &&
                        sdram_initialized;
    assign scan_valid = state_q.phase == SC_DONE && manifest_same &&
                        image_complete &&
                        writes_drained &&
                        !state_q.fault &&
                        !mutation && !protocol_fault;
    assign verified = state_q.verified && manifest_same && writes_drained &&
                      image_complete &&
                      !state_q.fault &&
                      !mutation && !protocol_fault;
    assign verified_generation = verified ? state_q.epoch : 32'b0;
    assign firmware_actual = state_q.actual[0];
    assign kernel_actual = state_q.actual[1];
    assign dtb_actual = state_q.actual[2];
    assign request_valid = state_q.phase == SC_REQ && !state_q.fault &&
                           !mutation && !protocol_fault && sdram_initialized;
    assign request_write = 1'b0;
    assign request_address = 26'(role_base - n2l_pkg::N2L_RAM_BASE_ADDR) +
                             26'(state_q.offset);
    assign request_data = 128'b0;
    assign request_mask = 16'b0;
    assign fault = state_q.fault;
    assign line_reads = state_q.line_reads;
    assign wait_cycles = state_q.wait_cycles;

    always_comb begin
        state_d = state_q;
        if (mutation) begin
            state_d.verified = 1'b0;
            state_d.epoch = 32'b0;
            state_d.actual = '0;
            if (state_q.phase != SC_IDLE && state_q.phase != SC_DONE)
                state_d.fault = 1'b1;
            else state_d.phase = SC_IDLE;
        end
        if (!writes_drained) begin
            state_d.verified = 1'b0;
            if (state_q.phase == SC_DONE) state_d.phase = SC_IDLE;
            else if (state_q.phase != SC_IDLE) state_d.fault = 1'b1;
        end
        if ((state_q.phase == SC_DONE || state_q.verified) &&
            !manifest_same) begin
            state_d.verified = 1'b0;
            if (state_q.phase == SC_DONE) state_d.phase = SC_IDLE;
        end
        if (protocol_fault ||
            (state_q.phase != SC_IDLE && state_q.phase != SC_DONE &&
             (!manifest_same || !image_complete ||
              !sdram_initialized)) ||
            (response_valid && state_q.phase != SC_WAIT)) begin
            state_d.verified = 1'b0;
            state_d.fault = 1'b1;
        end

        if (!state_q.fault && !state_d.fault && !mutation) begin
            case (state_q.phase)
                SC_IDLE: if (scan_start && scan_ready) begin
                    if (!manifest_valid || generation == 32'b0 || !lengths_ok) begin
                        state_d.fault = 1'b1;
                    end else begin
                        state_d.phase = SC_REQ;
                        state_d.role = 2'b0;
                        state_d.offset = 32'b0;
                        state_d.epoch = generation;
                        state_d.lengths = {dtb_len, kernel_len, firmware_len};
                        state_d.expected = {dtb_expected, kernel_expected,
                                            firmware_expected};
                        state_d.actual = '0;
                        state_d.crc = 128'b0;
                        state_d.all_match = 1'b1;
                        state_d.verified = 1'b0;
                        state_d.wait_age = 18'b0;
                    end
                end
                SC_REQ: begin
                    if (request_ready) begin
                        state_d.phase = SC_WAIT;
                        state_d.wait_age = 18'b0;
                        state_d.line_reads = state_q.line_reads + 32'd1;
                    end else begin
                        state_d.wait_cycles = state_q.wait_cycles + 32'd1;
                        state_d.wait_age = state_q.wait_age + 18'd1;
                        if (state_q.wait_age >= 18'(READ_TIMEOUT_CYCLES - 1))
                            state_d.fault = 1'b1;
                    end
                end
                SC_WAIT: begin
                    if (response_valid) begin
                        state_d.line_data = response_data;
                        state_d.line_count = remaining >= 32'd16 ?
                                             5'd16 : 5'(remaining);
                        state_d.byte_index = 5'b0;
                        state_d.phase = SC_BYTES;
                    end else begin
                        state_d.wait_cycles = state_q.wait_cycles + 32'd1;
                        state_d.wait_age = state_q.wait_age + 18'd1;
                        if (state_q.wait_age >= 18'(READ_TIMEOUT_CYCLES - 1))
                            state_d.fault = 1'b1;
                    end
                end
                SC_BYTES: begin
                    state_d.crc = n2l_boot_dma_pkg::crc128_byte(
                        state_q.crc,
                        state_q.line_data[8*int'(state_q.byte_index) +: 8]);
                    if (state_q.byte_index + 5'd1 == state_q.line_count) begin
                        state_d.offset = state_q.offset + 32'(state_q.line_count);
                        if (state_d.offset == state_q.lengths[state_q.role]) begin
                            state_d.actual[state_q.role] = state_d.crc;
                            state_d.all_match = state_q.all_match &&
                                state_d.crc == state_q.expected[state_q.role];
                            if (state_q.role == 2'd2) begin
                                state_d.verified = state_d.all_match;
                                state_d.phase = SC_DONE;
                            end else begin
                                state_d.role = state_q.role + 2'd1;
                                state_d.offset = 32'b0;
                                state_d.crc = 128'b0;
                                state_d.phase = SC_REQ;
                            end
                        end else state_d.phase = SC_REQ;
                    end else state_d.byte_index = state_q.byte_index + 5'd1;
                end
                SC_DONE: if (scan_ack) state_d.phase = SC_IDLE;
                default: state_d.fault = 1'b1;
            endcase
        end
    end

    `N2A_DFF_RST_VAL(state_q, state_d, clk, rst, RESET_STATE)
endmodule
