// Full streaming through the actual bus/VGA arbitration and RAM, with core writes.
module n2l_hostbridge_contention_fixture #(
    parameter int TOKEN_TIMEOUT_CYCLES = 200000,
    parameter bit PACED = 1'b0            // 1: the board's character pacing at bit_clks = 2 (20 clocks per byte)
) (
    input  logic        clk_i,
    input  logic        reset_i,
    input  logic        tx_hold_i,
    input  logic        mem_error_i,
    // Host -> board wire bytes (what the PHY receives)
    input  logic        wire_rx_valid_i,
    input  logic [7:0]  wire_rx_byte_i,
    // Board -> host wire bytes (what the PHY transmits)
    output logic        wire_tx_valid_o,
    output logic [7:0]  wire_tx_byte_o,
    // The 16550's byte sides
    input  logic        con_tx_valid_i,
    input  logic [7:0]  con_tx_byte_i,
    output logic        con_rx_valid_o,
    output logic [7:0]  con_rx_byte_o,
    // vga_text image preload (word index into the 4 KiB window)
    input  logic        mem_wr_valid_i,
    input  logic [9:0]  mem_wr_index_i,
    input  logic [31:0] mem_wr_data_i,
    // Observation
    output logic        owned_o,
    output logic [31:0] token_o,
    output logic [15:0] con_tx_dropped_o,
    output logic [15:0] con_rx_dropped_o,
    output logic [23:0] char_clks_o,
    output logic [7:0]  host_status_o,
    output logic        pkt_rx_flush_o,
    output logic        host_ready_o,
    output logic        host_valid_o,
    output logic [31:0] host_address_o,
    output logic        mailbox_irq_o
);
    logic unused_628_con_tx_ready_0;
    logic unused_628_project_idle_1;

    import n2l_pkg::*;

    localparam logic [31:0] WINDOW_BASE = N2L_N2L_VGA_TEXT_BASE_ADDR;

    logic        pkt_rx_valid, pkt_rx_flush;
    logic bulk_rx_valid, bulk_rx_abort, bulk_rx_fault, bulk_rx_admit, bulk_rx_cancel;
    logic [7:0] bulk_rx_byte;
    logic [7:0]  pkt_rx_bytes [0:15];
    logic        pkt_tx_busy, pkt_tx_valid, pkt_tx_ready, mux_tx_ready;
    logic [7:0]  pkt_tx_byte;
    t_host_mem_req  host_req;
    t_host_mem_resp host_resp;

    n2l_uart_mux #(.FAST (!PACED), .BULK_TIMEOUT_CYCLES(8192)) u_mux (
        .clk (clk_i), .rst (reset_i), .bit_clks (PACED ? 20'd2 : 20'd0), .escape_i (owned_o),
        .con_tx_ready(unused_628_con_tx_ready_0),
        .con_tx_valid (con_tx_valid_i), .con_tx_byte (con_tx_byte_i),
        .con_rx_valid (con_rx_valid_o), .con_rx_byte (con_rx_byte_o),
        .phy_tx_valid (wire_tx_valid_o), .phy_tx_byte (wire_tx_byte_o),
        .phy_tx_ready(1'b1), .project_idle(unused_628_project_idle_1),
        .phy_rx_valid (wire_rx_valid_i), .phy_rx_byte (wire_rx_byte_i),
        .pkt_rx_valid (pkt_rx_valid), .bulk_rx_valid(bulk_rx_valid), .bulk_rx_byte(bulk_rx_byte), .bulk_rx_abort(bulk_rx_abort), .bulk_rx_fault(bulk_rx_fault), .bulk_rx_admit(bulk_rx_admit), .bulk_rx_cancel(bulk_rx_cancel), .pkt_rx_bytes (pkt_rx_bytes), .pkt_rx_flush (pkt_rx_flush),
        .pkt_tx_busy (pkt_tx_busy), .pkt_tx_valid (pkt_tx_valid && !tx_hold_i), .pkt_tx_byte (pkt_tx_byte), .pkt_tx_ready (mux_tx_ready),
        .con_tx_dropped (con_tx_dropped_o), .con_rx_dropped (con_rx_dropped_o), .char_clks (char_clks_o));

    assign pkt_tx_ready = mux_tx_ready && !tx_hold_i;

    n2l_hostbridge #(
        .TOKEN_TIMEOUT_CYCLES (TOKEN_TIMEOUT_CYCLES)
    ) u_bridge (
        .clk (clk_i), .rst (reset_i),
        .pkt_rx_valid (pkt_rx_valid), .bulk_rx_valid(bulk_rx_valid), .bulk_rx_byte(bulk_rx_byte), .bulk_rx_abort(bulk_rx_abort), .bulk_rx_fault(bulk_rx_fault), .bulk_rx_admit(bulk_rx_admit), .bulk_rx_cancel(bulk_rx_cancel), .pkt_rx_bytes (pkt_rx_bytes),
        .pkt_tx_busy (pkt_tx_busy), .pkt_tx_valid (pkt_tx_valid), .pkt_tx_byte (pkt_tx_byte), .pkt_tx_ready (pkt_tx_ready),
        .host_req (host_req), .host_req_ready (host_ready_o), .host_resp (host_resp),
        .owned (owned_o), .token (token_o));

    assign pkt_rx_flush_o = pkt_rx_flush;

    logic [31:0] host_read_data;
    logic [7:0] host_status;
    logic unused_outputs;
    logic [132:0] bus_observation;
    // The shared fixture's read byte-enable output is not observed here
    logic [3:0] unused_read_byte_en;
    assign host_resp = '{status: host_status, rd_data: host_read_data};
    assign host_status_o = host_status;
    assign host_valid_o = host_req.cmd != MEM_CMD_NONE;
    assign host_address_o = host_req.address;
    assign mailbox_irq_o = 1'b0;
    assign unused_outputs = ^{bus_observation, mem_error_i};
    n2l_vga_bus_fixture u_memory (
        .clk(clk_i), .rst(reset_i), .valid(mem_wr_valid_i), .advance(1'b1), .signed_read(1'b0),
        .command(MEM_CMD_WRITE), .address(WINDOW_BASE + {20'd0, mem_wr_index_i, 2'b00}),
        .write_data(mem_wr_data_i), .lookup_address(WINDOW_BASE), .byte_enable(4'hf),
        .host_command(host_req.cmd), .host_address(host_req.address),
        .host_data(host_req.wr_data), .host_mask(host_req.byte_en),
        .host_ready(host_ready_o), .host_status(host_status), .host_read_data(host_read_data),
        .fetch_fault(bus_observation[0]), .data_fault(bus_observation[1]),
        .response_valid(bus_observation[2]), .response_error(bus_observation[3]),
        .read_data(bus_observation[35:4]), .host_inflight(bus_observation[36]),
        .vga_read(bus_observation[37]), .vga_write(bus_observation[38]),
        .vga_word_index(bus_observation[70:39]), .vga_write_data(bus_observation[102:71]),
        .vga_lanes(bus_observation[106:103]), .other_core_select(bus_observation[112:107]),
        .other_host_select(bus_observation[118:113]), .hsync(bus_observation[119]),
        .vsync(bus_observation[120]), .red(bus_observation[124:121]),
        .green(bus_observation[128:125]), .blue(bus_observation[132:129]),
        .ram_read_byte_en_Q103H(unused_read_byte_en)
    );
endmodule
