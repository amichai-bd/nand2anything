// Public-port composition fixture for the warm-reset supervisor block
// (issue #88, reset DV "Warm-reset supervisor block"). The packed
// t_mem_word_req requests are unpacked into plain ports so the cocotb oracle
// drives one core Q103H word request and one host word request per cycle;
// every platform handshake input is a plain port the test stubs (no SoC,
// no SDRAM engine: the engine handshake is the Python model's contract).
// The bounds are DV-sized and exported so the oracle asserts agreement
// instead of duplicating the numbers silently.
module n2l_warm_reset_fixture (
    input  logic        clk,
    input  logic        rst_cold,
    input  logic        ready_Q103H,
    input  logic        core_wr_en,
    input  logic        core_rd_en,
    input  logic [31:0] core_word_idx,
    input  logic [3:0]  core_lane_wr_en,
    input  logic [31:0] core_wr_word,
    input  logic        host_wr_en,
    input  logic        host_rd_en,
    input  logic [31:0] host_word_idx,
    input  logic [3:0]  host_lane_wr_en,
    input  logic [31:0] host_wr_word,
    output logic [31:0] rd_word_Q104H,
    output logic [31:0] host_rd_word,
    input  logic        cold_ready,
    output logic        quiesce_req,
    input  logic        producers_stopped,
    output logic        mem_quiesce,
    output logic        commit_pending,
    input  logic        memory_safe,
    output logic        reset_commit,
    output logic        rst_warm,
    input  logic        reinit_done,
    output logic        epoch_blocked,
    output logic        warm_failed,
    output logic        warm_busy,
    // DV-sized bounds of this composition, read back by the oracle
    output logic [31:0] quiesce_bound_o,
    output logic [31:0] safe_bound_o,
    output logic [31:0] reset_pulse_o,
    output logic [31:0] reinit_bound_o,
    output logic [31:0] ready_bound_o
);
    localparam int unsigned QUIESCE_BOUND = 8;
    localparam int unsigned SAFE_BOUND    = 8;
    localparam int unsigned RESET_PULSE   = 4;
    localparam int unsigned REINIT_BOUND  = 16;
    localparam int unsigned READY_BOUND   = 16;

    n2l_pkg::t_mem_word_req req_Q103H;
    n2l_pkg::t_mem_word_req host_req;

    always_comb begin
        req_Q103H = '{rd_en: core_rd_en, wr_en: core_wr_en, word_idx: core_word_idx,
                      lane_wr_en: core_lane_wr_en, wr_word: core_wr_word};
        host_req  = '{rd_en: host_rd_en, wr_en: host_wr_en, word_idx: host_word_idx,
                      lane_wr_en: host_lane_wr_en, wr_word: host_wr_word};
    end

    assign quiesce_bound_o = 32'(QUIESCE_BOUND);
    assign safe_bound_o    = 32'(SAFE_BOUND);
    assign reset_pulse_o   = 32'(RESET_PULSE);
    assign reinit_bound_o  = 32'(REINIT_BOUND);
    assign ready_bound_o   = 32'(READY_BOUND);

    n2l_warm_reset #(
        .QUIESCE_BOUND_CYCLES (QUIESCE_BOUND),
        .SAFE_BOUND_CYCLES    (SAFE_BOUND),
        .RESET_PULSE_CYCLES   (RESET_PULSE),
        .REINIT_BOUND_CYCLES  (REINIT_BOUND),
        .READY_BOUND_CYCLES   (READY_BOUND)
    ) dut (
        .clk               (clk),
        .rst_cold          (rst_cold),
        .ready_Q103H       (ready_Q103H),
        .req_Q103H         (req_Q103H),
        .host_req          (host_req),
        .rd_word_Q104H     (rd_word_Q104H),
        .host_rd_word      (host_rd_word),
        .cold_ready        (cold_ready),
        .quiesce_req       (quiesce_req),
        .producers_stopped (producers_stopped),
        .mem_quiesce       (mem_quiesce),
        .commit_pending    (commit_pending),
        .memory_safe       (memory_safe),
        .reset_commit      (reset_commit),
        .rst_warm          (rst_warm),
        .reinit_done       (reinit_done),
        .epoch_blocked     (epoch_blocked),
        .warm_failed       (warm_failed),
        .warm_busy         (warm_busy)
    );
endmodule
