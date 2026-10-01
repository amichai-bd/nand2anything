`include "src/common/rtl/macros.vh"

// Optional 4 KiB diagnostic read from backing SDRAM. The host never needs R
// for the verified-boot path. A read owns one 16-byte line at a time and
// streams a CRC32-protected response without an image-sized FPGA buffer.
module n2l_boot_dma_readback #(
    parameter int RX_GAP_CYCLES = 12_500_000,
    parameter int WAIT_CYCLES = 12_500_000
) (
    input  logic         clk,
    input  logic         rst,
    input  logic         start,
    input  logic         rx_valid,
    input  logic [7:0]   rx_byte,
    input  logic [15:0]  rx_errors,
    input  logic         link_fault,
    input  logic         manifest_valid,
    input  logic [31:0]  generation,
    input  logic [31:0]  firmware_len,
    input  logic [31:0]  kernel_len,
    input  logic [31:0]  dtb_len,
    input  logic [1:0]   credits,
    input  logic         writes_drained,
    input  logic         earlier_replies_drained,
    input  logic         sdram_idle,
    input  logic         uart_rx_idle,
    output logic         req_valid,
    output logic [25:0]  req_address,
    input  logic         req_ready,
    input  logic         resp_valid,
    input  logic [127:0] resp_data,
    output logic         tx_valid,
    output logic [7:0]   tx_byte,
    input  logic         tx_ready,
    input  logic         tx_drained,
    output logic         ready,
    output logic         rx_done,
    output logic         busy,
    output logic         fault
);
    typedef enum logic [2:0] {
        RD_IDLE, RD_RECEIVE, RD_DRAIN, RD_READ_REQ, RD_READ_WAIT,
        RD_SEND, RD_TX_DRAIN, RD_FAULT
    } t_phase;
    typedef struct packed {
        t_phase phase;
        logic [4:0] rx_index;
        logic [12:0] tx_index;
        logic [31:0] age;
        logic [31:0] rx_crc;
        logic [31:0] received_crc;
        logic [31:0] tx_crc;
        logic [31:0] request_generation;
        logic [1:0] role;
        logic role_reserved;
        logic [31:0] offset;
        logic [15:0] length;
        logic [127:0] line;
    } t_state;
    t_state state_q, state_d;
    logic [31:0] role_length;
    logic [31:0] role_base;
    logic [31:0] read_offset;
    logic [31:0] complete_crc;
    logic [31:0] response_crc;
    logic [31:0] last_index;
    logic request_valid;

    `N2A_ASSERT_PARAM(g_read_rx_gap, RX_GAP_CYCLES >= 64 &&
                      RX_GAP_CYCLES <= 16_777_215,
                      "readback RX gap must exceed one 2 Mbaud byte")
    `N2A_ASSERT_PARAM(g_read_wait, WAIT_CYCLES >= 2 &&
                      WAIT_CYCLES <= 16_777_215,
                      "readback wait must fit bounded counter")

    always_comb begin
        role_base = 32'b0;
        role_length = 32'b0;
        case (state_q.role)
            2'd0: begin role_base = 32'h00200000; role_length = firmware_len; end
            2'd1: begin role_base = 32'h00400000; role_length = kernel_len; end
            2'd2: begin role_base = 32'h03ff0000; role_length = dtb_len; end
            default: begin end
        endcase
    end

    assign read_offset = state_q.offset +
                         (state_q.tx_index >= 13'd12 ?
                          32'(state_q.tx_index - 13'd12) : 32'b0);
    assign req_address = 26'((role_base + (read_offset & 32'hfffffff0)));
    assign req_valid = state_q.phase == RD_READ_REQ && !fault;
    assign complete_crc = {rx_byte, state_q.received_crc[23:0]};
    assign response_crc = ~state_q.tx_crc;
    assign last_index = 32'd15 + 32'(state_q.length);
    assign request_valid = manifest_valid && generation != 32'b0 &&
                           state_q.request_generation == generation &&
                           state_q.role < 2'd3 &&
                           state_q.length != 16'b0 &&
                           state_q.length <= 16'd4096 &&
                           state_q.offset <= role_length &&
                           32'(state_q.length) <= role_length - state_q.offset;
    assign ready = !rst && state_q.phase == RD_IDLE && !fault;
    assign busy = state_q.phase != RD_IDLE;
    assign fault = state_q.phase == RD_FAULT || rx_errors != 16'b0 || link_fault;
    assign rx_done = state_q.phase == RD_RECEIVE &&
                     state_q.rx_index == 5'd15 && rx_valid && !fault;
    assign tx_valid = state_q.phase == RD_SEND && !fault;

    always_comb begin
        tx_byte = 8'b0;
        if (state_q.tx_index == 13'b0) tx_byte = 8'h72;
        else if (state_q.tx_index <= 13'd4)
            tx_byte = state_q.request_generation[
                8*(int'(state_q.tx_index)-1) +: 8];
        else if (state_q.tx_index == 13'd5) tx_byte = {6'b0, state_q.role};
        else if (state_q.tx_index <= 13'd9)
            tx_byte = state_q.offset[8*(int'(state_q.tx_index)-6) +: 8];
        else if (state_q.tx_index <= 13'd11)
            tx_byte = state_q.length[8*(int'(state_q.tx_index)-10) +: 8];
        else if (32'(state_q.tx_index) < 32'd12 + 32'(state_q.length))
            tx_byte = state_q.line[8*int'(read_offset[3:0]) +: 8];
        else tx_byte = response_crc[
            8*(int'(state_q.tx_index)-12-int'(state_q.length)) +: 8];
    end

    always_comb begin
        state_d = state_q;
        if (rx_errors != 16'b0 || link_fault || (start && !ready))
            state_d.phase = RD_FAULT;
        else if (!fault) begin
            case (state_q.phase)
                RD_IDLE: begin
                    if (rx_valid) state_d.phase = RD_FAULT;
                    else if (start) begin
                        state_d.phase = RD_RECEIVE;
                        state_d.rx_index = 5'd1;
                        state_d.age = 32'b0;
                        state_d.rx_crc = n2l_boot_dma_pkg::crc32_byte(
                            32'hffffffff, 8'h52);
                        state_d.received_crc = 32'b0;
                        state_d.request_generation = 32'b0;
                        state_d.role = 2'b0;
                        state_d.role_reserved = 1'b0;
                        state_d.offset = 32'b0;
                        state_d.length = 16'b0;
                    end
                end
                RD_RECEIVE: begin
                    if (!manifest_valid) state_d.phase = RD_FAULT;
                    else if (!rx_valid) begin
                        if (state_q.age >= 32'(RX_GAP_CYCLES - 1))
                            state_d.phase = RD_FAULT;
                        else state_d.age = state_q.age + 32'd1;
                    end else begin
                        state_d.age = 32'b0;
                        if (state_q.rx_index <= 5'd4)
                            state_d.request_generation[
                                8*(int'(state_q.rx_index)-1) +: 8] = rx_byte;
                        else if (state_q.rx_index == 5'd5) begin
                            state_d.role = rx_byte[1:0];
                            state_d.role_reserved = |rx_byte[7:2];
                        end
                        else if (state_q.rx_index <= 5'd9)
                            state_d.offset[
                                8*(int'(state_q.rx_index)-6) +: 8] = rx_byte;
                        else if (state_q.rx_index <= 5'd11)
                            state_d.length[
                                8*(int'(state_q.rx_index)-10) +: 8] = rx_byte;
                        if (state_q.rx_index <= 5'd11)
                            state_d.rx_crc = n2l_boot_dma_pkg::crc32_byte(
                                state_q.rx_crc, rx_byte);
                        else state_d.received_crc[
                            8*(int'(state_q.rx_index)-12) +: 8] = rx_byte;
                        if (state_q.rx_index == 5'd15) begin
                            if (complete_crc != ~state_q.rx_crc ||
                                !request_valid || state_q.role_reserved)
                                state_d.phase = RD_FAULT;
                            else state_d.phase = RD_DRAIN;
                        end else state_d.rx_index = state_q.rx_index + 5'd1;
                    end
                end
                RD_DRAIN: begin
                    if (rx_valid || !request_valid) state_d.phase = RD_FAULT;
                    else if (credits == 2'd2 && writes_drained &&
                             earlier_replies_drained && sdram_idle &&
                             uart_rx_idle) begin
                        state_d.phase = RD_READ_REQ;
                        state_d.tx_index = 13'b0;
                        state_d.tx_crc = 32'hffffffff;
                        state_d.age = 32'b0;
                    end else if (state_q.age >= 32'(WAIT_CYCLES - 1))
                        state_d.phase = RD_FAULT;
                    else state_d.age = state_q.age + 32'd1;
                end
                RD_READ_REQ: begin
                    if (rx_valid || !request_valid) state_d.phase = RD_FAULT;
                    else if (req_ready) begin
                        state_d.phase = RD_READ_WAIT;
                        state_d.age = 32'b0;
                    end else if (state_q.age >= 32'(WAIT_CYCLES - 1))
                        state_d.phase = RD_FAULT;
                    else state_d.age = state_q.age + 32'd1;
                end
                RD_READ_WAIT: begin
                    if (rx_valid || !request_valid) state_d.phase = RD_FAULT;
                    else if (resp_valid) begin
                        state_d.line = resp_data;
                        state_d.phase = RD_SEND;
                        state_d.age = 32'b0;
                    end else if (state_q.age >= 32'(WAIT_CYCLES - 1))
                        state_d.phase = RD_FAULT;
                    else state_d.age = state_q.age + 32'd1;
                end
                RD_SEND: begin
                    if (rx_valid || !request_valid) state_d.phase = RD_FAULT;
                    else if (tx_ready) begin
                        state_d.age = 32'b0;
                        if (32'(state_q.tx_index) <
                            32'd12 + 32'(state_q.length))
                            state_d.tx_crc = n2l_boot_dma_pkg::crc32_byte(
                                state_q.tx_crc, tx_byte);
                        if (32'(state_q.tx_index) == last_index)
                            state_d.phase = RD_TX_DRAIN;
                        else begin
                            state_d.tx_index = state_q.tx_index + 13'd1;
                            if (state_q.tx_index >= 13'd12 &&
                                32'(state_q.tx_index) <
                                32'd11 + 32'(state_q.length) &&
                                (read_offset[3:0] == 4'hf))
                                state_d.phase = RD_READ_REQ;
                        end
                    end else if (state_q.age >= 32'(WAIT_CYCLES - 1))
                        state_d.phase = RD_FAULT;
                    else state_d.age = state_q.age + 32'd1;
                end
                RD_TX_DRAIN: begin
                    if (rx_valid || !request_valid) state_d.phase = RD_FAULT;
                    else if (tx_drained) state_d.phase = RD_IDLE;
                    else if (state_q.age >= 32'(WAIT_CYCLES - 1))
                        state_d.phase = RD_FAULT;
                    else state_d.age = state_q.age + 32'd1;
                end
                default: state_d.phase = RD_FAULT;
            endcase
        end
    end

    `N2A_DFF_RST(state_q, state_d, clk, rst)
endmodule
