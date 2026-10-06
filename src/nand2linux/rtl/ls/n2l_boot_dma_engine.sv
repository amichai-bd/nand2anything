`include "src/common/rtl/macros.vh"

// Boot-only framed UART loader, stored-SDRAM verification and handoff.
// The board supplies one existing 16-byte SDRAM controller request leg.
module n2l_boot_dma_engine #(
    parameter bit FAST_SIM_TIMEOUTS = 1'b0,
    // SoC clock over 12.5 MHz (1 on the DE10-Lite, 2 on the 25 MHz DE2-115):
    // every hardware wall-clock limit (one-second UART gaps and stalls, the
    // 20 s scan, the 10 ms line waits, the release quiet guard) keeps its time
    parameter int CLK_SCALE = 1
) (
    input  logic         clk,
    input  logic         rst,
    input  logic         rx_valid,
    input  logic [7:0]   rx_byte,
    input  logic [15:0]  rx_errors,
    input  logic [31:0]  firmware_len,
    input  logic [31:0]  kernel_len,
    input  logic [31:0]  dtb_len,
    input  logic [1:0]   expected_role,
    input  logic [15:0]  expected_seq_num,
    input  logic [31:0]  expected_generation,
    input  logic [31:0]  expected_offset,
    input  logic         use_epoch,
    input  logic         use_wire_manifest,
    input  logic         use_replies,
    input  logic         use_verify,
    input  logic         use_release,
    input  logic         uart_rx_idle,
    input  logic         boot_tx_ready,
    input  logic         boot_tx_drained,
    output logic         boot_tx_valid,
    output logic [7:0]   boot_tx_byte,
    output logic [1:0]   logical_credits,
    output logic         reply_fault,
    output logic         verify_fault,
    output logic         release_fault,
    output logic         verified_release,
    output logic         record_valid,
    output logic [31:0]  record_generation,
    output logic [31:0]  record_entry,
    output logic [31:0]  record_dtb,
    input  logic         manifest_start,
    input  logic [31:0]  manifest_firmware_addr,
    input  logic [31:0]  manifest_kernel_addr,
    input  logic [31:0]  manifest_dtb_addr,
    input  logic [31:0]  manifest_entry_addr,
    input  logic [31:0]  manifest_dtb_ptr,
    output logic         epoch_ready,
    output logic         epoch_accepted,
    output logic         epoch_rejected,
    output logic [31:0]  epoch_generation,
    output logic         all_committed,
    output logic         epoch_fault,
    output logic         dispatch_fault,
    input  logic         status_tx_ready,
    output logic         status_tx_valid,
    output logic [7:0]   status_tx_byte,
    output logic         status_fault,
    input  logic         manifest_valid,
    input  logic [127:0] firmware_expected,
    input  logic [127:0] kernel_expected,
    input  logic [127:0] dtb_expected,
    input  logic         scan_start,
    input  logic         scan_ack,
    output logic         scan_ready,
    output logic         scan_valid,
    output logic         verified,
    output logic [31:0]  verified_generation,
    output logic [127:0] firmware_actual,
    output logic [127:0] kernel_actual,
    output logic [127:0] dtb_actual,
    output logic         scan_fault,
    output logic         scan_busy,
    output logic [31:0]  line_reads,
    input  logic         commit_ready,
    input  logic         reject_ready,
    input  logic         diag_req_valid,
    input  logic [25:0]  diag_req_address,
    output logic         diag_req_ready,
    output logic         diag_resp_valid,
    output logic [127:0] diag_resp_data,
    output logic [1:0]   credits,
    output logic         writes_drained,
    output logic         accepted_valid,
    output logic [1:0]   accepted_role,
    output logic [15:0]  accepted_seq_num,
    output logic [31:0]  accepted_generation,
    output logic [31:0]  accepted_address,
    output logic [15:0]  accepted_length,
    output logic         reject_valid,
    output logic [15:0]  reject_seq_num,
    output logic         commit_valid,
    output logic [15:0]  commit_seq_num,
    output logic [31:0]  commit_address,
    output logic [15:0]  commit_length,
    output logic         rx_fault,
    output logic         writer_fault,
    output logic         partial_unknown,
    input  logic         mux_fault,
    output logic [31:0]  line_writes,
    output logic [31:0]  wait_cycles,
    input  logic         idle,
    input  logic         initialized,
    input  logic         dma_drained,
    output logic         board_req_valid,
    output logic         board_req_write,
    output logic [25:0]  board_req_address,
    output logic [127:0] board_req_data,
    output logic [15:0]  board_req_mask,
    input  logic         board_req_ready,
    input  logic         board_resp_valid,
    input  logic [127:0] board_resp_data
);

    localparam int SECOND_CYCLES = 12_500_000 * CLK_SCALE;
    localparam int SCAN_CYCLES   = 250_000_000 * CLK_SCALE;
    localparam int LINE_CYCLES   = 125_000 * CLK_SCALE;
    logic frame_valid;
    logic frame_slot;
    logic [1:0] frame_role;
    logic [15:0] frame_seq_num;
    logic [31:0] frame_generation;
    logic [31:0] frame_address;
    logic [15:0] frame_length;
    logic read_slot;
    logic [11:0] read_offset;
    logic [7:0] read_byte;
    logic done_valid;
    logic done_slot;
    logic [1:0] commit_role;
    logic [31:0] commit_generation;
    logic writer_req_valid;
    logic writer_req_write;
    logic [25:0] writer_req_address;
    logic [127:0] writer_req_data;
    logic [15:0] writer_req_mask;
    logic writer_req_ready;
    logic scan_req_valid;
    logic unused_scan_req_write;
    logic [25:0] scan_req_address;
    logic [127:0] unused_scan_req_data;
    logic [15:0] unused_scan_req_mask;
    logic scan_req_ready;
    logic scan_resp_valid;
    logic read_owner_scan_Q1H;
    logic next_read_owner_scan;
    logic diag_allow;
    logic [31:0] scan_wait_cycles;
    logic epoch_manifest_valid;
    logic [31:0] epoch_firmware_len, epoch_kernel_len, epoch_dtb_len;
    logic [127:0] epoch_firmware_crc, epoch_kernel_crc, epoch_dtb_crc;
    logic [1:0] epoch_expected_role;
    logic [15:0] epoch_expected_seq_num;
    logic epoch_expected_seq_exhausted;
    logic [31:0] epoch_expected_offset;
    logic [1:0] unused_outstanding;
    logic wire_attempt, wire_manifest_valid, wire_manifest_rejected;
    logic wire_manifest_done, wire_manifest_ready, wire_manifest_fault;
    logic wire_manifest_rx_valid, wire_write_rx_valid, wire_write_done;
    logic wire_write_attempt;
    logic wire_status_attempt, wire_status_rx_valid, wire_status_done;
    logic wire_status_ready, wire_status_busy, unused_status_tx_done;
    logic wire_verify_attempt, wire_verify_rx_valid, wire_verify_done;
    logic wire_verify_ready, wire_verify_busy;
    logic wire_read_attempt, wire_read_rx_valid, wire_read_done;
    logic wire_read_ready, wire_read_busy, wire_read_fault;
    logic wire_read_tx_valid, wire_read_req_valid, wire_read_req_ready;
    logic [7:0] wire_read_tx_byte;
    logic [25:0] wire_read_req_address;
    logic wire_release_attempt, wire_commit_attempt;
    logic wire_release_rx_valid, wire_release_done;
    logic wire_release_ready_g, wire_release_ready_c;
    logic release_tx_valid, unused_wire_release_busy;
    logic [7:0] release_tx_byte;
    logic wire_verify_scan_start, wire_verify_scan_ack;
    logic verify_tx_valid;
    logic [7:0] verify_tx_byte;
    logic epoch_layout_rejected;
    logic [31:0] manifest_allocated_generation;
    logic [31:0] committed_next_sequence, committed_next_offset;
    logic [1:0] committed_next_role;
    logic reply_idle, reply_queue_empty, unused_manifest_reply_done;
    logic reply_tx_valid, reply_tx_ready;
    logic [7:0] reply_tx_byte;
    logic reply_commit_ready, reply_reject_ready;
    logic selected_commit_ready, selected_reject_ready;
    logic selected_status_tx_ready;
    logic [31:0] wire_firmware_addr, wire_firmware_len;
    logic [31:0] wire_kernel_addr, wire_kernel_len;
    logic [31:0] wire_dtb_addr, wire_dtb_len;
    logic [31:0] wire_entry_addr, wire_dtb_ptr;
    logic [127:0] wire_firmware_crc, wire_kernel_crc, wire_dtb_crc;

    n2l_boot_dma_dispatch u_dispatch (
        .clk(clk), .rst(rst),
        .rx_valid(use_wire_manifest && rx_valid), .rx_byte(rx_byte),
        .rx_errors(use_wire_manifest ? rx_errors : 16'b0),
        .allow_manifest(epoch_ready && wire_manifest_ready &&
                        !wire_status_busy && !wire_verify_busy &&
                        (!use_replies || reply_idle) && !wire_read_busy),
        .allow_write(epoch_manifest_valid && !wire_status_busy &&
                     !wire_verify_busy && !wire_read_busy &&
                     (!use_replies || logical_credits != 2'b0)),
        .allow_status(epoch_manifest_valid && wire_status_ready &&
                      !wire_verify_busy && !wire_read_busy && !scan_busy),
        .allow_verify(use_verify && epoch_manifest_valid &&
                      wire_verify_ready && !wire_status_busy &&
                      !wire_read_busy),
        .allow_read(use_wire_manifest && epoch_manifest_valid &&
                    wire_read_ready && !wire_status_busy &&
                    !wire_verify_busy && !scan_busy),
        .allow_release(use_release && wire_release_ready_g &&
                       !wire_verify_busy && !wire_status_busy &&
                       !wire_read_busy),
        .allow_commit(use_release && wire_release_ready_c),
        .manifest_done(wire_manifest_done), .write_done(wire_write_done),
        .status_done(wire_status_done), .verify_done(wire_verify_done),
        .read_done(wire_read_done),
        .release_done(wire_release_done),
        .manifest_fault(wire_manifest_fault),
        .write_fault(rx_fault || (use_replies && reply_fault)),
        .status_fault(status_fault), .verify_fault(use_verify && verify_fault),
        .read_fault(wire_read_fault),
        .release_fault(use_release && release_fault),
        .manifest_attempt(wire_attempt),
        .write_attempt(wire_write_attempt),
        .status_attempt(wire_status_attempt),
        .verify_attempt(wire_verify_attempt),
        .read_attempt(wire_read_attempt),
        .release_attempt(wire_release_attempt),
        .commit_attempt(wire_commit_attempt),
        .manifest_rx_valid(wire_manifest_rx_valid),
        .write_rx_valid(wire_write_rx_valid),
        .status_rx_valid(wire_status_rx_valid),
        .verify_rx_valid(wire_verify_rx_valid),
        .read_rx_valid(wire_read_rx_valid),
        .release_rx_valid(wire_release_rx_valid), .fault(dispatch_fault)
    );

    n2l_boot_dma_manifest_rx #(.RX_GAP_CYCLES(SECOND_CYCLES)) u_manifest_rx (
        .clk(clk), .rst(rst), .start(wire_attempt),
        .rx_valid(wire_manifest_rx_valid), .rx_byte(rx_byte),
        .rx_errors(use_wire_manifest ? rx_errors : 16'b0),
        .ready(wire_manifest_ready), .manifest_valid(wire_manifest_valid),
        .manifest_rejected(wire_manifest_rejected),
        .done(wire_manifest_done),
        .firmware_addr(wire_firmware_addr), .firmware_len(wire_firmware_len),
        .firmware_crc(wire_firmware_crc), .kernel_addr(wire_kernel_addr),
        .kernel_len(wire_kernel_len), .kernel_crc(wire_kernel_crc),
        .dtb_addr(wire_dtb_addr), .dtb_len(wire_dtb_len),
        .dtb_crc(wire_dtb_crc), .entry_addr(wire_entry_addr),
        .dtb_ptr(wire_dtb_ptr), .fault(wire_manifest_fault)
    );

    assign epoch_rejected = epoch_layout_rejected ||
                            (use_wire_manifest && wire_manifest_rejected);

    n2l_boot_dma_epoch u_epoch (
        .clk(clk), .rst(rst),
        .manifest_start(use_epoch && (use_wire_manifest ? wire_manifest_valid :
                                      manifest_start)),
        .manifest_attempt(use_epoch && use_wire_manifest && wire_attempt),
        .manifest_firmware_addr(use_wire_manifest ? wire_firmware_addr :
                                manifest_firmware_addr),
        .manifest_firmware_len(use_wire_manifest ? wire_firmware_len : firmware_len),
        .manifest_kernel_addr(use_wire_manifest ? wire_kernel_addr :
                              manifest_kernel_addr),
        .manifest_kernel_len(use_wire_manifest ? wire_kernel_len : kernel_len),
        .manifest_dtb_addr(use_wire_manifest ? wire_dtb_addr : manifest_dtb_addr),
        .manifest_dtb_len(use_wire_manifest ? wire_dtb_len : dtb_len),
        .manifest_entry_addr(use_wire_manifest ? wire_entry_addr :
                             manifest_entry_addr),
        .manifest_dtb_ptr(use_wire_manifest ? wire_dtb_ptr : manifest_dtb_ptr),
        .manifest_firmware_crc(use_wire_manifest ? wire_firmware_crc :
                               firmware_expected),
        .manifest_kernel_crc(use_wire_manifest ? wire_kernel_crc : kernel_expected),
        .manifest_dtb_crc(use_wire_manifest ? wire_dtb_crc : dtb_expected),
        .writes_drained(writes_drained), .sdram_idle(idle),
        .scan_busy(scan_busy),
        .link_fault(use_epoch && (rx_fault || writer_fault || scan_fault ||
                                  mux_fault || (use_wire_manifest &&
                                   (dispatch_fault || (use_replies && reply_fault) ||
                                   (use_verify && verify_fault) ||
                                   wire_read_fault ||
                                   (use_release && release_fault))))),
        .manifest_ready(epoch_ready), .manifest_accepted(epoch_accepted),
        .manifest_rejected(epoch_layout_rejected),
        .manifest_valid(epoch_manifest_valid),
        .manifest_allocated_generation(manifest_allocated_generation),
        .generation(epoch_generation),
        .firmware_len(epoch_firmware_len), .kernel_len(epoch_kernel_len),
        .dtb_len(epoch_dtb_len),
        .firmware_crc(epoch_firmware_crc),
        .kernel_crc(epoch_kernel_crc), .dtb_crc(epoch_dtb_crc),
        .expected_role(epoch_expected_role),
        .expected_seq_num(epoch_expected_seq_num),
        .expected_seq_exhausted(epoch_expected_seq_exhausted),
        .expected_offset(epoch_expected_offset),
        .committed_next_sequence(committed_next_sequence),
        .committed_next_role(committed_next_role),
        .committed_next_offset(committed_next_offset),
        .accepted_valid(use_epoch && accepted_valid),
        .accepted_role(accepted_role),
        .accepted_seq_num(accepted_seq_num),
        .accepted_generation(accepted_generation),
        .accepted_address(accepted_address),
        .accepted_length(accepted_length),
        .commit_valid(use_epoch && commit_valid && selected_commit_ready),
        .commit_role(commit_role), .commit_seq_num(commit_seq_num),
        .commit_generation(commit_generation),
        .commit_address(commit_address), .commit_length(commit_length),
        .outstanding(unused_outstanding),
        .all_committed(all_committed), .fault(epoch_fault)
    );

    assign selected_commit_ready = use_replies ? reply_commit_ready : commit_ready;
    assign selected_reject_ready = use_replies ? reply_reject_ready : reject_ready;
    assign reply_tx_ready = use_replies && boot_tx_ready && reply_tx_valid;
    assign selected_status_tx_ready = use_replies ?
                                      (boot_tx_ready && !reply_tx_valid &&
                                       !verify_tx_valid && !wire_read_tx_valid &&
                                       !release_tx_valid) :
                                      status_tx_ready;
    assign boot_tx_valid = use_replies &&
                           (reply_tx_valid || status_tx_valid || verify_tx_valid ||
                            wire_read_tx_valid || release_tx_valid);
    assign boot_tx_byte = reply_tx_valid ? reply_tx_byte :
                          (status_tx_valid ? status_tx_byte :
                           (verify_tx_valid ? verify_tx_byte :
                            (wire_read_tx_valid ? wire_read_tx_byte :
                             release_tx_byte)));

    // The short limits keep the byte-level DV bounded. Hardware uses
    // one-second UART limits and the full-image scan limit in SoC clocks.
    n2l_boot_dma_replies #(
        .TX_STALL_CYCLES(FAST_SIM_TIMEOUTS ? 30_000 : SECOND_CYCLES)
    ) u_replies (
        .clk(clk), .rst(rst || !use_replies),
        .manifest_result_valid(wire_manifest_done),
        .manifest_result_accepted(epoch_accepted),
        .manifest_result_generation(manifest_allocated_generation),
        .write_start(wire_write_attempt),
        .write_generation(epoch_generation),
        .write_frame_done(wire_write_done),
        .write_frame_accepted(accepted_valid),
        .write_frame_sequence(accepted_seq_num),
        .reject_valid(reject_valid), .reject_sequence(reject_seq_num),
        .reject_ready(reply_reject_ready),
        .commit_valid(commit_valid),
        .commit_generation(commit_generation),
        .commit_sequence(commit_seq_num),
        .commit_ready(reply_commit_ready),
        .rx_errors(use_replies ? rx_errors : 16'b0),
        .link_fault(rx_fault || writer_fault || scan_fault || mux_fault),
        .credits(logical_credits), .queue_empty(reply_queue_empty),
        .idle(reply_idle),
        .manifest_reply_done(unused_manifest_reply_done),
        .tx_valid(reply_tx_valid), .tx_byte(reply_tx_byte),
        .tx_ready(reply_tx_ready),
        .tx_drained(use_replies && boot_tx_drained),
        .fault(reply_fault)
    );

    n2l_boot_dma_status #(
        .RX_GAP_CYCLES(SECOND_CYCLES), .DRAIN_TIMEOUT_CYCLES(SECOND_CYCLES),
        .TX_STALL_CYCLES(SECOND_CYCLES)
    ) u_status (
        .clk(clk), .rst(rst), .start(wire_status_attempt),
        .rx_valid(use_wire_manifest &&
                  (wire_status_rx_valid || (wire_status_busy && rx_valid))),
        .rx_byte(rx_byte),
        .rx_errors(use_wire_manifest ? rx_errors : 16'b0),
        .link_fault(rx_fault || writer_fault || scan_fault || mux_fault ||
                    wire_read_fault ||
                    (use_replies && reply_fault)),
        .manifest_valid(epoch_manifest_valid), .generation(epoch_generation),
        .committed_next_sequence(committed_next_sequence),
        .committed_next_role(committed_next_role),
        .committed_next_offset(committed_next_offset),
        .credits(use_replies ? logical_credits : credits),
        .writes_drained(writes_drained),
        .earlier_replies_drained(!use_replies ||
                                 (reply_idle && boot_tx_drained)),
        .sdram_idle(idle),
        .uart_rx_idle(!rx_valid),
        .ready(wire_status_ready), .rx_done(wire_status_done),
        .tx_valid(status_tx_valid), .tx_byte(status_tx_byte),
        .tx_ready(selected_status_tx_ready),
        .tx_done(unused_status_tx_done),
        .busy(wire_status_busy), .fault(status_fault)
    );

    n2l_boot_dma_verify #(
        .RX_GAP_CYCLES(FAST_SIM_TIMEOUTS ? 60 : SECOND_CYCLES),
        .DRAIN_TIMEOUT_CYCLES(FAST_SIM_TIMEOUTS ? 30_000 : SECOND_CYCLES),
        .SCAN_TIMEOUT_CYCLES(FAST_SIM_TIMEOUTS ? 90_000 : SCAN_CYCLES),
        .TX_STALL_CYCLES(FAST_SIM_TIMEOUTS ? 30_000 : SECOND_CYCLES)
    ) u_verify (
        .clk(clk), .rst(rst || !use_verify),
        .start(wire_verify_attempt),
        .rx_valid(wire_verify_rx_valid || (wire_verify_busy && rx_valid)),
        .rx_byte(rx_byte), .rx_errors(use_verify ? rx_errors : 16'b0),
        .link_fault(rx_fault || writer_fault || mux_fault || status_fault ||
                    wire_read_fault ||
                    (use_replies && reply_fault)),
        .manifest_valid(epoch_manifest_valid), .generation(epoch_generation),
        .image_complete(all_committed),
        .credits(use_replies ? logical_credits : credits),
        .writes_drained(writes_drained),
        .earlier_replies_drained(reply_idle && boot_tx_drained &&
                                 !wire_status_busy),
        .sdram_idle(idle), .uart_rx_idle(!rx_valid),
        .scan_ready(scan_ready), .scan_start(wire_verify_scan_start),
        .scan_valid(scan_valid), .scan_ack(wire_verify_scan_ack),
        .scan_verified(verified), .scan_fault(scan_fault),
        .firmware_actual(firmware_actual), .kernel_actual(kernel_actual),
        .dtb_actual(dtb_actual),
        .write_wait_cycles(wait_cycles), .scan_wait_cycles(scan_wait_cycles),
        .ready(wire_verify_ready), .rx_done(wire_verify_done),
        .tx_valid(verify_tx_valid), .tx_byte(verify_tx_byte),
        .tx_ready(boot_tx_ready && !reply_tx_valid && !status_tx_valid &&
                  !wire_read_tx_valid && !release_tx_valid),
        .tx_drained(boot_tx_drained),
        .busy(wire_verify_busy), .fault(verify_fault)
    );

    n2l_boot_dma_readback #(.RX_GAP_CYCLES(SECOND_CYCLES), .WAIT_CYCLES(SECOND_CYCLES)) u_readback (
        .clk(clk), .rst(rst || !use_wire_manifest),
        .start(wire_read_attempt),
        .rx_valid(wire_read_rx_valid || (wire_read_busy && rx_valid)),
        .rx_byte(rx_byte), .rx_errors(use_wire_manifest ? rx_errors : 16'b0),
        .link_fault(rx_fault || writer_fault || scan_fault || mux_fault ||
                    (use_replies && reply_fault)),
        .manifest_valid(epoch_manifest_valid), .generation(epoch_generation),
        .firmware_len(epoch_firmware_len), .kernel_len(epoch_kernel_len),
        .dtb_len(epoch_dtb_len),
        .credits(use_replies ? logical_credits : credits),
        .writes_drained(writes_drained),
        .earlier_replies_drained(reply_idle && boot_tx_drained &&
                                 !wire_status_busy && !wire_verify_busy),
        .sdram_idle(idle), .uart_rx_idle(uart_rx_idle),
        .req_valid(wire_read_req_valid),
        .req_address(wire_read_req_address),
        .req_ready(wire_read_req_ready),
        .resp_valid(diag_resp_valid), .resp_data(diag_resp_data),
        .tx_valid(wire_read_tx_valid), .tx_byte(wire_read_tx_byte),
        .tx_ready(boot_tx_ready && !reply_tx_valid && !status_tx_valid &&
                  !verify_tx_valid && !release_tx_valid),
        .tx_drained(boot_tx_drained),
        .ready(wire_read_ready), .rx_done(wire_read_done),
        .busy(wire_read_busy), .fault(wire_read_fault)
    );

    n2l_boot_dma_release #(
        .RX_GAP_CYCLES(FAST_SIM_TIMEOUTS ? 60 : SECOND_CYCLES),
        .DRAIN_TIMEOUT_CYCLES(FAST_SIM_TIMEOUTS ? 30_000 : SECOND_CYCLES),
        .WAIT_COMMIT_CYCLES(FAST_SIM_TIMEOUTS ? 30_000 : SECOND_CYCLES),
        .TX_STALL_CYCLES(FAST_SIM_TIMEOUTS ? 30_000 : SECOND_CYCLES),
        .QUIET_CYCLES(80 * CLK_SCALE),
        .QUIET_TIMEOUT_CYCLES(SECOND_CYCLES)
    ) u_release (
        .clk(clk), .rst(rst || !use_release),
        .start_g(wire_release_attempt), .start_c(wire_commit_attempt),
        .rx_valid(wire_release_rx_valid), .rx_byte(rx_byte),
        .rx_idle(uart_rx_idle), .rx_errors(use_release ? rx_errors : 16'b0),
        .link_fault(rx_fault || writer_fault || scan_fault || status_fault ||
                    wire_read_fault ||
                    (use_replies && reply_fault) ||
                    (use_verify && verify_fault)),
        .manifest_valid(epoch_manifest_valid), .generation(epoch_generation),
        .verified(verified), .verified_generation(verified_generation),
        .credits(logical_credits), .writes_drained(writes_drained),
        // The release module checks the shared PHY drain at admission and
        // after g. Its own g frame makes boot_tx_drained false in between.
        .earlier_replies_drained(reply_queue_empty &&
                                 !wire_status_busy && !wire_verify_busy &&
                                 !wire_read_busy),
        .sdram_idle(idle), .dma_drained(dma_drained),
        .entry_addr(wire_entry_addr), .dtb_addr(wire_dtb_ptr),
        .ready_g(wire_release_ready_g), .ready_c(wire_release_ready_c),
        .rx_done(wire_release_done), .tx_valid(release_tx_valid),
        .tx_byte(release_tx_byte),
        .tx_ready(boot_tx_ready && !reply_tx_valid && !status_tx_valid &&
                  !verify_tx_valid && !wire_read_tx_valid),
        .tx_drained(boot_tx_drained),
        .busy(unused_wire_release_busy), .fault(release_fault),
        .verified_release(verified_release), .record_valid(record_valid),
        .record_generation(record_generation), .record_entry(record_entry),
        .record_dtb(record_dtb)
    );

    n2l_boot_dma_rx #(.RX_GAP_CYCLES(SECOND_CYCLES)) u_rx (
        .clk(clk), .rst(rst),
        .rx_valid(use_wire_manifest ? wire_write_rx_valid : rx_valid),
        .rx_byte(rx_byte),
        .rx_errors(rx_errors),
        .firmware_len(use_epoch ? epoch_firmware_len : firmware_len),
        .kernel_len(use_epoch ? epoch_kernel_len : kernel_len),
        .dtb_len(use_epoch ? epoch_dtb_len : dtb_len),
        .expected_role(use_epoch ? epoch_expected_role : expected_role),
        .expected_seq_num(use_epoch ? epoch_expected_seq_num : expected_seq_num),
        .expected_seq_exhausted(use_epoch && epoch_expected_seq_exhausted),
        .expected_generation(use_epoch ? epoch_generation : expected_generation),
        .expected_offset(use_epoch ? epoch_expected_offset : expected_offset),
        .credits(credits),
        .frame_valid(frame_valid), .frame_slot(frame_slot),
        .frame_role(frame_role), .frame_seq_num(frame_seq_num),
        .frame_generation(frame_generation), .frame_address(frame_address),
        .frame_length(frame_length), .done_valid(done_valid),
        .accepted_valid(accepted_valid), .accepted_role(accepted_role),
        .accepted_seq_num(accepted_seq_num),
        .accepted_generation(accepted_generation),
        .accepted_address(accepted_address),
        .accepted_length(accepted_length),
        .frame_done(wire_write_done),
        .done_slot(done_slot), .read_slot(read_slot),
        .read_offset(read_offset), .read_byte(read_byte),
        .reject_valid(reject_valid), .reject_ready(selected_reject_ready),
        .reject_seq_num(reject_seq_num), .fault(rx_fault)
    );

    n2l_boot_dma_writer #(.LINE_TIMEOUT_CYCLES(LINE_CYCLES)) u_writer (
        .clk(clk), .rst(rst), .rx_fault(rx_fault),
        .frame_valid(frame_valid), .frame_slot(frame_slot),
        .frame_role(frame_role), .frame_seq_num(frame_seq_num),
        .frame_generation(frame_generation),
        .frame_address(frame_address), .frame_length(frame_length),
        .read_slot(read_slot), .read_offset(read_offset),
        .read_byte(read_byte), .done_valid(done_valid),
        .done_slot(done_slot), .commit_valid(commit_valid),
        .commit_ready(selected_commit_ready), .commit_role(commit_role),
        .commit_seq_num(commit_seq_num),
        .commit_generation(commit_generation),
        .commit_address(commit_address), .commit_length(commit_length),
        .request_valid(writer_req_valid), .request_write(writer_req_write),
        .request_address(writer_req_address), .request_data(writer_req_data),
        .request_mask(writer_req_mask), .request_ready(writer_req_ready),
        .response_valid(1'b0), .sdram_idle(idle),
        .sdram_initialized(initialized), .fault(writer_fault),
        .partial_unknown(partial_unknown), .line_writes(line_writes),
        .wait_cycles(wait_cycles)
    );

    n2l_boot_dma_scan #(.READ_TIMEOUT_CYCLES(LINE_CYCLES)) u_scan (
        .clk(clk), .rst(rst),
        .manifest_valid(use_epoch ? epoch_manifest_valid : manifest_valid),
        .generation(use_epoch ? epoch_generation : expected_generation),
        .firmware_len(use_epoch ? epoch_firmware_len : firmware_len),
        .kernel_len(use_epoch ? epoch_kernel_len : kernel_len),
        .dtb_len(use_epoch ? epoch_dtb_len : dtb_len),
        .firmware_expected(use_epoch ? epoch_firmware_crc : firmware_expected),
        .kernel_expected(use_epoch ? epoch_kernel_crc : kernel_expected),
        .dtb_expected(use_epoch ? epoch_dtb_crc : dtb_expected),
        .writes_drained(writes_drained),
        .image_complete(!use_epoch || all_committed),
        // Invalidate at request presentation; this also breaks the ready path
        // through scan admission when the boot mux applies backpressure.
        .mutation(writer_req_valid),
        .protocol_fault(rx_fault || writer_fault ||
                        (use_verify && verify_fault)),
        .scan_start(use_verify ? wire_verify_scan_start : scan_start),
        .scan_ready(scan_ready),
        .scan_busy(scan_busy),
        .scan_valid(scan_valid),
        .scan_ack(use_verify ? wire_verify_scan_ack : scan_ack),
        .verified(verified), .verified_generation(verified_generation),
        .firmware_actual(firmware_actual), .kernel_actual(kernel_actual),
        .dtb_actual(dtb_actual), .request_valid(scan_req_valid),
        .request_write(unused_scan_req_write), .request_address(scan_req_address),
        .request_data(unused_scan_req_data), .request_mask(unused_scan_req_mask),
        .request_ready(scan_req_ready), .response_valid(scan_resp_valid),
        .response_data(board_resp_data), .sdram_idle(idle),
        .sdram_initialized(initialized), .fault(scan_fault),
        .line_reads(line_reads), .wait_cycles(scan_wait_cycles)
    );

    assign diag_allow = credits == 2'd2 && !scan_busy && !scan_start &&
                        !writer_req_valid && !scan_req_valid && !scan_fault;
    assign writes_drained = credits == 2'd2 && !frame_valid &&
                             !writer_req_valid && !commit_valid;
    assign diag_req_ready = diag_allow && !wire_read_req_valid &&
                            board_req_ready;
    assign wire_read_req_ready = diag_allow && board_req_ready;
    assign writer_req_ready = writer_req_valid && board_req_ready;
    assign scan_req_ready = scan_req_valid && !writer_req_valid && board_req_ready;
    assign board_req_valid = writer_req_valid ||
                             scan_req_valid ||
                             (diag_allow && (wire_read_req_valid || diag_req_valid));
    assign board_req_write = writer_req_valid ? writer_req_write : 1'b0;
    assign board_req_address = writer_req_valid ? writer_req_address :
                               (scan_req_valid ? scan_req_address :
                                (wire_read_req_valid ? wire_read_req_address :
                                 diag_req_address));
    assign board_req_data = writer_req_valid ? writer_req_data : 128'b0;
    assign board_req_mask = writer_req_valid ? writer_req_mask : 16'b0;
    assign scan_resp_valid = board_resp_valid && read_owner_scan_Q1H;
    assign diag_resp_valid = board_resp_valid && !read_owner_scan_Q1H;
    assign diag_resp_data = board_resp_data;
    assign next_read_owner_scan = board_req_valid && board_req_ready &&
                                  !board_req_write ? scan_req_valid :
                                  read_owner_scan_Q1H;
    `N2A_DFF_RST(read_owner_scan_Q1H, next_read_owner_scan, clk, rst)

    // The scaled one-second limits fit the 25-bit gap/stall counters
    `N2A_ASSERT_PARAM(g_engine_clk_scale, (CLK_SCALE >= 1) && (CLK_SCALE <= 2),
                      "n2l_boot_dma_engine: CLK_SCALE is the SoC clock over 12.5 MHz (1 or 2)")

endmodule
