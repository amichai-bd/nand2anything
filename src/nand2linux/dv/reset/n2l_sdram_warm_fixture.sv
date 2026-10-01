// Public-port fixture for the SDRAM command engine's warm-reset handshake
// (issue #88, reset DV "Command-engine park, commit and REINIT"). The
// production n2l_sdram_ctrl alone, no memory controller and no device model:
// the oracle decodes the command pins (CS#, RAS#, CAS#, WE#, A10, the mode
// word, CKE) every cycle, so the REINIT chain and the commit/refresh
// exclusion are checked at the pins, and drives the supervisor side
// (mem_quiesce, commit_pending, reset_commit) directly. No request is ever
// presented (request_valid tied low), so the data bus stays undriven and no
// burst timing is claimed. BOARD_PROFILE selects the 12.5 MHz refresh
// constants (62/97, capture CL-1) the board top passes; the profile values
// are exported so the oracle reads them back instead of duplicating them.
module n2l_sdram_warm_fixture #(
    parameter bit BOARD_PROFILE = 1'b0
) (
    input  logic        clk,
    input  logic        rst,
    input  logic        mem_quiesce,
    input  logic        commit_pending,
    input  logic        reset_commit,
    output logic        request_ready,
    output logic        response_valid,
    output logic        idle,
    output logic        initialized,
    output logic [31:0] refresh_count,
    output logic        memory_safe,
    output logic        reinit_done,
    output logic        engine_ready,
    output logic        dram_cke,
    output logic        dram_cs_n,
    output logic        dram_ras_n,
    output logic        dram_cas_n,
    output logic        dram_we_n,
    output logic [12:0] dram_addr,
    output logic [1:0]  dram_ba,
    // Profile read-back for the oracle
    output logic [31:0] refresh_interval_o,
    output logic [31:0] refresh_deadline_o,
    output logic [31:0] trc_o,
    output logic [31:0] powerup_o,
    output logic [31:0] mode_value_o
);
    localparam int REFRESH_INTERVAL = BOARD_PROFILE ? (12_500_000 / 128000) - 35 : n2l_sdram_pkg::SDRAM_REFRESH_INTERVAL;
    localparam int REFRESH_DEADLINE = BOARD_PROFILE ? (12_500_000 / 128000) : n2l_sdram_pkg::SDRAM_REFRESH_DEADLINE;
    localparam int READ_CAPTURE     = BOARD_PROFILE ? n2l_sdram_pkg::SDRAM_CAS_LATENCY - 1 : n2l_sdram_pkg::SDRAM_READ_CAPTURE;

    logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0] response_data_unused;
    logic        dram_clk_unused;
    logic        dram_dqml_unused;
    logic        dram_dqmh_unused;
    tri   [15:0] dram_dq;

    assign refresh_interval_o = 32'(REFRESH_INTERVAL);
    assign refresh_deadline_o = 32'(REFRESH_DEADLINE);
    assign trc_o              = 32'(n2l_sdram_pkg::SDRAM_TRC);
    assign powerup_o          = 32'(n2l_sdram_pkg::SDRAM_POWERUP_CYCLES);
    assign mode_value_o       = 32'(n2l_sdram_pkg::SDRAM_MODE_VALUE);

    n2l_sdram_ctrl #(
        .REFRESH_INTERVAL (REFRESH_INTERVAL),
        .REFRESH_DEADLINE (REFRESH_DEADLINE),
        .READ_CAPTURE     (READ_CAPTURE)
    ) dut (
        .clk             (clk),
        .rst             (rst),
        .request_valid   (1'b0),
        .request_write   (1'b0),
        .request_address ('0),
        .request_data    ('0),
        .request_mask    ('0),
        .request_ready   (request_ready),
        .response_valid  (response_valid),
        .response_data   (response_data_unused),
        .idle            (idle),
        .initialized     (initialized),
        .refresh_count   (refresh_count),
        .mem_quiesce     (mem_quiesce),
        .commit_pending  (commit_pending),
        .reset_commit    (reset_commit),
        .memory_safe     (memory_safe),
        .reinit_done     (reinit_done),
        .engine_ready    (engine_ready),
        .DRAM_ADDR       (dram_addr),
        .DRAM_BA         (dram_ba),
        .DRAM_CAS_N      (dram_cas_n),
        .DRAM_CKE        (dram_cke),
        .DRAM_CLK        (dram_clk_unused),
        .DRAM_CS_N       (dram_cs_n),
        .DRAM_DQ         (dram_dq),
        .DRAM_DQML       (dram_dqml_unused),
        .DRAM_RAS_N      (dram_ras_n),
        .DRAM_DQMH       (dram_dqmh_unused),
        .DRAM_WE_N       (dram_we_n)
    );

    // No burst is issued: the data payload, device clock, masks and the
    // undriven data bus carry no information here; witnessed explicitly
    logic unused_fixture_fields;
    assign unused_fixture_fields = ^{response_data_unused, dram_clk_unused, dram_dqml_unused, dram_dqmh_unused, dram_dq};
endmodule
