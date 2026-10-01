// The command-engine warm-reset fixture with the DE10-Lite 12.5 MHz refresh
// profile (62/97, capture CL-1), as n2l_de10_lite passes it (issue #88).
module n2l_sdram_warm_board_fixture (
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
    output logic [31:0] refresh_interval_o,
    output logic [31:0] refresh_deadline_o,
    output logic [31:0] trc_o,
    output logic [31:0] powerup_o,
    output logic [31:0] mode_value_o
);
    n2l_sdram_warm_fixture #(.BOARD_PROFILE (1'b1)) u_profile (
        .clk (clk), .rst (rst), .mem_quiesce (mem_quiesce), .commit_pending (commit_pending), .reset_commit (reset_commit),
        .request_ready (request_ready), .response_valid (response_valid), .idle (idle), .initialized (initialized),
        .refresh_count (refresh_count), .memory_safe (memory_safe), .reinit_done (reinit_done), .engine_ready (engine_ready),
        .dram_cke (dram_cke), .dram_cs_n (dram_cs_n), .dram_ras_n (dram_ras_n), .dram_cas_n (dram_cas_n), .dram_we_n (dram_we_n),
        .dram_addr (dram_addr), .dram_ba (dram_ba),
        .refresh_interval_o (refresh_interval_o), .refresh_deadline_o (refresh_deadline_o), .trc_o (trc_o),
        .powerup_o (powerup_o), .mode_value_o (mode_value_o)
    );
endmodule
