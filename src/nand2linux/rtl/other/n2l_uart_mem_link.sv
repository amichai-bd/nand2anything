`include "src/common/rtl/macros.vh"

// Cold reset starts UNCLAIMED: the common endpoint is discoverable before
// either legacy loader runs. The first forwarded legacy byte owns that boot
// exchange until actual CPU handoff or reset, including interrupted payloads.
// Quiet time never steals a legacy session. Runtime packet boundaries come
// from the existing console/hostbridge mux.
module n2l_uart_mem_link (
    input logic clk, rst,
    input logic runtime, runtime_idle, bench_session, admission_blocked, tx_block,
    input logic [7:0] rx_byte,
    input logic rx_valid, rx_error,
    output logic [7:0] tx_byte,
    output logic tx_valid,
    input logic tx_ready,
    input logic [7:0] project_tx_byte,
    input logic project_tx_valid,
    output logic project_tx_ready,
    output logic [7:0] project_rx_byte,
    output logic project_rx_valid, project_rx_error,
    output logic legacy_owned,
    output logic hold_req,
    input logic held,
    output logic frame_start, frame_abort, header_valid, response_done,
    output logic [7:0] command, response_status,
    output logic req_valid, req_write,
    output logic [31:0] req_address, req_data,
    input logic req_ready, rsp_valid, rsp_error,
    input logic [31:0] rsp_data
);
    logic legacy_q, legacy_d;
    logic down_rx_valid, down_rx_error, down_tx_ready, down_idle, owner;
    logic unused_release, unused_entry;
    logic [31:0] unused_entry_address;
    logic project_allowed;
    assign project_allowed = !admission_blocked && (runtime || !bench_session || legacy_q);
    assign project_rx_valid = down_rx_valid && project_allowed;
    assign project_rx_error = down_rx_error && project_allowed;
    assign project_tx_ready = down_tx_ready && !tx_block;
    assign down_idle = !admission_blocked &&
        (runtime ? runtime_idle : !legacy_q);
    assign legacy_d = runtime ? 1'b0 : legacy_q || project_rx_valid;
    assign legacy_owned = legacy_q;
    `N2A_DFF_ARST_VAL(legacy_q, legacy_d, clk, rst, 1'b0)

    n2a_uart_mem #(
        .PROJECT_ID(32'h206c_326e), .WINDOW_COUNT(2),
        .WINDOWS({32'd6, 32'h0000_4000, 32'h3000_0000,
                  32'd3, 32'h03ff_f000, 32'h8000_1000}),
        .ENTRY_ADDR(32'h8020_0000), .MAX_LENGTH(4096),
        .GAP_CYCLES(25_000_000), .HOLD_TIMEOUT_CYCLES(2_000_000),
        .MEM_TIMEOUT_CYCLES(1_000_000), .LIVE_GAP_CYCLES(64)
    ) u_endpoint (
        .clk_i(clk), .reset_i(rst), .rx_byte_i(rx_byte), .rx_valid_i(rx_valid),
        .rx_error_i(rx_error), .tx_byte_o(tx_byte), .tx_valid_o(tx_valid), .tx_ready_i(tx_ready),
        .down_rx_byte_o(project_rx_byte), .down_rx_valid_o(down_rx_valid),
        .down_rx_error_o(down_rx_error), .down_tx_byte_i(project_tx_byte),
        .down_tx_valid_i(project_tx_valid && !tx_block), .down_tx_ready_o(down_tx_ready),
        .down_idle_i(down_idle), .owner_o(owner), .hold_o(hold_req), .hold_ack_i(held),
        .release_o(unused_release), .entry_valid_o(unused_entry), .entry_addr_o(unused_entry_address),
        .frame_start_o(frame_start), .frame_abort_o(frame_abort), .header_valid_o(header_valid),
        .response_done_o(response_done), .command_o(command), .response_status_o(response_status),
        .mem_req_valid_o(req_valid), .mem_req_ready_i(req_ready), .mem_req_write_o(req_write),
        .mem_req_addr_o(req_address), .mem_req_wdata_o(req_data), .mem_rsp_valid_i(rsp_valid),
        .mem_rsp_rdata_i(rsp_data), .mem_rsp_error_i(rsp_error)
    );
    `N2A_ASSERT_CLOCKED_ARST_FATAL(clk, rst,
        !(legacy_q && !runtime && frame_start), "endpoint stole legacy boot ownership")
    `N2A_ASSERT_CLOCKED_ARST_FATAL(clk, rst,
        !(owner && project_rx_valid), "endpoint frame leaked to project RX")
endmodule
