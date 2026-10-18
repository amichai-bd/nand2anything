// Pin-level boot UART and backing-SDRAM composition without the board PLL.
// This copies the product top's reset and owner wiring at a driven 12.5 MHz
// (the timebase unit, CLK_SCALE = 1), or at 25 MHz (the DE2-115: EXACT_2M_QUARTERS = 50,
// CLK_SCALE = 2, SDRAM refresh 160/195).
module n2l_boot_dma_pin_fixture #(
    parameter int EXACT_2M_QUARTERS = 25,
    parameter int CLK_SCALE = 1,
    parameter bit FAST_MEMORY = 1'b0
) (
    input  logic         clk,
    input  logic         rst,
    // Test-only assertion at the supervisor's safe functional-reset boundary.
    // The real SoC supplies this only after draining CPU memory traffic.
    input  logic         warm_rst,
    input  logic         serial_rx,
    output logic         serial_tx,
    input  logic         device_drive,
    input  logic [31:0]  device_data,
    output logic         high_rate,
    output logic         handoff_fault,
    output logic         engine_fault,
    output logic         boot_rx_valid,
    output logic         mux_fault,
    output logic         cpu_run,
    output logic         record_valid,
    output logic [31:0]  record_generation,
    output logic [31:0]  record_entry,
    output logic [31:0]  record_dtb,
    output logic [31:0]  line_writes,
    output logic [31:0]  line_reads,
    output logic [31:0]  wait_cycles,
    // Passive credit-pressure measurements for the serial-pin DV.
    output logic [31:0]  credit_zero_cycles,
    output logic [31:0]  credit_zero_rx_bytes,
    output logic [15:0]  rx_frame_errors,
    output logic         sdram_idle,
    output logic         initialized,
    output logic [31:0]  refresh_count,
    output logic [12:0]  dram_addr,
    output logic [1:0]   dram_bank,
    output logic         dram_ras_n,
    output logic         dram_cas_n,
    output logic         dram_we_n,
    output logic         dram_cke,
    output logic         dram_cs_n,
    output logic         dram_clk,

    output logic [3:0]   dram_dqm,
    output logic [31:0]  dram_data
);
    timeunit 1ns;
    timeprecision 1ps;
    bit mem_clk;
    if (FAST_MEMORY) begin : g_mem_clock
        // PinDriver25 CPU edges are 15+40k ns, aligned with 5+10k ns.
        initial mem_clk = 0;
        always #5ns mem_clk = ~mem_clk;
    end else begin : g_legacy_clock
        assign mem_clk = clk;
    end
    logic [19:0] phy_bit_clks;
    logic [7:0] phy_rx_byte, phy_tx_byte, engine_rx_byte, engine_tx_byte;
    logic phy_rx_valid, phy_rx_busy, phy_tx_valid, phy_tx_ready;
    logic phy_tx_drained, unused_phy_tx_busy;
    logic [15:0] phy_rx_errors;
    logic engine_rx_valid, engine_tx_valid, engine_tx_ready;
    logic dma_req_valid, dma_req_write, dma_req_ready;
    logic [25:0] dma_req_address;
    logic [127:0] dma_req_data, dma_resp_data;
    logic [15:0] dma_req_mask;
    logic dma_resp_valid, dma_drained, verified_release;
    logic ctrl_req_valid, ctrl_req_write, ctrl_req_ready;
    logic [25:0] ctrl_req_address;
    logic [127:0] ctrl_req_data, ctrl_resp_data;
    logic [15:0] ctrl_req_mask;
    logic ctrl_resp_valid;
    logic unused_cpu_req_ready, unused_cpu_resp_valid;
    logic [127:0] unused_cpu_resp_data;

    n2l_uart_phy #(.EXACT_2M_DIVISOR6(1'b1), .EXACT_2M_QUARTERS(EXACT_2M_QUARTERS)) u_phy (
        .clk(clk), .rst(rst || cpu_run), .bit_clks(phy_bit_clks),
        .tx_valid(phy_tx_valid), .tx_byte(phy_tx_byte),
        .tx_ready(phy_tx_ready), .tx_drained(phy_tx_drained),
        .rx_valid(phy_rx_valid), .rx_byte(phy_rx_byte),
        .rx(serial_rx), .tx(serial_tx),
        .tx_busy(unused_phy_tx_busy), .rx_busy(phy_rx_busy),
        .rx_frame_errors(phy_rx_errors)
    );
    n2l_boot_uart_handoff #(.EXACT_2M_QUARTERS(EXACT_2M_QUARTERS)) u_handoff (
        .clk(clk), .rst(rst || cpu_run),
        .rx_valid(phy_rx_valid), .rx_byte(phy_rx_byte),
        .rx_errors(phy_rx_errors), .rx_idle(!phy_rx_busy),
        .tx_ready(phy_tx_ready), .tx_drained(phy_tx_drained),
        .engine_tx_valid(engine_tx_valid), .engine_tx_byte(engine_tx_byte),
        .engine_tx_ready(engine_tx_ready),
        .engine_rx_valid(engine_rx_valid),
        .phy_bit_clks(phy_bit_clks), .phy_tx_valid(phy_tx_valid),
        .phy_tx_byte(phy_tx_byte),
        .high_rate(high_rate), .fault(handoff_fault)
    );
    assign engine_rx_byte = phy_rx_byte;
    // Passive witness at the boot engine's byte ingress after the UART handoff.
    assign boot_rx_valid = engine_rx_valid;
    assign rx_frame_errors = phy_rx_errors;
    always_ff @(posedge clk) begin
        if (rst || warm_rst) begin
            credit_zero_cycles <= 32'b0;
            credit_zero_rx_bytes <= 32'b0;
        end else if (high_rate && !cpu_run &&
                     u_dma.unused_logical_credits == 2'b0) begin
            credit_zero_cycles <= credit_zero_cycles + 32'd1;
            if (phy_rx_valid)
                credit_zero_rx_bytes <= credit_zero_rx_bytes + 32'd1;
        end
    end

    n2l_boot_dma_board #(.CLK_SCALE(CLK_SCALE)) u_dma (
        .clk(clk), .rst(rst || (!high_rate && !cpu_run)),
        .rx_valid(engine_rx_valid), .rx_byte(engine_rx_byte),
        .rx_errors(phy_rx_errors), .rx_idle(!phy_rx_busy),
        .tx_valid(engine_tx_valid), .tx_byte(engine_tx_byte),
        .tx_ready(engine_tx_ready), .tx_drained(phy_tx_drained),
        .sdram_idle(sdram_idle), .sdram_initialized(initialized),
        .dma_drained(dma_drained), .mux_fault(mux_fault),
        .dma_req_valid(dma_req_valid), .dma_req_write(dma_req_write),
        .dma_req_address(dma_req_address), .dma_req_data(dma_req_data),
        .dma_req_mask(dma_req_mask), .dma_req_ready(dma_req_ready),
        .dma_resp_valid(dma_resp_valid), .dma_resp_data(dma_resp_data),
        .verified_release(verified_release),
        .record_valid(record_valid), .record_generation(record_generation),
        .record_entry(record_entry), .record_dtb(record_dtb),
        .fault(engine_fault), .line_writes(line_writes),
        .line_reads(line_reads), .wait_cycles(wait_cycles)
    );
    n2l_boot_sdram_mux u_mux (
        .clk(clk), .rst(rst || warm_rst), .verified_release(verified_release),
        .cpu_run(cpu_run), .dma_drained(dma_drained),
        .protocol_fault(mux_fault),
        .dma_req_valid(dma_req_valid), .dma_req_write(dma_req_write),
        .dma_req_address(dma_req_address), .dma_req_data(dma_req_data),
        .dma_req_mask(dma_req_mask), .dma_req_ready(dma_req_ready),
        .dma_resp_valid(dma_resp_valid), .dma_resp_data(dma_resp_data),
        .cpu_req_valid(1'b0), .cpu_req_write(1'b0),
        .cpu_req_address('0), .cpu_req_data('0), .cpu_req_mask('0),
        .cpu_req_ready(unused_cpu_req_ready),
        .cpu_resp_valid(unused_cpu_resp_valid),
        .cpu_resp_data(unused_cpu_resp_data),
        .ctrl_req_valid(ctrl_req_valid), .ctrl_req_write(ctrl_req_write),
        .ctrl_req_address(ctrl_req_address), .ctrl_req_data(ctrl_req_data),
        .ctrl_req_mask(ctrl_req_mask), .ctrl_req_ready(ctrl_req_ready),
        .ctrl_resp_valid(ctrl_resp_valid), .ctrl_resp_data(ctrl_resp_data),
        .ctrl_idle(sdram_idle), .ctrl_initialized(initialized)
    );
    generate
    if (FAST_MEMORY) begin : g_fast_memory
        logic unused_crossing_drained;
        logic unused_safe, unused_done, unused_ready, unused_rst, unused_last, unused_drive;
        n2l_sdram_fast_fixture u_board (
            .crossing_drained(unused_crossing_drained),
            .clk(mem_clk), .clk_cpu(clk), .rst(rst),
            .request_valid(ctrl_req_valid), .request_write(ctrl_req_write),
            .request_address(ctrl_req_address), .request_data(ctrl_req_data), .request_mask(ctrl_req_mask),
            .request_ready(ctrl_req_ready), .response_valid(ctrl_resp_valid), .response_data(ctrl_resp_data),
            .idle(sdram_idle), .initialized(initialized), .refresh_count(refresh_count),
            .quiesce(1'b0), .commit_pending(1'b0), .reset_commit(1'b0),
            .memory_safe(unused_safe), .reinit_done(unused_done), .engine_ready(unused_ready),
            .qualified_rst(unused_rst), .mem_last(unused_last), .io_drive(unused_drive),
            .device_drive(device_drive), .device_data(device_data),
            .dram_addr(dram_addr), .dram_bank(dram_bank), .dram_ras_n(dram_ras_n),
            .dram_cas_n(dram_cas_n), .dram_we_n(dram_we_n), .dram_cke(dram_cke),
            .dram_cs_n(dram_cs_n), .dram_clk(dram_clk), .dram_dqm(dram_dqm), .dram_data(dram_data)
        );
    end else begin : g_legacy_memory
    n2l_sdram_board_fixture #(
        .REFRESH_INTERVAL(12_500_000 * CLK_SCALE / 128000 - 35),
        .REFRESH_DEADLINE(12_500_000 * CLK_SCALE / 128000)
    ) u_board (
        .clk(clk), .rst(rst), .request_valid(ctrl_req_valid),
        .request_write(ctrl_req_write), .request_address(ctrl_req_address),
        .request_data(ctrl_req_data), .request_mask(ctrl_req_mask),
        .device_drive(device_drive), .device_data(device_data),
        .request_ready(ctrl_req_ready), .response_valid(ctrl_resp_valid),
        .response_data(ctrl_resp_data), .idle(sdram_idle),
        .initialized(initialized), .refresh_count(refresh_count),
        .dram_addr(dram_addr), .dram_bank(dram_bank),
        .dram_ras_n(dram_ras_n), .dram_cas_n(dram_cas_n),
        .dram_we_n(dram_we_n), .dram_cke(dram_cke),
        .dram_cs_n(dram_cs_n), .dram_clk(dram_clk),
        .dram_dqm(dram_dqm),
        .dram_data(dram_data)
    );    end
    endgenerate

endmodule
