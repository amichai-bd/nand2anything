`include "src/common/rtl/macros.vh"

// Drain one CRC-validated receive slot into 16-byte SDRAM stores. A slot is
// committed only after every accepted line has made the controller busy and
// the controller has returned idle; the last short line uses a byte mask.
module n2l_boot_dma_writer #(
    parameter int LINE_TIMEOUT_CYCLES = 125_000
) (
    input  logic        clk,
    input  logic        rst,
    input  logic        rx_fault,
    input  logic        frame_valid,
    input  logic        frame_slot,
    input  logic [1:0]  frame_role,
    input  logic [15:0] frame_seq_num,
    input  logic [31:0] frame_generation,
    input  logic [31:0] frame_address,
    input  logic [15:0] frame_length,
    output logic        read_slot,
    output logic [11:0] read_offset,
    input  logic [7:0]  read_byte,
    output logic        done_valid,
    output logic        done_slot,
    output logic        commit_valid,
    input  logic        commit_ready,
    output logic [1:0]  commit_role,
    output logic [15:0] commit_seq_num,
    output logic [31:0] commit_generation,
    output logic [31:0] commit_address,
    output logic [15:0] commit_length,
    output logic        request_valid,
    output logic        request_write,
    output logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0] request_address,
    output logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0] request_data,
    output logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0] request_mask,
    input  logic        request_ready,
    input  logic        response_valid,
    input  logic        sdram_idle,
    input  logic        sdram_initialized,
    output logic        fault,
    output logic        partial_unknown,
    output logic [31:0] line_writes,
    output logic [31:0] wait_cycles
);
    typedef enum logic [2:0] {
        WR_IDLE, WR_RAM, WR_CAPTURE, WR_REQ, WR_WAIT, WR_COMMIT
    } t_phase;

    typedef struct packed {
        t_phase phase;
        logic slot;
        logic [1:0] role;
        logic [15:0] seq_num;
        logic [31:0] generation;
        logic [31:0] address;
        logic [15:0] length;
        logic [12:0] byte_index;
        logic [12:0] line_start;
        logic [3:0] lane;
        logic [127:0] line_data;
        logic [15:0] line_mask;
        logic saw_busy;
        logic current_write_admitted;
        logic [17:0] wait_age;
        logic [31:0] line_writes;
        logic [31:0] wait_cycles;
        logic fault;
    } t_state;

    localparam t_state RESET_STATE = '{phase:WR_IDLE, default:'0};
    t_state state_q;
    t_state state_d;

    `N2A_ASSERT_PARAM(g_line_timeout,
        LINE_TIMEOUT_CYCLES >= 2 && LINE_TIMEOUT_CYCLES <= 262_143,
        "n2l_boot_dma_writer line timeout must fit 18 bits")

    assign read_slot = state_q.slot;
    assign read_offset = state_q.byte_index[11:0];
    assign commit_valid = state_q.phase == WR_COMMIT && !state_q.fault &&
                          !rx_fault;
    assign done_valid = commit_valid && commit_ready;
    assign done_slot = state_q.slot;
    assign commit_role = state_q.role;
    assign commit_seq_num = state_q.seq_num;
    assign commit_generation = state_q.generation;
    assign commit_address = state_q.address;
    assign commit_length = state_q.length;
    assign request_valid = state_q.phase == WR_REQ && !state_q.fault &&
                           !rx_fault && sdram_initialized;
    assign request_write = 1'b1;
    assign request_address = 26'(state_q.address - n2l_pkg::N2L_RAM_BASE_ADDR) +
                             26'(state_q.line_start);
    assign request_data = state_q.line_data;
    assign request_mask = state_q.line_mask;
    assign fault = state_q.fault;
    assign partial_unknown = state_q.fault && state_q.current_write_admitted;
    assign line_writes = state_q.line_writes;
    assign wait_cycles = state_q.wait_cycles;

    always_comb begin
        state_d = state_q;
        if (rx_fault || response_valid ||
            (state_q.phase != WR_IDLE && !sdram_initialized))
            state_d.fault = 1'b1;

        if (!state_q.fault && !state_d.fault) begin
            case (state_q.phase)
                WR_IDLE: if (frame_valid && sdram_initialized) begin
                    if (frame_length == 16'b0 || frame_length > 16'd4096 ||
                        frame_address[3:0] != 4'b0) begin
                        state_d.fault = 1'b1;
                    end else begin
                        state_d.slot = frame_slot;
                        state_d.role = frame_role;
                        state_d.seq_num = frame_seq_num;
                        state_d.generation = frame_generation;
                        state_d.address = frame_address;
                        state_d.length = frame_length;
                        state_d.byte_index = 13'b0;
                        state_d.line_start = 13'b0;
                        state_d.lane = 4'b0;
                        state_d.line_data = 128'b0;
                        state_d.line_mask = 16'b0;
                        state_d.current_write_admitted = 1'b0;
                        state_d.phase = WR_RAM;
                    end
                end
                WR_RAM: state_d.phase = WR_CAPTURE;
                WR_CAPTURE: begin
                    state_d.line_data[8*int'(state_q.lane) +: 8] = read_byte;
                    state_d.line_mask[state_q.lane] = 1'b1;
                    state_d.byte_index = state_q.byte_index + 13'd1;
                    if (state_q.lane == 4'd15 ||
                        state_q.byte_index + 13'd1 == 13'(state_q.length)) begin
                        state_d.wait_age = 18'b0;
                        state_d.phase = WR_REQ;
                    end else begin
                        state_d.lane = state_q.lane + 4'd1;
                        state_d.phase = WR_RAM;
                    end
                end
                WR_REQ: begin
                    if (request_ready) begin
                        state_d.current_write_admitted = 1'b1;
                        state_d.line_writes = state_q.line_writes + 32'd1;
                        state_d.saw_busy = 1'b0;
                        state_d.wait_age = 18'b0;
                        state_d.phase = WR_WAIT;
                    end else begin
                        state_d.wait_cycles = state_q.wait_cycles + 32'd1;
                        state_d.wait_age = state_q.wait_age + 18'd1;
                        if (state_q.wait_age >= 18'(LINE_TIMEOUT_CYCLES - 1))
                            state_d.fault = 1'b1;
                    end
                end
                WR_WAIT: begin
                    if (!sdram_idle) state_d.saw_busy = 1'b1;
                    if (state_q.saw_busy && sdram_idle) begin
                        if (state_q.byte_index == 13'(state_q.length))
                            state_d.phase = WR_COMMIT;
                        else begin
                            state_d.line_start = state_q.byte_index;
                            state_d.lane = 4'b0;
                            state_d.line_data = 128'b0;
                            state_d.line_mask = 16'b0;
                            state_d.phase = WR_RAM;
                        end
                    end else begin
                        state_d.wait_cycles = state_q.wait_cycles + 32'd1;
                        state_d.wait_age = state_q.wait_age + 18'd1;
                        if (state_q.wait_age >= 18'(LINE_TIMEOUT_CYCLES - 1))
                            state_d.fault = 1'b1;
                    end
                end
                WR_COMMIT: if (commit_ready) begin
                    state_d.current_write_admitted = 1'b0;
                    state_d.phase = WR_IDLE;
                end
                default: state_d.fault = 1'b1;
            endcase
        end
    end

    `N2A_DFF_RST_VAL(state_q, state_d, clk, rst, RESET_STATE)
endmodule
