`include "src/common/rtl/macros.vh"

// Simulation-only wrapper for the system smoke: the product hack_computer
// with its ROM loaded from the staged smoke image (a builder runtime input
// named by bare file name). Every product port is passed through unchanged.
module hack_system_fixture (
    input  logic        clk_i,
    input  logic        rst_i,
    input  logic        ps2_clk_i,
    input  logic        ps2_data_i,
    input  logic        scan_inject_valid_i,
    input  logic [7:0]  scan_inject_byte_i,
    output logic        scan_inject_ready_o,
    input  logic        uart_rx_i,
    output logic        uart_tx_o,
    output logic [7:0]  vga_r_o,
    output logic [7:0]  vga_g_o,
    output logic [7:0]  vga_b_o,
    output logic        vga_hs_o,
    output logic        vga_vs_o,
    output logic        vga_blank_o,
    input  logic        dbg_stall_i,
    output logic        dbg_stalled_o,
    input  logic        dbg_write_i,
    input  logic [14:0] dbg_address_i,
    input  logic [15:0] dbg_write_data_i,
    output logic [15:0] dbg_read_data_o,
    input  logic        dbg_tx_valid_i,
    input  logic [7:0]  dbg_tx_byte_i,
    output logic        dbg_tx_ready_o,
    output logic [14:0] pc_o
);
    hack_computer #(
        .ROM_INIT_FILE("hack_smoke_rom.hex")
    ) u_computer (
        .clk_i           (clk_i),
        .rst_i           (rst_i),
        .ps2_clk_i       (ps2_clk_i),
        .ps2_data_i      (ps2_data_i),
        .scan_inject_valid_i(scan_inject_valid_i),
        .scan_inject_byte_i (scan_inject_byte_i),
        .scan_inject_ready_o(scan_inject_ready_o),
        .uart_rx_i       (uart_rx_i),
        .uart_tx_o       (uart_tx_o),
        .vga_r_o         (vga_r_o),
        .vga_g_o         (vga_g_o),
        .vga_b_o         (vga_b_o),
        .vga_hs_o        (vga_hs_o),
        .vga_vs_o        (vga_vs_o),
        .vga_blank_o     (vga_blank_o),
        .dbg_stall_i     (dbg_stall_i),
        .dbg_stalled_o   (dbg_stalled_o),
        .dbg_write_i     (dbg_write_i),
        .dbg_address_i   (dbg_address_i),
        .dbg_write_data_i(dbg_write_data_i),
        .dbg_read_data_o (dbg_read_data_o),
        .dbg_tx_valid_i  (dbg_tx_valid_i),
        .dbg_tx_byte_i   (dbg_tx_byte_i),
        .dbg_tx_ready_o  (dbg_tx_ready_o),
        .pc_o            (pc_o)
    );
endmodule
