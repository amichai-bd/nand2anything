// Simulation-only harness for the ASIC chip top hack_chip (pad ring, IHP
// SRAM backends and pads as DV models): an external asynchronous program
// memory on the program pads, loaded from the staged smoke image (a builder
// runtime input named by bare file name), plus per-frame VGA statistics so
// Python checks the scan-replica picture without sampling every clock.
//
// Positions come from the chip's own pins: x counts clocks since the last
// hsync assertion (visible x is 144 clocks after it: 96 sync plus 48 back
// porch; the counter restarts on the clock after the first low one, hence
// the 143 below), the
// line counts hsync assertions since the last vsync assertion and the first
// visible line is 35 (2 sync plus 33 back porch) lines after it. Each frame's
// totals are published at the next vsync assertion, so a reader samples the
// previous complete frame.
module hack_chip_fixture (
    input  logic        clk_i,
    input  logic        rst_i,
    input  logic        ps2_clk_i,
    input  logic        ps2_data_i,
    input  logic        uart_rx_i,
    output logic        uart_tx_o,
    output logic [14:0] pc_o,
    output logic [15:0] frames_o,
    output logic [31:0] white_count_o,
    output logic [9:0]  first_white_x_o,
    output logic [9:0]  first_white_y_o,
    output logic [9:0]  last_white_x_o,
    output logic [9:0]  last_white_y_o,
    output logic [31:0] white_x_sum_o,
    output logic [31:0] white_y_sum_o
);
    localparam int unsigned X_OFFSET = 143;
    localparam int unsigned FIRST_VISIBLE_LINE = 35;

    logic [14:0] prog_addr;
    logic [15:0] prog_data;
    logic [15:0] program_memory [0:32767];
    logic        hs;
    logic        vs;
    logic        video;

    initial begin
        $readmemh("hack_smoke_rom.hex", program_memory);
    end

    // The external program memory answers combinationally, like an
    // asynchronous ROM on the board; the chip registers the word.
    assign prog_data = program_memory[prog_addr];
    assign pc_o = prog_addr;

    hack_chip u_chip (
        .clk_pad      (clk_i),
        .rst_pad      (rst_i),
        .ps2_clk_pad  (ps2_clk_i),
        .ps2_data_pad (ps2_data_i),
        .uart_rx_pad  (uart_rx_i),
        .uart_tx_pad  (uart_tx_o),
        .vga_hs_pad   (hs),
        .vga_vs_pad   (vs),
        .vga_video_pad(video),
        .prog_addr_pad(prog_addr),
        .prog_data_pad(prog_data)
    );

    // Running statistics of the frame in progress, cleared by rst_i.
    logic        hs_prev;
    logic        vs_prev;
    logic [10:0] since_hs;
    logic [9:0]  line;
    logic [31:0] white_count;
    logic [9:0]  first_x;
    logic [9:0]  first_y;
    logic [9:0]  last_x;
    logic [9:0]  last_y;
    logic [31:0] x_sum;
    logic [31:0] y_sum;
    logic [9:0]  pixel_x;
    logic [9:0]  pixel_y;

    assign pixel_x = 10'(since_hs - 11'(X_OFFSET));
    assign pixel_y = 10'(line - 10'(FIRST_VISIBLE_LINE));

    always_ff @(posedge clk_i) begin
        hs_prev <= hs;
        vs_prev <= vs;
        if (rst_i) begin
            hs_prev <= 1'b1;
            vs_prev <= 1'b1;
            since_hs <= '0;
            line <= '0;
            white_count <= '0;
            first_x <= '0;
            first_y <= '0;
            last_x <= '0;
            last_y <= '0;
            x_sum <= '0;
            y_sum <= '0;
            frames_o <= '0;
            white_count_o <= '0;
            first_white_x_o <= '0;
            first_white_y_o <= '0;
            last_white_x_o <= '0;
            last_white_y_o <= '0;
            white_x_sum_o <= '0;
            white_y_sum_o <= '0;
        end else if (vs_prev && !vs) begin
            frames_o <= frames_o + 16'd1;
            white_count_o <= white_count;
            first_white_x_o <= first_x;
            first_white_y_o <= first_y;
            last_white_x_o <= last_x;
            last_white_y_o <= last_y;
            white_x_sum_o <= x_sum;
            white_y_sum_o <= y_sum;
            line <= '0;
            since_hs <= since_hs + 11'd1;
            white_count <= '0;
            x_sum <= '0;
            y_sum <= '0;
        end else begin
            if (hs_prev && !hs) begin
                line <= line + 10'd1;
                since_hs <= '0;
            end else begin
                since_hs <= since_hs + 11'd1;
            end
            if (video) begin
                if (white_count == 32'd0) begin
                    first_x <= pixel_x;
                    first_y <= pixel_y;
                end
                last_x <= pixel_x;
                last_y <= pixel_y;
                white_count <= white_count + 32'd1;
                x_sum <= x_sum + 32'(pixel_x);
                y_sum <= y_sum + 32'(pixel_y);
            end
        end
    end
endmodule
