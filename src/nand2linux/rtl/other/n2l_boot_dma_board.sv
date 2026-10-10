// Product-only binding of the verified boot DMA engine to the SoC's existing
// 16-byte SDRAM line leg. Test-only selectors are fixed here, not exported.
module n2l_boot_dma_board #(
    // SoC clock over 12.5 MHz: the engine's wall-clock limits keep their time
    parameter int CLK_SCALE = 1
) (
    input  logic                                      clk,
    input  logic                                      rst,
    input  logic                                      rx_valid,
    input  logic [7:0]                                rx_byte,
    input  logic [15:0]                               rx_errors,
    input  logic                                      rx_idle,
    output logic                                      tx_valid,
    output logic [7:0]                                tx_byte,
    input  logic                                      tx_ready,
    input  logic                                      tx_drained,
    input  logic                                      sdram_idle,
    input  logic                                      sdram_initialized,
    input  logic                                      dma_drained,
    input  logic                                      mux_fault,
    output logic                                      dma_req_valid,
    output logic                                      dma_req_write,
    output logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0]    dma_req_address,
    output logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    dma_req_data,
    output logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0]    dma_req_mask,
    input  logic                                      dma_req_ready,
    input  logic                                      dma_resp_valid,
    input  logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    dma_resp_data,
    output logic                                      verified_release,
    output logic                                      record_valid,
    output logic [31:0]                               record_generation,
    output logic [31:0]                               record_entry,
    output logic [31:0]                               record_dtb,
    output logic                                      fault,
    output logic [31:0]                               line_writes,
    output logic [31:0]                               line_reads,
    output logic [31:0]                               wait_cycles
);
    logic unused_epoch_ready, unused_epoch_accepted, unused_epoch_rejected;
    logic unused_all_committed, unused_scan_ready, unused_scan_valid;
    logic unused_verified, unused_scan_busy, unused_status_tx_valid;
    logic unused_diag_req_ready, unused_diag_resp_valid;
    logic unused_writes_drained, unused_accepted_valid, unused_reject_valid;
    logic unused_commit_valid, unused_partial_unknown;
    logic [1:0] unused_logical_credits, unused_credits, unused_accepted_role;
    logic [7:0] unused_status_tx_byte;
    logic [15:0] unused_accepted_seq_num, unused_accepted_length;
    logic [15:0] unused_reject_seq_num, unused_commit_seq_num;
    logic [31:0] unused_epoch_generation, unused_verified_generation;
    logic [31:0] unused_accepted_generation, unused_accepted_address;
    logic [31:0] unused_commit_address;
    logic [15:0] unused_commit_length;
    logic [127:0] unused_firmware_actual, unused_kernel_actual;
    logic [127:0] unused_dtb_actual, unused_diag_resp_data;
    logic reply_fault, verify_fault, release_fault, epoch_fault;
    logic dispatch_fault, status_fault, scan_fault, rx_fault, writer_fault;

    assign fault = reply_fault || verify_fault || release_fault ||
                   epoch_fault || dispatch_fault || status_fault ||
                   scan_fault || rx_fault || writer_fault || mux_fault;

    n2l_boot_dma_engine #(.CLK_SCALE(CLK_SCALE)) u_engine (
        .clk(clk), .rst(rst),
        .rx_valid(rx_valid), .rx_byte(rx_byte), .rx_errors(rx_errors),
        .firmware_len(32'b0), .kernel_len(32'b0), .dtb_len(32'b0),
        .expected_role(2'b0), .expected_seq_num(16'b0),
        .expected_generation(32'b0), .expected_offset(32'b0),
        .use_epoch(1'b1), .use_wire_manifest(1'b1),
        .use_replies(1'b1), .use_verify(1'b1), .use_release(1'b1),
        .uart_rx_idle(rx_idle),
        .boot_tx_ready(tx_ready), .boot_tx_drained(tx_drained),
        .boot_tx_valid(tx_valid), .boot_tx_byte(tx_byte),
        .logical_credits(unused_logical_credits),
        .reply_fault(reply_fault), .verify_fault(verify_fault),
        .release_fault(release_fault),
        .verified_release(verified_release), .record_valid(record_valid),
        .record_generation(record_generation), .record_entry(record_entry),
        .record_dtb(record_dtb),
        .manifest_start(1'b0), .manifest_firmware_addr(32'b0),
        .manifest_kernel_addr(32'b0), .manifest_dtb_addr(32'b0),
        .manifest_entry_addr(32'b0), .manifest_dtb_ptr(32'b0),
        .epoch_ready(unused_epoch_ready),
        .epoch_accepted(unused_epoch_accepted),
        .epoch_rejected(unused_epoch_rejected),
        .epoch_generation(unused_epoch_generation),
        .all_committed(unused_all_committed), .epoch_fault(epoch_fault),
        .dispatch_fault(dispatch_fault),
        .status_tx_ready(1'b0),
        .status_tx_valid(unused_status_tx_valid),
        .status_tx_byte(unused_status_tx_byte), .status_fault(status_fault),
        .manifest_valid(1'b0), .firmware_expected(128'b0),
        .kernel_expected(128'b0), .dtb_expected(128'b0),
        .scan_start(1'b0), .scan_ack(1'b0),
        .scan_ready(unused_scan_ready), .scan_valid(unused_scan_valid),
        .verified(unused_verified),
        .verified_generation(unused_verified_generation),
        .firmware_actual(unused_firmware_actual),
        .kernel_actual(unused_kernel_actual), .dtb_actual(unused_dtb_actual),
        .scan_fault(scan_fault), .scan_busy(unused_scan_busy),
        .line_reads(line_reads), .commit_ready(1'b0), .reject_ready(1'b0),
        .diag_req_valid(1'b0), .diag_req_address(26'b0),
        .diag_req_ready(unused_diag_req_ready),
        .diag_resp_valid(unused_diag_resp_valid),
        .diag_resp_data(unused_diag_resp_data),
        .credits(unused_credits), .writes_drained(unused_writes_drained),
        .accepted_valid(unused_accepted_valid),
        .accepted_role(unused_accepted_role),
        .accepted_seq_num(unused_accepted_seq_num),
        .accepted_generation(unused_accepted_generation),
        .accepted_address(unused_accepted_address),
        .accepted_length(unused_accepted_length),
        .reject_valid(unused_reject_valid),
        .reject_seq_num(unused_reject_seq_num),
        .commit_valid(unused_commit_valid),
        .commit_seq_num(unused_commit_seq_num),
        .commit_address(unused_commit_address),
        .commit_length(unused_commit_length),
        .rx_fault(rx_fault), .writer_fault(writer_fault),
        .partial_unknown(unused_partial_unknown), .mux_fault(mux_fault),
        .line_writes(line_writes), .wait_cycles(wait_cycles),
        .idle(sdram_idle), .initialized(sdram_initialized),
        .dma_drained(dma_drained),
        .board_req_valid(dma_req_valid), .board_req_write(dma_req_write),
        .board_req_address(dma_req_address), .board_req_data(dma_req_data),
        .board_req_mask(dma_req_mask), .board_req_ready(dma_req_ready),
        .board_resp_valid(dma_resp_valid), .board_resp_data(dma_resp_data)
    );
endmodule
