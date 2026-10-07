// Public-pin SDRAM fixture with the boot-only owner mux before the controller.
module n2l_boot_sdram_board_fixture (
    input  logic         clk,
    input  logic         rst,
    input  logic         verified_release,
    input  logic         request_valid,
    input  logic         request_write,
    input  logic [25:0]  request_address,
    input  logic [127:0] request_data,
    input  logic [15:0]  request_mask,
    input  logic         device_drive,
    input  logic [31:0]  device_data,
    output logic         request_ready,
    output logic         response_valid,
    output logic [127:0] response_data,
    output logic         dma_drained,
    output logic         cpu_run,
    output logic         protocol_fault,
    output logic         idle,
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
    logic ctrl_req_valid, ctrl_req_write, ctrl_req_ready, ctrl_resp_valid;
    logic [25:0] ctrl_req_address;
    logic [127:0] ctrl_req_data, ctrl_resp_data;
    logic [15:0] ctrl_req_mask;
    logic unused_cpu_ready, unused_cpu_resp_valid;
    logic [127:0] unused_cpu_resp_data;

    n2l_boot_sdram_mux u_owner (
        .clk               (clk),
        .rst               (rst),
        .verified_release  (verified_release),
        .cpu_run           (cpu_run),
        .dma_drained       (dma_drained),
        .protocol_fault    (protocol_fault),
        .dma_req_valid     (request_valid),
        .dma_req_write     (request_write),
        .dma_req_address   (request_address),
        .dma_req_data      (request_data),
        .dma_req_mask      (request_mask),
        .dma_req_ready     (request_ready),
        .dma_resp_valid    (response_valid),
        .dma_resp_data     (response_data),
        .cpu_req_valid     (1'b0),
        .cpu_req_write     (1'b0),
        .cpu_req_address   ('0),
        .cpu_req_data      ('0),
        .cpu_req_mask      ('0),
        .cpu_req_ready     (unused_cpu_ready),
        .cpu_resp_valid    (unused_cpu_resp_valid),
        .cpu_resp_data     (unused_cpu_resp_data),
        .ctrl_req_valid    (ctrl_req_valid),
        .ctrl_req_write    (ctrl_req_write),
        .ctrl_req_address  (ctrl_req_address),
        .ctrl_req_data     (ctrl_req_data),
        .ctrl_req_mask     (ctrl_req_mask),
        .ctrl_req_ready    (ctrl_req_ready),
        .ctrl_resp_valid   (ctrl_resp_valid),
        .ctrl_resp_data    (ctrl_resp_data),
        .ctrl_idle         (idle),
        .ctrl_initialized  (initialized)
    );

    n2l_sdram_board_fixture u_board (
        .clk           (clk),
        .rst           (rst),
        .request_valid (ctrl_req_valid),
        .request_write (ctrl_req_write),
        .request_address(ctrl_req_address),
        .request_data  (ctrl_req_data),
        .request_mask  (ctrl_req_mask),
        .device_drive  (device_drive),
        .device_data   (device_data),
        .request_ready (ctrl_req_ready),
        .response_valid(ctrl_resp_valid),
        .response_data (ctrl_resp_data),
        .idle          (idle),
        .initialized   (initialized),
        .refresh_count (refresh_count),
        .dram_addr     (dram_addr),
        .dram_bank     (dram_bank),
        .dram_ras_n    (dram_ras_n),
        .dram_cas_n    (dram_cas_n),
        .dram_we_n     (dram_we_n),
        .dram_cke      (dram_cke),
        .dram_cs_n     (dram_cs_n),
        .dram_clk      (dram_clk),
        .dram_dqm     (dram_dqm),
        .dram_data     (dram_data)
    );
endmodule
