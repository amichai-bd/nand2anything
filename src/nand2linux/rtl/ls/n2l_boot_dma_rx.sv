`include "src/common/rtl/macros.vh"

// Two real 4 KiB receive slots. A frame is visible to the SDRAM writer only
// after its complete header and payload pass address/sequence and CRC checks.
// The writer holds each slot until done; free slots are the available credits.
module n2l_boot_dma_rx #(
    parameter int RX_GAP_CYCLES = 12_500_000
) (
    input  logic        clk,
    input  logic        rst,
    input  logic        rx_valid,
    input  logic [7:0]  rx_byte,
    input  logic [15:0] rx_errors,
    input  logic [31:0] firmware_len,
    input  logic [31:0] kernel_len,
    input  logic [31:0] dtb_len,
    input  logic [1:0]  expected_role,
    input  logic [15:0] expected_seq_num,
    input  logic        expected_seq_exhausted,
    input  logic [31:0] expected_generation,
    input  logic [31:0] expected_offset,
    output logic [1:0]  credits,
    output logic        frame_valid,
    output logic        frame_slot,
    output logic [1:0]  frame_role,
    output logic [15:0] frame_seq_num,
    output logic [31:0] frame_generation,
    output logic [31:0] frame_address,
    output logic [15:0] frame_length,
    output logic        accepted_valid,
    output logic [1:0]  accepted_role,
    output logic [15:0] accepted_seq_num,
    output logic [31:0] accepted_generation,
    output logic [31:0] accepted_address,
    output logic [15:0] accepted_length,
    output logic        frame_done,
    input  logic        done_valid,
    input  logic        done_slot,
    input  logic        read_slot,
    input  logic [11:0] read_offset,
    output logic [7:0]  read_byte,
    output logic        reject_valid,
    input  logic        reject_ready,
    output logic [15:0] reject_seq_num,
    output logic        fault
);
    typedef enum logic [2:0] {
        RX_IDLE, RX_HEADER, RX_CHECK_HEADER, RX_PAYLOAD, RX_CRC
    } t_phase;

    typedef struct packed {
        t_phase phase;
        logic [1:0] free_slot;
        logic [1:0] pending;
        logic rx_slot;
        logic [3:0] header_index;
        logic [12:0] payload_count;
        logic [1:0] crc_index;
        logic [31:0] crc_state;
        logic [31:0] received_crc;
        logic [1:0] role;
        logic [5:0] role_high;
        logic [15:0] seq_num;
        logic [31:0] generation;
        logic [31:0] offset;
        logic [15:0] length;
        logic [15:0] reserved;
        logic header_good;
        logic [31:0] checked_address;
        logic [1:0][1:0] slot_role;
        logic [1:0][15:0] slot_seq_num;
        logic [1:0][31:0] slot_generation;
        logic [1:0][31:0] slot_address;
        logic [1:0][15:0] slot_length;
        logic reject_valid;
        logic [15:0] reject_seq_num;
        logic [23:0] gap_cycles;
        logic fault;
    } t_state;

    localparam t_state RESET_STATE = '{phase:RX_IDLE, free_slot:2'b11,
                                       default:'0};
    t_state state_q;
    t_state state_d;
    logic header_valid;
    logic [31:0] header_address;
    logic [31:0] complete_crc;
    logic ram_write_enable;

    `N2A_ASSERT_PARAM(g_gap_cycles,
        RX_GAP_CYCLES >= 2 && RX_GAP_CYCLES <= 16_777_215,
        "n2l_boot_dma_rx gap timeout must fit 24 cycles bits")

    n2l_boot_dma_write_check u_header_check (
        .role(state_q.role), .seq_num(state_q.seq_num),
        .generation(state_q.generation), .offset(state_q.offset),
        .length(state_q.length), .reserved(state_q.reserved),
        .firmware_len(firmware_len), .kernel_len(kernel_len), .dtb_len(dtb_len),
        .expected_role(expected_role), .expected_seq_num(expected_seq_num),
        .expected_seq_exhausted(expected_seq_exhausted),
        .expected_generation(expected_generation),
        .expected_offset(expected_offset),
        .valid(header_valid), .sdram_addr(header_address)
    );

    assign ram_write_enable = rx_valid && !state_q.fault &&
                              state_q.phase == RX_PAYLOAD && state_q.header_good &&
                              rx_errors == 16'b0;
    n2a_sdp_ram #(.DATA_WIDTH(8), .DEPTH(8192), .ADDR_WIDTH(13)) u_payload_ram (
        .clk_i(clk), .write_enable_i(ram_write_enable),
        .write_address_i({state_q.rx_slot, state_q.payload_count[11:0]}),
        .write_data_i(rx_byte), .read_address_i({read_slot, read_offset}),
        .read_data_o(read_byte)
    );

    assign complete_crc = {rx_byte, state_q.received_crc[23:0]};
    assign credits = state_q.fault ? 2'b0 :
                     ({1'b0, state_q.free_slot[0]} +
                      {1'b0, state_q.free_slot[1]});
    assign frame_valid = !state_q.fault && (state_q.pending != 2'b00);
    assign frame_slot = state_q.pending == 2'b10 ||
        (state_q.pending == 2'b11 &&
         state_q.slot_seq_num[1] < state_q.slot_seq_num[0]);
    assign frame_role = state_q.slot_role[frame_slot];
    assign frame_seq_num = state_q.slot_seq_num[frame_slot];
    assign frame_generation = state_q.slot_generation[frame_slot];
    assign frame_address = state_q.slot_address[frame_slot];
    assign frame_length = state_q.slot_length[frame_slot];
    assign accepted_valid = !state_q.fault && rx_errors == 16'b0 &&
                            state_q.phase == RX_CRC && rx_valid &&
                            state_q.crc_index == 2'd3 && state_q.header_good &&
                            complete_crc == ~state_q.crc_state;
    assign accepted_role = state_q.role;
    assign accepted_seq_num = state_q.seq_num;
    assign accepted_generation = state_q.generation;
    assign accepted_address = state_q.checked_address;
    assign accepted_length = state_q.length;
    assign frame_done = !state_q.fault && rx_errors == 16'b0 &&
                        state_q.phase == RX_CRC && state_q.crc_index == 2'd3 &&
                        rx_valid;
    assign reject_valid = state_q.reject_valid;
    assign reject_seq_num = state_q.reject_seq_num;
    assign fault = state_q.fault;

    always_comb begin
        state_d = state_q;
        if (state_q.reject_valid && reject_ready) state_d.reject_valid = 1'b0;
        if (done_valid) begin
            if (!state_q.pending[done_slot]) state_d.fault = 1'b1;
            else begin
                state_d.pending[done_slot] = 1'b0;
                state_d.free_slot[done_slot] = 1'b1;
            end
        end
        if (rx_errors != 16'b0) state_d.fault = 1'b1;
        if (state_q.phase != RX_IDLE && !rx_valid && !state_q.fault) begin
            if (state_q.gap_cycles >= 24'(RX_GAP_CYCLES - 1))
                state_d.fault = 1'b1;
            else state_d.gap_cycles = state_q.gap_cycles + 24'd1;
        end
        if (rx_valid) state_d.gap_cycles = 24'b0;

        if (!state_q.fault && !state_d.fault) begin
            case (state_q.phase)
                RX_IDLE: if (rx_valid) begin
                    if (rx_byte != 8'h57 || state_q.free_slot == 2'b00) begin
                        state_d.fault = 1'b1;
                    end else begin
                        state_d.rx_slot = !state_q.free_slot[0];
                        state_d.free_slot[state_d.rx_slot] = 1'b0;
                        state_d.phase = RX_HEADER;
                        state_d.header_index = 4'd1;
                        state_d.crc_state = n2l_boot_dma_pkg::crc32_byte(
                            32'hffffffff, rx_byte);
                        state_d.role = 2'b0;
                        state_d.role_high = 6'b0;
                        state_d.seq_num = 16'b0;
                        state_d.generation = 32'b0;
                        state_d.offset = 32'b0;
                        state_d.length = 16'b0;
                        state_d.reserved = 16'b0;
                    end
                end
                RX_HEADER: if (rx_valid) begin
                    state_d.crc_state = n2l_boot_dma_pkg::crc32_byte(
                        state_q.crc_state, rx_byte);
                    case (state_q.header_index)
                        4'd1: begin
                            state_d.role = rx_byte[1:0];
                            state_d.role_high = rx_byte[7:2];
                        end
                        4'd2, 4'd3:
                            state_d.seq_num[8*(int'(state_q.header_index)-2) +: 8] = rx_byte;
                        4'd4, 4'd5, 4'd6, 4'd7:
                            state_d.generation[8*(int'(state_q.header_index)-4) +: 8] = rx_byte;
                        4'd8, 4'd9, 4'd10, 4'd11:
                            state_d.offset[8*(int'(state_q.header_index)-8) +: 8] = rx_byte;
                        4'd12, 4'd13:
                            state_d.length[8*(int'(state_q.header_index)-12) +: 8] = rx_byte;
                        4'd14, 4'd15:
                            state_d.reserved[8*(int'(state_q.header_index)-14) +: 8] = rx_byte;
                        default: state_d.fault = 1'b1;
                    endcase
                    if (state_q.header_index == 4'd15)
                        state_d.phase = RX_CHECK_HEADER;
                    else state_d.header_index = state_q.header_index + 4'd1;
                end
                RX_CHECK_HEADER: begin
                    if (rx_valid || state_q.length == 16'b0 ||
                        state_q.length > 16'(n2l_boot_dma_pkg::CHUNK_BYTES))
                        state_d.fault = 1'b1;
                    else begin
                        state_d.header_good = header_valid &&
                                              state_q.role_high == 6'b0;
                        state_d.checked_address = header_address;
                        state_d.payload_count = 13'b0;
                        state_d.phase = RX_PAYLOAD;
                    end
                end
                RX_PAYLOAD: if (rx_valid) begin
                    state_d.crc_state = n2l_boot_dma_pkg::crc32_byte(
                        state_q.crc_state, rx_byte);
                    state_d.payload_count = state_q.payload_count + 13'd1;
                    if (state_q.payload_count + 13'd1 == 13'(state_q.length)) begin
                        state_d.phase = RX_CRC;
                        state_d.crc_index = 2'b0;
                        state_d.received_crc = 32'b0;
                    end
                end
                RX_CRC: if (rx_valid) begin
                    state_d.received_crc[8*int'(state_q.crc_index) +: 8] = rx_byte;
                    if (state_q.crc_index == 2'd3) begin
                        state_d.phase = RX_IDLE;
                        if (state_q.header_good && complete_crc == ~state_q.crc_state) begin
                            state_d.pending[state_q.rx_slot] = 1'b1;
                            state_d.slot_role[state_q.rx_slot] = state_q.role;
                            state_d.slot_seq_num[state_q.rx_slot] = state_q.seq_num;
                            state_d.slot_generation[state_q.rx_slot] = state_q.generation;
                            state_d.slot_address[state_q.rx_slot] = state_q.checked_address;
                            state_d.slot_length[state_q.rx_slot] = state_q.length;
                        end else begin
                            state_d.free_slot[state_q.rx_slot] = 1'b1;
                            if (state_d.reject_valid) state_d.fault = 1'b1;
                            else begin
                                state_d.reject_valid = 1'b1;
                                state_d.reject_seq_num = state_q.seq_num;
                            end
                        end
                    end else state_d.crc_index = state_q.crc_index + 2'd1;
                end
                default: state_d.fault = 1'b1;
            endcase
        end
    end

    `N2A_DFF_RST_VAL(state_q, state_d, clk, rst, RESET_STATE)
endmodule
