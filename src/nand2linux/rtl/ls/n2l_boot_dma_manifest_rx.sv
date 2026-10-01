`include "src/common/rtl/macros.vh"

// Fixed 86-byte M frame. The dispatcher consumes the opcode and pulses start;
// this block receives bytes 1..85, then emits one CRC-gated manifest event.
module n2l_boot_dma_manifest_rx #(
    parameter int RX_GAP_CYCLES = 12_500_000
) (
    input  logic         clk,
    input  logic         rst,
    input  logic         start,
    input  logic         rx_valid,
    input  logic [7:0]   rx_byte,
    input  logic [15:0]  rx_errors,
    output logic         ready,
    output logic         manifest_valid,
    output logic         manifest_rejected,
    output logic         done,
    output logic [31:0]  firmware_addr,
    output logic [31:0]  firmware_len,
    output logic [127:0] firmware_crc,
    output logic [31:0]  kernel_addr,
    output logic [31:0]  kernel_len,
    output logic [127:0] kernel_crc,
    output logic [31:0]  dtb_addr,
    output logic [31:0]  dtb_len,
    output logic [127:0] dtb_crc,
    output logic [31:0]  entry_addr,
    output logic [31:0]  dtb_ptr,
    output logic         fault
);
    typedef struct packed {
        logic         receiving;
        logic [6:0]   index;
        logic [23:0]  gap_cycles;
        logic [31:0]  crc_state;
        logic [31:0]  received_crc;
        logic [7:0]   version;
        logic [31:0]  firmware_addr;
        logic [31:0]  firmware_len;
        logic [127:0] firmware_crc;
        logic [31:0]  kernel_addr;
        logic [31:0]  kernel_len;
        logic [127:0] kernel_crc;
        logic [31:0]  dtb_addr;
        logic [31:0]  dtb_len;
        logic [127:0] dtb_crc;
        logic [31:0]  entry_addr;
        logic [31:0]  dtb_ptr;
        logic         fault;
    } t_state;

    t_state state_q, state_d;
    logic last_byte;
    logic frame_good;
    logic [31:0] complete_crc;

    `N2A_ASSERT_PARAM(g_manifest_gap,
        RX_GAP_CYCLES >= 2 && RX_GAP_CYCLES <= 16_777_215,
        "boot manifest gap timeout must fit 24 bits")

    assign ready = !rst && !state_q.receiving && !state_q.fault &&
                   rx_errors == 16'b0;
    assign fault = state_q.fault || rx_errors != 16'b0;
    assign complete_crc = {rx_byte, state_q.received_crc[23:0]};
    assign last_byte = state_q.receiving && state_q.index == 7'd85 &&
                       rx_valid && !start && !fault;
    assign frame_good = state_q.version == 8'd1 &&
                        complete_crc == ~state_q.crc_state;
    assign manifest_valid = last_byte && frame_good;
    assign manifest_rejected = last_byte && !frame_good;
    assign done = last_byte;
    assign firmware_addr = state_q.firmware_addr;
    assign firmware_len = state_q.firmware_len;
    assign firmware_crc = state_q.firmware_crc;
    assign kernel_addr = state_q.kernel_addr;
    assign kernel_len = state_q.kernel_len;
    assign kernel_crc = state_q.kernel_crc;
    assign dtb_addr = state_q.dtb_addr;
    assign dtb_len = state_q.dtb_len;
    assign dtb_crc = state_q.dtb_crc;
    assign entry_addr = state_q.entry_addr;
    assign dtb_ptr = state_q.dtb_ptr;

    always_comb begin
        state_d = state_q;
        if (rx_errors != 16'b0 ||
            (start && (!ready || rx_valid)) ||
            (rx_valid && !state_q.receiving && !start))
            state_d.fault = 1'b1;
        if (start && ready && !rx_valid) begin
            state_d = '0;
            state_d.receiving = 1'b1;
            state_d.index = 7'd1;
            state_d.crc_state = n2l_boot_dma_pkg::crc32_byte(
                32'hffffffff, 8'h4d);
        end else if (state_q.receiving && !state_d.fault) begin
            if (!rx_valid) begin
                if (state_q.gap_cycles >= 24'(RX_GAP_CYCLES - 1))
                    state_d.fault = 1'b1;
                else state_d.gap_cycles = state_q.gap_cycles + 24'd1;
            end else begin
                state_d.gap_cycles = 24'b0;
                if (state_q.index <= 7'd81)
                    state_d.crc_state = n2l_boot_dma_pkg::crc32_byte(
                        state_q.crc_state, rx_byte);
                case (state_q.index)
                    7'd1: state_d.version = rx_byte;
                    7'd2, 7'd3, 7'd4, 7'd5:
                        state_d.firmware_addr[8*(int'(state_q.index)-2) +: 8] = rx_byte;
                    7'd6, 7'd7, 7'd8, 7'd9:
                        state_d.firmware_len[8*(int'(state_q.index)-6) +: 8] = rx_byte;
                    7'd10, 7'd11, 7'd12, 7'd13, 7'd14, 7'd15, 7'd16, 7'd17,
                    7'd18, 7'd19, 7'd20, 7'd21, 7'd22, 7'd23, 7'd24, 7'd25:
                        state_d.firmware_crc[8*(int'(state_q.index)-10) +: 8] = rx_byte;
                    7'd26, 7'd27, 7'd28, 7'd29:
                        state_d.kernel_addr[8*(int'(state_q.index)-26) +: 8] = rx_byte;
                    7'd30, 7'd31, 7'd32, 7'd33:
                        state_d.kernel_len[8*(int'(state_q.index)-30) +: 8] = rx_byte;
                    7'd34, 7'd35, 7'd36, 7'd37, 7'd38, 7'd39, 7'd40, 7'd41,
                    7'd42, 7'd43, 7'd44, 7'd45, 7'd46, 7'd47, 7'd48, 7'd49:
                        state_d.kernel_crc[8*(int'(state_q.index)-34) +: 8] = rx_byte;
                    7'd50, 7'd51, 7'd52, 7'd53:
                        state_d.dtb_addr[8*(int'(state_q.index)-50) +: 8] = rx_byte;
                    7'd54, 7'd55, 7'd56, 7'd57:
                        state_d.dtb_len[8*(int'(state_q.index)-54) +: 8] = rx_byte;
                    7'd58, 7'd59, 7'd60, 7'd61, 7'd62, 7'd63, 7'd64, 7'd65,
                    7'd66, 7'd67, 7'd68, 7'd69, 7'd70, 7'd71, 7'd72, 7'd73:
                        state_d.dtb_crc[8*(int'(state_q.index)-58) +: 8] = rx_byte;
                    7'd74, 7'd75, 7'd76, 7'd77:
                        state_d.entry_addr[8*(int'(state_q.index)-74) +: 8] = rx_byte;
                    7'd78, 7'd79, 7'd80, 7'd81:
                        state_d.dtb_ptr[8*(int'(state_q.index)-78) +: 8] = rx_byte;
                    7'd82, 7'd83, 7'd84, 7'd85:
                        state_d.received_crc[8*(int'(state_q.index)-82) +: 8] = rx_byte;
                    default: state_d.fault = 1'b1;
                endcase
                if (state_q.index == 7'd85) state_d.receiving = 1'b0;
                else state_d.index = state_q.index + 7'd1;
            end
        end
    end

    `N2A_DFF_RST(state_q, state_d, clk, rst)
endmodule
