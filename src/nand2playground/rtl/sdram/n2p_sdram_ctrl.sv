// nand2playground SDR SDRAM baseline controller. Adapted from this repository's
// src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv at local-N2P-01's base revision.
// MAFIA ancestry and MIT notice: src/nand2playground/LICENSE-MAFIA.
//----------------------------------------------------------
// 1. Power-up initialisation: the 200 us wait, PRECHARGE ALL, eight
//    REFRESHes, the mode register (CL2, sequential, BL8).
// 2. Periodic refresh: request_ready drops at the interval and the sequencer
//    refreshes when it returns to IDLE (the deadline is asserted).
// 3. One captured 16-byte line operation at a time: ACTIVATE, an eight-beat
//    READ burst captured into response_data, or an eight-beat WRITE burst
//    with per-beat byte masks on DQML/DQMH, then PRECHARGE.
// 4. Commands change on the controller's rising edge and the device samples
//    them half a cycle later on DRAM_CLK = ~clk; read data driven by the
//    device at its edge is captured at the controller's next rising edge.
// 5. Warm reset (#88, wiki/src/nand2linux/reset/MAS.md): from IDLE, mem_quiesce
//    parks the engine in SAFE_HOLD (banks closed, refresh still serviced,
//    mandatory at age R = REFRESH_DEADLINE - (tRC + 2), optional deferred
//    while commit_pending). The registered offer memory_safe(t+1) =
//    SAFE_HOLD(t) && commit_pending(t) && age(t) + 2 < R && !reset_commit(t)
//    guarantees no mandatory refresh is due while the supervisor's one-cycle
//    reset_commit is consumed; the commit starts REINIT (PRECHARGE ALL, tRP,
//    eight REFRESH/tRC, MODE, tMRD: the cold chain without the power-up wait)
//    with CKE and CS# ownership kept. reinit_done pulses when REINIT returns
//    to IDLE; engine_ready is the first IDLE after any (re)initialisation.
//    This module keeps the cold reset only: it is never reset mid-burst.
//----------------------------------------------------------
// Adapted from src/rtl/mafia/sdram/mafia_sdram_ctrl.sv: the same phases,
// constants, and pins; adds the byte mask, `initialized`, `refresh_count`,
// and takes the read-capture offset from the package
// (MAS_memory_controller.md "MAFIA Adaptation"). Fixed cycle counts; #52
// runs them at 25 MHz on the board.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2p_sdram_ctrl #(
    // Refresh scheduling in clocks: the package holds the 25 MHz simulation
    // profile; the board derives both from its SoC clock (#52,
    // n2l-de10-lite.md "Clocks": 8192 rows in 64 ms = clock / 128000 cycles
    // between refreshes at most)
    parameter int REFRESH_INTERVAL = n2p_sdram_pkg::SDRAM_REFRESH_INTERVAL,
    parameter int REFRESH_DEADLINE = n2p_sdram_pkg::SDRAM_REFRESH_DEADLINE,
    // Beats after the READ command at which the first data beat is sampled.
    // The package value (CL = 2) matches n2l_sdram_model; the DE10-Lite part
    // returns the first beat one device cycle earlier (JEDEC: data is valid
    // *by* edge n + CL, driven after edge n + CL - 1), so the board passes
    // CL - 1 (#52 bench finding, n2l-de10-lite.md "SDRAM PHY And Timing").
    parameter int READ_CAPTURE     = n2p_sdram_pkg::SDRAM_READ_CAPTURE
)
(
    input  logic                                      clk,
    input  logic                                      rst,

    // One line operation, captured when request_ready
    input  logic                                      request_valid,
    input  logic                                      request_write,
    input  logic [n2p_sdram_pkg::SDRAM_ADDR_W-1:0]    request_address,
    input  logic [n2p_sdram_pkg::SDRAM_LINE_W-1:0]    request_data,
    input  logic [n2p_sdram_pkg::SDRAM_MASK_W-1:0]    request_mask,
    output logic                                      request_ready,
    output logic                                      response_valid,
    output logic [n2p_sdram_pkg::SDRAM_LINE_W-1:0]    response_data,
    output logic                                      idle,
    output logic                                      initialized,
    // REFRESH commands issued after initialisation (DV counter; a port
    // because Quartus does not resolve hierarchical references, #52)
    output logic [31:0]                               refresh_count,

    // Warm-reset handshake (#88): park request, refresh deferral, the
    // one-cycle commit, the registered safe offer, REINIT completion and
    // the readiness level the supervisor's cold_ready ANDs
    input  logic                                      mem_quiesce,
    input  logic                                      commit_pending,
    input  logic                                      reset_commit,
    output logic                                      memory_safe,
    output logic                                      reinit_done,
    output logic                                      engine_ready,

    // Device pins (DE10-Lite names)
    output logic [12:0]                               DRAM_ADDR,
    output logic [1:0]                                DRAM_BA,
    output logic                                      DRAM_CAS_N,
    output logic                                      DRAM_CKE,
    output logic                                      DRAM_CLK,
    output logic                                      DRAM_CS_N,
    inout  tri   [n2p_sdram_pkg::SDRAM_DATA_W-1:0]    DRAM_DQ,
    output logic                                      DRAM_DQML,
    output logic                                      DRAM_RAS_N,
    output logic                                      DRAM_DQMH,
    output logic                                      DRAM_WE_N
);

    n2p_sdram_pkg::t_sdram_state   state_Q1H;
    n2p_sdram_pkg::t_sdram_state   next_state;
    n2p_sdram_pkg::t_sdram_command command;
    logic           drive_data;
    logic [n2p_sdram_pkg::SDRAM_DATA_W-1:0] write_beat;
    logic           mask_low;
    logic           mask_high;
    logic [2:0]     beat_index;
    logic           refresh_issued;
    logic           memory_safe_d;
    logic           safe_age_margin;

    // Last age at which a refresh can still start and finish inside the
    // deadline; the offer needs two more cycles of margin (offer, commit)
    localparam int SAFE_HOLD_R = REFRESH_DEADLINE - (n2p_sdram_pkg::SDRAM_TRC + 2);

    `N2A_ASSERT_PARAM(g_safe_hold_margin, REFRESH_INTERVAL < SAFE_HOLD_R - 2,
        "n2p_sdram_ctrl REFRESH_INTERVAL must leave the SAFE_HOLD offer margin")

    `N2A_DFF_RST(state_Q1H, next_state, clk, rst)

    assign idle          = !rst && (state_Q1H.phase == n2p_sdram_pkg::SDRAM_IDLE);
    assign initialized   = !rst && state_Q1H.initialized;
    assign request_ready = idle && (state_Q1H.refresh_age < 8'(REFRESH_INTERVAL));
    assign response_valid = !rst && (state_Q1H.phase == n2p_sdram_pkg::SDRAM_COMPLETE) && !state_Q1H.write;
    assign response_data  = state_Q1H.read_data;
    assign engine_ready   = !rst && state_Q1H.ready && (state_Q1H.phase != n2p_sdram_pkg::SDRAM_SAFE_HOLD);
    // The tMRD wait of a REINIT chain ends: back in IDLE next cycle
    assign reinit_done    = !rst && state_Q1H.reinit && (state_Q1H.phase == n2p_sdram_pkg::SDRAM_WAIT) &&
                            (state_Q1H.count == '0) && (state_Q1H.after_wait == n2p_sdram_pkg::SDRAM_IDLE);
    // Registered safe offer (the recurrence of the reset MAS): both the offer
    // and the supervisor's commit sample the pending intent
    assign safe_age_margin = (32'(state_Q1H.refresh_age) + 32'd2) < 32'(SAFE_HOLD_R);
    assign memory_safe_d   = (state_Q1H.phase == n2p_sdram_pkg::SDRAM_SAFE_HOLD) && commit_pending &&
                             safe_age_margin && !reset_commit;
    `N2A_DFF_RST(memory_safe, memory_safe_d, clk, rst)

    // Pins: the device samples half a cycle after the command changes
    assign DRAM_CLK  = ~clk;
    assign DRAM_CKE  = !rst;
    assign DRAM_CS_N = rst;
    assign {DRAM_RAS_N, DRAM_CAS_N, DRAM_WE_N} = command;
    // Byte masks: everything masked before initialisation; during a write
    // beat the operation's mask for that beat; unmasked otherwise (reads)
    assign beat_index = state_Q1H.count[2:0];
    assign mask_low   = drive_data ? !state_Q1H.mask[{beat_index, 1'b0}] : 1'b0;
    assign mask_high  = drive_data ? !state_Q1H.mask[{beat_index, 1'b1}] : 1'b0;
    assign DRAM_DQML  = !state_Q1H.initialized || mask_low;
    assign DRAM_DQMH  = !state_Q1H.initialized || mask_high;
    assign DRAM_DQ    = (drive_data && !rst) ? write_beat : {n2p_sdram_pkg::SDRAM_DATA_W{1'bz}};

    // Refreshes after initialisation (the eight of the power-up excluded)
    assign refresh_issued = (state_Q1H.phase == n2p_sdram_pkg::SDRAM_REFRESH) ||
                            ((state_Q1H.phase == n2p_sdram_pkg::SDRAM_SAFE_HOLD) &&
                             (command == n2p_sdram_pkg::SDRAM_REFRESH_CMD));
    logic [31:0] refresh_count_next;
    assign refresh_count_next = refresh_count + 32'(refresh_issued);
    `N2A_DFF_RST(refresh_count, refresh_count_next, clk, rst)

    always_comb begin
        next_state = state_Q1H;
        command    = n2p_sdram_pkg::SDRAM_NOP_CMD;
        DRAM_ADDR  = '0;
        DRAM_BA    = state_Q1H.address[n2p_sdram_pkg::SDRAM_ADDR_W-1 -: n2p_sdram_pkg::SDRAM_BANK_W];
        drive_data = 1'b0;
        write_beat = '0;
        // Age since the last refresh, saturating
        if (state_Q1H.initialized && (state_Q1H.refresh_age != 8'hff))
            next_state.refresh_age = state_Q1H.refresh_age + 1'b1;

        case (state_Q1H.phase)
            // Power-up wait before the first command
            n2p_sdram_pkg::SDRAM_POWERUP: begin
                if (state_Q1H.count == 13'(n2p_sdram_pkg::SDRAM_POWERUP_CYCLES - 1)) begin
                    next_state.count = '0;
                    next_state.phase = n2p_sdram_pkg::SDRAM_INIT_PRECHARGE;
                end else begin
                    next_state.count = state_Q1H.count + 1'b1;
                end
            end
            // PRECHARGE ALL (A10 set), then tRP
            n2p_sdram_pkg::SDRAM_INIT_PRECHARGE,
            n2p_sdram_pkg::SDRAM_PRECHARGE: begin
                command       = n2p_sdram_pkg::SDRAM_PRECHARGE_CMD;
                DRAM_ADDR[10] = 1'b1;
                next_state.count      = 13'(n2p_sdram_pkg::SDRAM_TRP - 1);
                next_state.phase      = n2p_sdram_pkg::SDRAM_WAIT;
                next_state.after_wait = state_Q1H.initialized ? n2p_sdram_pkg::SDRAM_COMPLETE : n2p_sdram_pkg::SDRAM_INIT_REFRESH;
            end
            // REFRESH, then tRC; eight of them during initialisation
            n2p_sdram_pkg::SDRAM_INIT_REFRESH,
            n2p_sdram_pkg::SDRAM_REFRESH: begin
                command = n2p_sdram_pkg::SDRAM_REFRESH_CMD;
                next_state.refresh_age = '0;
                next_state.count       = 13'(n2p_sdram_pkg::SDRAM_TRC - 1);
                next_state.phase       = n2p_sdram_pkg::SDRAM_WAIT;
                // A refresh taken while parked returns to SAFE_HOLD
                next_state.after_wait  = state_Q1H.parked ? n2p_sdram_pkg::SDRAM_SAFE_HOLD : n2p_sdram_pkg::SDRAM_IDLE;
                if (!state_Q1H.initialized) begin
                    next_state.init_refreshes = state_Q1H.init_refreshes + 1'b1;
                    next_state.after_wait = (state_Q1H.init_refreshes == 4'd7) ? n2p_sdram_pkg::SDRAM_MODE : n2p_sdram_pkg::SDRAM_INIT_REFRESH;
                end
            end
            // Mode register, then tMRD
            n2p_sdram_pkg::SDRAM_MODE: begin
                command   = n2p_sdram_pkg::SDRAM_MODE_CMD;
                DRAM_ADDR = n2p_sdram_pkg::SDRAM_MODE_VALUE;
                DRAM_BA   = '0;
                next_state.count       = 13'(n2p_sdram_pkg::SDRAM_TMRD - 1);
                next_state.phase       = n2p_sdram_pkg::SDRAM_WAIT;
                next_state.after_wait  = n2p_sdram_pkg::SDRAM_IDLE;
                next_state.initialized = 1'b1;
                next_state.refresh_age = '0;
            end
            // Countdown between commands
            n2p_sdram_pkg::SDRAM_WAIT: begin
                if (state_Q1H.count == '0) begin
                    next_state.phase = state_Q1H.after_wait;
                    // Reaching IDLE completes a cold or warm initialisation
                    if (state_Q1H.after_wait == n2p_sdram_pkg::SDRAM_IDLE) begin
                        next_state.ready  = 1'b1;
                        next_state.reinit = 1'b0;
                    end
                end else begin
                    next_state.count = state_Q1H.count - 1'b1;
                end
            end
            // Refresh first when due, else capture an operation
            n2p_sdram_pkg::SDRAM_IDLE: begin
                next_state.count = '0;
                if (!request_ready) begin
                    next_state.phase = n2p_sdram_pkg::SDRAM_REFRESH;
                end else if (mem_quiesce) begin
                    // Park only from IDLE: an accepted operation always finishes
                    next_state.phase  = n2p_sdram_pkg::SDRAM_SAFE_HOLD;
                    next_state.parked = 1'b1;
                end else if (request_valid) begin
                    next_state.address    = request_address;
                    next_state.write      = request_write;
                    next_state.mask       = request_mask;
                    next_state.write_data = request_data;
                    next_state.read_data  = '0;
                    next_state.phase      = n2p_sdram_pkg::SDRAM_ACTIVATE;
                end
            end
            // Open the row, then tRCD
            n2p_sdram_pkg::SDRAM_ACTIVATE: begin
                command   = n2p_sdram_pkg::SDRAM_ACTIVATE_CMD;
                DRAM_ADDR = state_Q1H.address[n2p_sdram_pkg::SDRAM_ADDR_W-n2p_sdram_pkg::SDRAM_BANK_W-1 -: n2p_sdram_pkg::SDRAM_ROW_W];
                next_state.phase      = n2p_sdram_pkg::SDRAM_WAIT;
                next_state.after_wait = state_Q1H.write ? n2p_sdram_pkg::SDRAM_WRITE : n2p_sdram_pkg::SDRAM_READ;
                next_state.count      = 13'(n2p_sdram_pkg::SDRAM_TRCD - 1);
            end
            // READ at count 0; beats land from SDRAM_READ_CAPTURE on
            n2p_sdram_pkg::SDRAM_READ: begin
                DRAM_ADDR[n2p_sdram_pkg::SDRAM_COL_W-1:0] = state_Q1H.address[n2p_sdram_pkg::SDRAM_COL_W:1];
                if (state_Q1H.count == '0) command = n2p_sdram_pkg::SDRAM_READ_CMD;
                if (state_Q1H.count >= 13'(READ_CAPTURE))
                    next_state.read_data[(int'(state_Q1H.count) - READ_CAPTURE) * n2p_sdram_pkg::SDRAM_DATA_W +: n2p_sdram_pkg::SDRAM_DATA_W] = DRAM_DQ;
                if (state_Q1H.count == 13'(READ_CAPTURE + n2p_sdram_pkg::SDRAM_BURST_BEATS - 1)) begin
                    next_state.phase = n2p_sdram_pkg::SDRAM_PRECHARGE;
                    next_state.count = '0;
                end else begin
                    next_state.count = state_Q1H.count + 1'b1;
                end
            end
            // WRITE at count 0 with beat 0; beats 1..7 follow, masks per beat
            n2p_sdram_pkg::SDRAM_WRITE: begin
                DRAM_ADDR[n2p_sdram_pkg::SDRAM_COL_W-1:0] = state_Q1H.address[n2p_sdram_pkg::SDRAM_COL_W:1];
                if (state_Q1H.count == '0) command = n2p_sdram_pkg::SDRAM_WRITE_CMD;
                drive_data = 1'b1;
                write_beat = state_Q1H.write_data[state_Q1H.count * n2p_sdram_pkg::SDRAM_DATA_W +: n2p_sdram_pkg::SDRAM_DATA_W];
                if (state_Q1H.count == 13'(n2p_sdram_pkg::SDRAM_BURST_BEATS - 1)) begin
                    next_state.phase = n2p_sdram_pkg::SDRAM_RECOVERY;
                    next_state.count = 13'(n2p_sdram_pkg::SDRAM_TWR - 1);
                end else begin
                    next_state.count = state_Q1H.count + 1'b1;
                end
            end
            // tWR before the precharge
            n2p_sdram_pkg::SDRAM_RECOVERY: begin
                if (state_Q1H.count == '0) next_state.phase = n2p_sdram_pkg::SDRAM_PRECHARGE;
                else                       next_state.count = state_Q1H.count - 1'b1;
            end
            // Parked (#88): commit first, then a mandatory refresh, then an
            // optional refresh only without pending intent, else hold; the
            // offer margin makes commit and mandatory refresh exclusive
            n2p_sdram_pkg::SDRAM_SAFE_HOLD: begin
                next_state.count = '0;
                if (reset_commit) begin
                    // REINIT: the cold initialisation chain from PRECHARGE ALL,
                    // no power-up wait; clock, CKE and CS# ownership are kept
                    next_state.phase          = n2p_sdram_pkg::SDRAM_INIT_PRECHARGE;
                    next_state.initialized    = 1'b0;
                    next_state.init_refreshes = '0;
                    next_state.refresh_age    = '0;
                    next_state.parked         = 1'b0;
                    next_state.ready          = 1'b0;
                    next_state.reinit         = 1'b1;
                end else if ((32'(state_Q1H.refresh_age) >= 32'(SAFE_HOLD_R)) ||
                             ((state_Q1H.refresh_age >= 8'(REFRESH_INTERVAL)) && !commit_pending)) begin
                    // The parked contract emits the command at this age,
                    // not one cycle later through the ordinary dispatch phase.
                    command                = n2p_sdram_pkg::SDRAM_REFRESH_CMD;
                    next_state.refresh_age = '0;
                    next_state.count       = 13'(n2p_sdram_pkg::SDRAM_TRC - 1);
                    next_state.phase       = n2p_sdram_pkg::SDRAM_WAIT;
                    next_state.after_wait  = n2p_sdram_pkg::SDRAM_SAFE_HOLD;
                end else if (!mem_quiesce) begin
                    next_state.phase  = n2p_sdram_pkg::SDRAM_IDLE;
                    next_state.parked = 1'b0;
                end
            end
            // One cycle: response_valid for a read
            n2p_sdram_pkg::SDRAM_COMPLETE: next_state.phase = n2p_sdram_pkg::SDRAM_IDLE;
            default: next_state = '0;
        endcase
    end

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR(sdram_line_aligned, clk, rst,
                 (request_valid && request_ready) |-> (request_address[3:0] == 4'b0))
    `N2A_ASSERT_ERROR(sdram_refresh_deadline, clk, rst,
                 !state_Q1H.initialized || (state_Q1H.refresh_age <= 8'(REFRESH_DEADLINE)))
    `N2A_ASSERT_ERROR_KNOWN(sdram_accepted_payload_known, clk, rst,
                       (request_valid && request_ready) ? {request_write, request_address, request_mask} : '0)
    `N2A_ASSERT_ERROR_KNOWN(sdram_phase_known, clk, rst, state_Q1H.phase)
    // A write beat drives known data on every unmasked byte
    `N2A_ASSERT_ERROR(sdram_write_beat_known, clk, rst,
                 drive_data |-> (!$isunknown(write_beat[7:0]) || mask_low) &&
                                (!$isunknown(write_beat[15:8]) || mask_high))
    // Warm reset (#88): the commit is consumed only while parked, after a
    // sampled pending-qualified offer, never on a refresh edge or at an age
    // where a mandatory refresh is due; the offer describes the previous
    // cycle's parked state; REINIT never answers an old read
    `N2A_ASSERT_ERROR(sdram_commit_only_parked, clk, rst,
                 reset_commit |-> ((state_Q1H.phase == n2p_sdram_pkg::SDRAM_SAFE_HOLD) &&
                                   $past(memory_safe) && $past(commit_pending)))
    `N2A_ASSERT_ERROR_NEVER(sdram_commit_with_refresh, clk, rst,
                       reset_commit && ((command == n2p_sdram_pkg::SDRAM_REFRESH_CMD) ||
                                        (32'(state_Q1H.refresh_age) >= 32'(SAFE_HOLD_R))))
    `N2A_ASSERT_ERROR(sdram_safe_offer_invariant, clk, rst,
                 memory_safe |-> $past((state_Q1H.phase == n2p_sdram_pkg::SDRAM_SAFE_HOLD) && safe_age_margin))
    `N2A_ASSERT_ERROR(sdram_mandatory_refresh_not_deferred, clk, rst,
                 ((state_Q1H.phase == n2p_sdram_pkg::SDRAM_SAFE_HOLD) &&
                  (32'(state_Q1H.refresh_age) >= 32'(SAFE_HOLD_R))) |-> (command == n2p_sdram_pkg::SDRAM_REFRESH_CMD))
    `N2A_ASSERT_ERROR_NEVER(sdram_response_during_reinit, clk, rst, state_Q1H.reinit && response_valid)
    `N2A_ASSERT_ERROR_NEVER(sdram_request_accepted_parked, clk, rst,
                       (state_Q1H.phase == n2p_sdram_pkg::SDRAM_SAFE_HOLD) && request_ready)

endmodule
