`include "src/common/rtl/macros.vh"

// Simulation-only wrapper for Tetris on the product hack_computer: the ROM
// is the staged Tetris image (a builder runtime input named by bare file
// name) and a frame grabber records selected VGA frames to files, so Python
// checks whole frames without sampling pixel clocks.
//
// Capture protocol: a rising edge of capture_i arms the grabber; at the next
// vsync assertion it opens hack_frame_<n>.pbm (n counts captures from 0) in
// the simulation working directory and writes the following complete
// 640x480 visible frame as a plain PBM (P1: one '0'/'1' character per
// pixel, 1 = black, 640 characters per row). At the frame's end the file is
// closed, capture_done_o rises and capture_count_o increments;
// capture_done_o falls when the next capture is armed. Pixels are taken
// from the product's own vga_* outputs in raster order (every non-blank
// clock between two vsync assertions).
module hack_tetris_fixture (
    input  logic        clk_i,
    input  logic        rst_i,
    input  logic        ps2_clk_i,
    input  logic        ps2_data_i,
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
    output logic [14:0] pc_o,
    input  logic        capture_i,
    output logic        capture_done_o,
    output logic [7:0]  capture_count_o
);
    localparam int unsigned VISIBLE_WIDTH = 640;
    logic unused_scan_inject_ready;

    hack_computer #(
        .ROM_INIT_FILE("hack_tetris_rom.hex")
    ) u_computer (
        .clk_i           (clk_i),
        .rst_i           (rst_i),
        .ps2_clk_i       (ps2_clk_i),
        .ps2_data_i      (ps2_data_i),
        .scan_inject_valid_i(1'b0),        // keys arrive on the PS/2 pins only
        .scan_inject_byte_i (8'h00),
        .scan_inject_ready_o(unused_scan_inject_ready),
        .uart_rx_i       (1'b1),           // debug bridge idle: Tetris needs no host commands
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

    // Frame grabber state. Sixteen pixels are gathered into a shift register
    // and written with one %b, so a frame costs 19200 writes, not 307200.
    logic        vs_q;
    logic        capture_q;
    logic        armed_q;
    logic        active_q;
    logic        header_pending_q;
    logic        done_q;
    logic [7:0]  count_q;
    logic [15:0] shift_q;
    logic [3:0]  gathered_q;
    logic [9:0]  x_q;
    int          fd_q;
    logic        white;
    logic        vs_fall;
    logic        black_bit;
    logic [15:0] shift_d;

    assign white = !vga_blank_o && vga_r_o == 8'hFF;
    assign vs_fall = vs_q && !vga_vs_o;
    assign black_bit = !white;
    assign shift_d = {shift_q[14:0], black_bit};

    always_ff @(posedge clk_i) begin
        vs_q <= vga_vs_o;
        capture_q <= capture_i;
        if (rst_i) begin
            armed_q <= 1'b0;
            active_q <= 1'b0;
            header_pending_q <= 1'b0;
            done_q <= 1'b0;
            count_q <= 8'd0;
            shift_q <= 16'd0;
            gathered_q <= 4'd0;
            x_q <= 10'd0;
            fd_q <= 0;
        end else begin
            if (capture_i && !capture_q) begin
                armed_q <= 1'b1;
                done_q <= 1'b0;
            end
            if (vs_fall) begin
                if (active_q) begin
                    $fclose(fd_q);
                    active_q <= 1'b0;
                    done_q <= 1'b1;
                    count_q <= count_q + 8'd1;
                end
                if (armed_q) begin
                    fd_q <= $fopen($sformatf("hack_frame_%0d.pbm",
                                             count_q + (active_q ? 8'd1 : 8'd0)), "w");
                    active_q <= 1'b1;
                    header_pending_q <= 1'b1;
                    armed_q <= 1'b0;
                    gathered_q <= 4'd0;
                    x_q <= 10'd0;
                end
            end else if (active_q && !vga_blank_o) begin
                if (header_pending_q) begin
                    $fwrite(fd_q, "P1\n%0d 480\n", VISIBLE_WIDTH);
                    header_pending_q <= 1'b0;
                end
                shift_q <= shift_d;
                gathered_q <= gathered_q + 4'd1;
                if (gathered_q == 4'd15) begin
                    $fwrite(fd_q, "%b", shift_d);
                end
                if (x_q == 10'(VISIBLE_WIDTH - 1)) begin
                    $fwrite(fd_q, "\n");
                    x_q <= 10'd0;
                end else begin
                    x_q <= x_q + 10'd1;
                end
            end
        end
    end

    assign capture_done_o = done_q;
    assign capture_count_o = count_q;

    `N2A_ASSERT(rgb_channels_equal, clk_i, rst_i, vga_r_o == vga_g_o && vga_g_o == vga_b_o)
    `N2A_ASSERT(pixel_is_black_or_white, clk_i, rst_i, vga_r_o == 8'h00 || vga_r_o == 8'hFF)
endmodule
