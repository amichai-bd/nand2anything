`ifndef SYNTHESIS
// Cycle-level x16 SDRAM device for performance simulation of the real
// n2d_sdram_controller. It mirrors the controller pin-contract test: commands
// are decoded on the controller clock edge, a READ issued on edge N is
// sampled by the controller on edge N+2 (CAS two), WRITE applies DQM byte
// masks, and each bank tracks one open row. The flat 16-bit word index is
// {bank, row, column}, which equals byte address [25:1] in the controller map.
// A preload port fills memory only while the controller is held in reset.
module n2d_sdram_device_model (
    input  logic          clk_i,
    input  logic [12:0]   address_i,
    input  logic [1:0]    bank_i,
    input  logic          ras_n_i,
    input  logic          cas_n_i,
    input  logic          we_n_i,
    input  logic [1:0]    dqm_i,
    input  logic [15:0]   dq_i,
    input  logic          dq_oe_i,
    output logic [15:0]   dq_o,
    input  logic          preload_valid_i,
    input  logic [25:0]   preload_address_i,
    input  logic [2047:0] preload_data_i,
    input  logic [255:0]  preload_byte_enable_i
);
    localparam logic [15:0] POISON = 16'hBAD0;
    logic [15:0] memory [0:(1 << 25) - 1];
    // Two-state device state starts at zero; DQ is gated by read_out_q.
    bit [12:0] open_row_q [0:3];
    bit [3:0]  open_q;
    bit        read_due_q, read_out_q;
    bit [15:0] read_data_q, dq_q;
    logic [24:0] word;
    logic        active, read, write, precharge, refresh, mode;

    assign active    = !ras_n_i &&  cas_n_i &&  we_n_i;
    assign read      =  ras_n_i && !cas_n_i &&  we_n_i;
    assign write     =  ras_n_i && !cas_n_i && !we_n_i;
    assign precharge = !ras_n_i &&  cas_n_i && !we_n_i;
    assign refresh   = !ras_n_i && !cas_n_i &&  we_n_i;
    assign mode      = !ras_n_i && !cas_n_i && !we_n_i;
    assign word = {bank_i, open_row_q[bank_i], address_i[9:0]};
    assign dq_o = read_out_q ? dq_q : POISON;

    always_ff @(posedge clk_i) begin
        // Two-stage CAS pipeline: data for a READ on edge N is driven after
        // edge N+1 and therefore sampled by the controller on edge N+2.
        read_due_q <= read;
        read_data_q <= read ? memory[word] : POISON;
        read_out_q <= read_due_q;
        dq_q <= read_data_q;
        if (preload_valid_i) begin
            for (int lane = 0; lane < 256; lane++) begin
                if (preload_byte_enable_i[lane]) begin
                    if (lane[0] ^ preload_address_i[0])
                        memory[25'((preload_address_i + 26'(lane)) >> 1)][15:8] <= preload_data_i[lane*8 +: 8];
                    else
                        memory[25'((preload_address_i + 26'(lane)) >> 1)][7:0] <= preload_data_i[lane*8 +: 8];
                end
            end
        end
        if (active) begin
            assert (!open_q[bank_i]) else $fatal(1, "SDRAM ACTIVE to an open bank");
            open_row_q[bank_i] <= address_i;
            open_q[bank_i] <= 1'b1;
        end
        if (read || write)
            assert (open_q[bank_i]) else $fatal(1, "SDRAM column command without an open row");
        if (write) begin
            assert (dq_oe_i) else $fatal(1, "SDRAM WRITE without DQ drive");
            if (!dqm_i[0]) memory[word][7:0] <= dq_i[7:0];
            if (!dqm_i[1]) memory[word][15:8] <= dq_i[15:8];
        end
        if (precharge) begin
            assert (address_i[10]) else $fatal(1, "SDRAM precharge must close all banks");
            open_q <= '0;
        end
        if (refresh)
            assert (open_q == '0) else $fatal(1, "SDRAM REFRESH with an open row");
        if (mode)
            assert (address_i == 13'h020 && bank_i == 2'b00)
                else $fatal(1, "SDRAM mode register is not burst-one CAS-two");
    end
endmodule
`endif
