// #312 Quartus feasibility copy: DQ out/OE and DQ in pass through I/O registers.
// nand2linux SDR SDRAM controller (platform/MAS.md "SDRAM command sequencer")
//----------------------------------------------------------
// 1. Power-up initialisation: the 200 us wait, PRECHARGE ALL, eight
//    REFRESHes, the mode register (CL2, sequential, BL8).
// 2. Periodic refresh: request_ready drops at the interval and the sequencer
//    refreshes when it returns to IDLE (the deadline is asserted); an IDLE
//    engine with nothing to do refreshes early (opportunistic refresh).
// 3. One captured 16-byte line operation at a time, closed row:
//    ACTIVATE, the column command exactly tRCD later, then
//    - READ: PRECHARGE ALL at READ + BL inside the capture window; the
//      response (COMPLETE) follows the last captured beat;
//    - WRITE: eight beats with per-beat DQML/DQMH masks, PRECHARGE ALL
//      exactly tWR after the last beat.
//    The next operation is captured at IDLE, in a read's COMPLETE cycle or
//    in a write's PRECHARGE cycle; its ACTIVATE then meets tRP exactly.
// 4. Commands change on the controller's rising edge and the device samples
//    them half a cycle later on DRAM_CLK = ~clk; read data driven by the
//    device at its edge is captured at the controller's next rising edge.
// 5. Warm reset (wiki/src/nand2linux/reset/MAS.md): from IDLE, mem_quiesce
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
// Beyond the phases above the controller drives the per-beat byte mask and
// reports `initialized` and `refresh_count`; the read-capture offset comes
// from the package (platform/MAS.md "SDRAM command sequencer"). Fixed cycle
// counts, run at 25 MHz on the board.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_sdram_ctrl #(
    // Refresh scheduling in clocks: the package holds the 25 MHz simulation
    // profile; the board derives both from its SoC clock
    // (fpga/DE2-115.md: 8192 rows in 64 ms = clock / 128000 cycles
    // between refreshes at most)
    parameter int REFRESH_INTERVAL = n2l_sdram_pkg::SDRAM_REFRESH_INTERVAL,
    parameter int REFRESH_DEADLINE = n2l_sdram_pkg::SDRAM_REFRESH_DEADLINE,
    // Beats after the READ command at which the first data beat is sampled.
    // The package value (CL = 2) matches n2l_sdram_model; the board part
    // returns the first beat one device cycle earlier (JEDEC: data is valid
    // *by* edge n + CL, driven after edge n + CL - 1), so the board passes
    // CL - 1 (bench finding, fpga/DE2-115.md "SDRAM").
    parameter int READ_CAPTURE     = n2l_sdram_pkg::SDRAM_READ_CAPTURE,
    // #312 study: the data-bus width (16: BL8 per line, 32: BL4 per line)
    // and the device timing profile in cycles of this controller's clock
    parameter int DQ_W             = n2l_sdram_pkg::SDRAM_DATA_W,
    parameter int TRCD             = n2l_sdram_pkg::SDRAM_TRCD,
    parameter int TRP              = n2l_sdram_pkg::SDRAM_TRP,
    parameter int TRC              = n2l_sdram_pkg::SDRAM_TRC,
    parameter int TWR              = n2l_sdram_pkg::SDRAM_TWR,
    parameter int TMRD             = n2l_sdram_pkg::SDRAM_TMRD,
    parameter int POWERUP_CYCLES   = n2l_sdram_pkg::SDRAM_POWERUP_CYCLES,
    parameter int EARLY_MARGIN     = n2l_sdram_pkg::SDRAM_REFRESH_EARLY_MARGIN,
    // #312 study: cycles between the last captured beat and the response
    // (an I/O capture register re-timed into this domain: the 50 MHz board
    // capture cannot use the half-cycle scheme, n2d fpga/MAS.md)
    parameter int READ_EXTRA       = 0
)
(
    input  logic                                      clk,
    input  logic                                      rst,

    // One line operation, captured when request_ready
    input  logic                                      request_valid,
    input  logic                                      request_write,
    input  logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0]    request_address,
    input  logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    request_data,
    input  logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0]    request_mask,
    output logic                                      request_ready,
    output logic                                      response_valid,
    output logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    response_data,
    output logic                                      idle,
    output logic                                      initialized,
    // REFRESH commands issued after initialisation (DV counter; a port
    // because Quartus does not resolve hierarchical references)
    output logic [31:0]                               refresh_count,

    // Warm-reset handshake: park request, refresh deferral, the
    // one-cycle commit, the registered safe offer, REINIT completion and
    // the readiness level the supervisor's cold_ready ANDs
    input  logic                                      mem_quiesce,
    input  logic                                      commit_pending,
    input  logic                                      reset_commit,
    output logic                                      memory_safe,
    output logic                                      reinit_done,
    output logic                                      engine_ready,

    // Device pins (Terasic DRAM_* names)
    output logic [12:0]                               DRAM_ADDR,
    output logic [1:0]                                DRAM_BA,
    output logic                                      DRAM_CAS_N,
    output logic                                      DRAM_CKE,
    output logic                                      DRAM_CLK,
    output logic                                      DRAM_CS_N,
    inout  tri   [DQ_W-1:0]                           DRAM_DQ,
    // #312 study: DQM of the upper x16 chip (held high on a 16-bit bus)
    output logic [1:0]                                DRAM_DQM_HI,
    output logic                                      DRAM_DQML,
    output logic                                      DRAM_RAS_N,
    output logic                                      DRAM_DQMH,
    output logic                                      DRAM_WE_N
);

    n2l_sdram_pkg::t_sdram_state   state_Q1H;
    n2l_sdram_pkg::t_sdram_state   next_state;
    n2l_sdram_pkg::t_sdram_command command;
    logic           drive_data;
    localparam int BEATS = n2l_sdram_pkg::SDRAM_LINE_W / DQ_W;
    localparam int BEAT_BYTES = DQ_W / 8;
    // Mode register: CL2, sequential, burst length 8 (BL8) or 4 (BL4)
    localparam logic [12:0] MODE_VALUE = (BEATS == 8) ? n2l_sdram_pkg::SDRAM_MODE_VALUE : 13'h022;
    logic [DQ_W-1:0] write_beat;
    logic           mask_low;
    logic           mask_high;
    logic [1:0]     mask_hi;
    logic [2:0]     beat_index;
    logic           refresh_issued;
    logic           memory_safe_d;
    logic           safe_age_margin;
    logic           capture_point;
    logic           take;

    // Last age at which a refresh can still start and finish inside the
    // deadline; the offer needs two more cycles of margin (offer, commit)
    localparam int SAFE_HOLD_R = REFRESH_DEADLINE - (TRC + 2);

    `N2A_ASSERT_PARAM(g_safe_hold_margin, REFRESH_INTERVAL < SAFE_HOLD_R - 2,
        "n2l_sdram_ctrl REFRESH_INTERVAL must leave the SAFE_HOLD offer margin")

    // An idle engine refreshes early from this age (opportunistic refresh)
    localparam int REFRESH_EARLY = REFRESH_INTERVAL - EARLY_MARGIN;

    // The sequencer's exact spacings need these lower bounds: one WAIT cycle
    // after ACTIVATE, RECOVERY and a write's PRECHARGE; the read PRECHARGE
    // (at READ + BL) inside the capture window; tRP met by a capture in the
    // response cycle (READ + READ_CAPTURE + BL + 1 >= READ + BL + tRP)
    `N2A_ASSERT_PARAM(g_sequencer_spacing,
        (TRCD >= 1) && (TRP >= 1) &&
        (TWR >= 2) && ((BEATS == 8) || (BEATS == 4)) && (READ_CAPTURE >= 1) &&
        (READ_CAPTURE + 1 >= TRP) &&
        (REFRESH_EARLY > 0) && (REFRESH_EARLY < REFRESH_INTERVAL),
        "n2l_sdram_ctrl timing profile violates the sequencer spacing bounds")

    `N2A_DFF_RST(state_Q1H, next_state, clk, rst)

    assign idle          = !rst && (state_Q1H.phase == n2l_sdram_pkg::SDRAM_IDLE);
    assign initialized   = !rst && state_Q1H.initialized;
    // Capture points (platform/MAS.md "SDRAM command sequencer"): IDLE, a
    // read's response cycle (COMPLETE) and a write's PRECHARGE cycle; the
    // previous operation is complete at every one of them, and none is
    // offered once the refresh interval has elapsed
    assign capture_point = (state_Q1H.phase == n2l_sdram_pkg::SDRAM_IDLE) ||
                           ((state_Q1H.phase == n2l_sdram_pkg::SDRAM_COMPLETE) && !state_Q1H.write) ||
                           ((state_Q1H.phase == n2l_sdram_pkg::SDRAM_PRECHARGE) && state_Q1H.write &&
                            state_Q1H.initialized);
    assign request_ready = !rst && capture_point && (state_Q1H.refresh_age < 11'(REFRESH_INTERVAL));
    assign take          = request_valid && request_ready && !mem_quiesce;
    assign response_valid = !rst && (state_Q1H.phase == n2l_sdram_pkg::SDRAM_COMPLETE) && !state_Q1H.write;
    assign response_data  = state_Q1H.read_data;
    assign engine_ready   = !rst && state_Q1H.ready && (state_Q1H.phase != n2l_sdram_pkg::SDRAM_SAFE_HOLD);
    // The tMRD wait of a REINIT chain ends: back in IDLE next cycle
    assign reinit_done    = !rst && state_Q1H.reinit && (state_Q1H.phase == n2l_sdram_pkg::SDRAM_WAIT) &&
                            (state_Q1H.count == '0) && (state_Q1H.after_wait == n2l_sdram_pkg::SDRAM_IDLE);
    // Registered safe offer (the recurrence of the reset MAS): both the offer
    // and the supervisor's commit sample the pending intent
    assign safe_age_margin = (32'(state_Q1H.refresh_age) + 32'd2) < 32'(SAFE_HOLD_R);
    assign memory_safe_d   = (state_Q1H.phase == n2l_sdram_pkg::SDRAM_SAFE_HOLD) && commit_pending &&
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
    assign mask_low   = drive_data ? !state_Q1H.mask[int'(beat_index) * BEAT_BYTES]     : 1'b0;
    assign mask_high  = drive_data ? !state_Q1H.mask[int'(beat_index) * BEAT_BYTES + 1] : 1'b0;
    assign mask_hi    = (BEAT_BYTES < 4) ? 2'b11 :
                        drive_data ? {!state_Q1H.mask[(int'(beat_index) * BEAT_BYTES + 3) % n2l_sdram_pkg::SDRAM_MASK_W],
                                      !state_Q1H.mask[(int'(beat_index) * BEAT_BYTES + 2) % n2l_sdram_pkg::SDRAM_MASK_W]} : 2'b00;
    assign DRAM_DQM_HI = (!state_Q1H.initialized || (BEAT_BYTES < 4)) ? 2'b11 : mask_hi;
    assign DRAM_DQML  = !state_Q1H.initialized || mask_low;
    assign DRAM_DQMH  = !state_Q1H.initialized || mask_high;
    // I/O registers: write data and its enable one cycle after the decode
    // (the command pins are registered by the same amount in the top), the
    // input register ahead of the line capture (READ_CAPTURE counts it)
    logic [DQ_W-1:0] dq_out_q, dq_in_q;
    logic            dq_oe_q, next_dq_oe;
    assign next_dq_oe = drive_data && !rst;
    `N2A_DFF(dq_out_q, write_beat, clk)
    `N2A_DFF(dq_oe_q, next_dq_oe, clk)
    `N2A_DFF(dq_in_q, DRAM_DQ, clk)
    assign DRAM_DQ    = dq_oe_q ? dq_out_q : {DQ_W{1'bz}};

    // Refreshes after initialisation (the eight of the power-up excluded)
    assign refresh_issued = (state_Q1H.phase == n2l_sdram_pkg::SDRAM_REFRESH) ||
                            ((state_Q1H.phase == n2l_sdram_pkg::SDRAM_SAFE_HOLD) &&
                             (command == n2l_sdram_pkg::SDRAM_REFRESH_CMD));
    logic [31:0] next_refresh_count;
    assign next_refresh_count = refresh_count + 32'(refresh_issued);
    `N2A_DFF_RST(refresh_count, next_refresh_count, clk, rst)

    always_comb begin
        next_state = state_Q1H;
        command    = n2l_sdram_pkg::SDRAM_NOP_CMD;
        DRAM_ADDR  = '0;
        DRAM_BA    = state_Q1H.address[n2l_sdram_pkg::SDRAM_ADDR_W-1 -: n2l_sdram_pkg::SDRAM_BANK_W];
        drive_data = 1'b0;
        write_beat = '0;
        // Age since the last refresh, saturating
        if (state_Q1H.initialized && (state_Q1H.refresh_age != 11'h7ff))
            next_state.refresh_age = state_Q1H.refresh_age + 1'b1;

        case (state_Q1H.phase)
            // Power-up wait before the first command
            n2l_sdram_pkg::SDRAM_POWERUP: begin
                if (state_Q1H.count == 16'(POWERUP_CYCLES - 1)) begin
                    next_state.count = '0;
                    next_state.phase = n2l_sdram_pkg::SDRAM_INIT_PRECHARGE;
                end else begin
                    next_state.count = state_Q1H.count + 1'b1;
                end
            end
            // PRECHARGE ALL (A10 set), then tRP
            n2l_sdram_pkg::SDRAM_INIT_PRECHARGE,
            n2l_sdram_pkg::SDRAM_PRECHARGE: begin
                command       = n2l_sdram_pkg::SDRAM_PRECHARGE_CMD;
                DRAM_ADDR[10] = 1'b1;
                next_state.count      = 16'(TRP - 1);
                next_state.phase      = n2l_sdram_pkg::SDRAM_WAIT;
                next_state.after_wait = n2l_sdram_pkg::SDRAM_INIT_REFRESH;
                if (state_Q1H.initialized) begin
                    // A write's tail (the only operation PRECHARGE phase):
                    // the burst is in the device, so this is a capture point;
                    // the next ACTIVATE follows exactly tRP later
                    next_state.count      = 16'((TRP > 1) ? TRP - 2 : 0);
                    next_state.after_wait = take ? n2l_sdram_pkg::SDRAM_ACTIVATE : n2l_sdram_pkg::SDRAM_IDLE;
                    if (TRP == 1) next_state.phase = next_state.after_wait;
                end
            end
            // REFRESH, then tRC; eight of them during initialisation
            n2l_sdram_pkg::SDRAM_INIT_REFRESH,
            n2l_sdram_pkg::SDRAM_REFRESH: begin
                command = n2l_sdram_pkg::SDRAM_REFRESH_CMD;
                next_state.refresh_age = '0;
                next_state.count       = 16'(TRC - 1);
                next_state.phase       = n2l_sdram_pkg::SDRAM_WAIT;
                // A refresh taken while parked returns to SAFE_HOLD
                next_state.after_wait  = state_Q1H.parked ? n2l_sdram_pkg::SDRAM_SAFE_HOLD : n2l_sdram_pkg::SDRAM_IDLE;
                if (!state_Q1H.initialized) begin
                    next_state.init_refreshes = state_Q1H.init_refreshes + 1'b1;
                    next_state.after_wait = (state_Q1H.init_refreshes == 4'd7) ? n2l_sdram_pkg::SDRAM_MODE : n2l_sdram_pkg::SDRAM_INIT_REFRESH;
                end
            end
            // Mode register, then tMRD
            n2l_sdram_pkg::SDRAM_MODE: begin
                command   = n2l_sdram_pkg::SDRAM_MODE_CMD;
                DRAM_ADDR = MODE_VALUE;
                DRAM_BA   = '0;
                next_state.count       = 16'(TMRD - 1);
                next_state.phase       = n2l_sdram_pkg::SDRAM_WAIT;
                next_state.after_wait  = n2l_sdram_pkg::SDRAM_IDLE;
                next_state.initialized = 1'b1;
                next_state.refresh_age = '0;
            end
            // Countdown between commands
            n2l_sdram_pkg::SDRAM_WAIT: begin
                if (state_Q1H.count == '0) begin
                    next_state.phase = state_Q1H.after_wait;
                    // Reaching IDLE completes a cold or warm initialisation
                    if (state_Q1H.after_wait == n2l_sdram_pkg::SDRAM_IDLE) begin
                        next_state.ready  = 1'b1;
                        next_state.reinit = 1'b0;
                    end
                end else begin
                    next_state.count = state_Q1H.count - 1'b1;
                end
            end
            // Refresh first when due, else capture an operation
            n2l_sdram_pkg::SDRAM_IDLE: begin
                next_state.count = '0;
                if (!request_ready) begin
                    next_state.phase = n2l_sdram_pkg::SDRAM_REFRESH;
                end else if (mem_quiesce) begin
                    // Park only from IDLE: an accepted operation always finishes
                    next_state.phase  = n2l_sdram_pkg::SDRAM_SAFE_HOLD;
                    next_state.parked = 1'b1;
                end else if (take) begin
                    next_state.phase = n2l_sdram_pkg::SDRAM_ACTIVATE;
                end else if (state_Q1H.refresh_age >= 11'(REFRESH_EARLY)) begin
                    // Opportunistic: nothing to do, so refresh before the
                    // interval forces a refresh in front of a request
                    next_state.phase = n2l_sdram_pkg::SDRAM_REFRESH;
                end
            end
            // Open the row; the column command follows exactly tRCD later
            n2l_sdram_pkg::SDRAM_ACTIVATE: begin
                command   = n2l_sdram_pkg::SDRAM_ACTIVATE_CMD;
                DRAM_ADDR = state_Q1H.address[n2l_sdram_pkg::SDRAM_ADDR_W-n2l_sdram_pkg::SDRAM_BANK_W-1 -: n2l_sdram_pkg::SDRAM_ROW_W];
                next_state.phase      = n2l_sdram_pkg::SDRAM_WAIT;
                next_state.after_wait = state_Q1H.write ? n2l_sdram_pkg::SDRAM_WRITE : n2l_sdram_pkg::SDRAM_READ;
                next_state.count      = 16'((TRCD > 1) ? TRCD - 2 : 0);
                if (TRCD == 1) begin
                    next_state.phase = next_state.after_wait;
                    next_state.count = '0;
                end
            end
            // READ at count 0; PRECHARGE ALL at count BL (the earliest
            // precharge that does not truncate the CL2 burst, so it overlaps
            // the capture); beats land from SDRAM_READ_CAPTURE on and the
            // response follows the last one
            n2l_sdram_pkg::SDRAM_READ: begin
                DRAM_ADDR[n2l_sdram_pkg::SDRAM_COL_W-1:0] = state_Q1H.address[n2l_sdram_pkg::SDRAM_COL_W:1];
                if (state_Q1H.count == '0) command = n2l_sdram_pkg::SDRAM_READ_CMD;
                if (state_Q1H.count == 16'(BEATS)) begin
                    command       = n2l_sdram_pkg::SDRAM_PRECHARGE_CMD;
                    DRAM_ADDR[10] = 1'b1;
                end
                if ((state_Q1H.count >= 16'(READ_CAPTURE)) && (state_Q1H.count < 16'(READ_CAPTURE + BEATS)))
                    next_state.read_data[(int'(state_Q1H.count) - READ_CAPTURE) * DQ_W +: DQ_W] = dq_in_q;
                if (state_Q1H.count == 16'(READ_CAPTURE + BEATS - 1 + READ_EXTRA)) begin
                    next_state.phase = n2l_sdram_pkg::SDRAM_COMPLETE;
                    next_state.count = '0;
                end else begin
                    next_state.count = state_Q1H.count + 1'b1;
                end
            end
            // WRITE at count 0 with beat 0; beats 1..7 follow, masks per beat
            n2l_sdram_pkg::SDRAM_WRITE: begin
                DRAM_ADDR[n2l_sdram_pkg::SDRAM_COL_W-1:0] = state_Q1H.address[n2l_sdram_pkg::SDRAM_COL_W:1];
                if (state_Q1H.count == '0) command = n2l_sdram_pkg::SDRAM_WRITE_CMD;
                drive_data = 1'b1;
                write_beat = state_Q1H.write_data[state_Q1H.count * DQ_W +: DQ_W];
                if (state_Q1H.count == 16'(BEATS - 1)) begin
                    next_state.phase = n2l_sdram_pkg::SDRAM_RECOVERY;
                    next_state.count = 16'(TWR - 2);
                end else begin
                    next_state.count = state_Q1H.count + 1'b1;
                end
            end
            // tWR before the precharge: PRECHARGE lands exactly tWR after
            // the last data beat
            n2l_sdram_pkg::SDRAM_RECOVERY: begin
                if (state_Q1H.count == '0) next_state.phase = n2l_sdram_pkg::SDRAM_PRECHARGE;
                else                       next_state.count = state_Q1H.count - 1'b1;
            end
            // Parked: commit first, then a mandatory refresh, then an
            // optional refresh only without pending intent, else hold; the
            // offer margin makes commit and mandatory refresh exclusive
            n2l_sdram_pkg::SDRAM_SAFE_HOLD: begin
                next_state.count = '0;
                if (reset_commit) begin
                    // REINIT: the cold initialisation chain from PRECHARGE ALL,
                    // no power-up wait; clock, CKE and CS# ownership are kept
                    next_state.phase          = n2l_sdram_pkg::SDRAM_INIT_PRECHARGE;
                    next_state.initialized    = 1'b0;
                    next_state.init_refreshes = '0;
                    next_state.refresh_age    = '0;
                    next_state.parked         = 1'b0;
                    next_state.ready          = 1'b0;
                    next_state.reinit         = 1'b1;
                end else if ((32'(state_Q1H.refresh_age) >= 32'(SAFE_HOLD_R)) ||
                             ((state_Q1H.refresh_age >= 11'(REFRESH_INTERVAL)) && !commit_pending)) begin
                    // The parked contract emits the command at this age,
                    // not one cycle later through the ordinary dispatch phase.
                    command                = n2l_sdram_pkg::SDRAM_REFRESH_CMD;
                    next_state.refresh_age = '0;
                    next_state.count       = 16'(TRC - 1);
                    next_state.phase       = n2l_sdram_pkg::SDRAM_WAIT;
                    next_state.after_wait  = n2l_sdram_pkg::SDRAM_SAFE_HOLD;
                end else if (!mem_quiesce) begin
                    next_state.phase  = n2l_sdram_pkg::SDRAM_IDLE;
                    next_state.parked = 1'b0;
                end
            end
            // A read's response cycle (its precharge already issued, tRP
            // met by the next cycle): a capture point straight into ACTIVATE
            n2l_sdram_pkg::SDRAM_COMPLETE:
                next_state.phase = take ? n2l_sdram_pkg::SDRAM_ACTIVATE : n2l_sdram_pkg::SDRAM_IDLE;
            default: next_state = '0;
        endcase
        // Every capture point loads the operation the same way
        if (take) begin
            next_state.address    = request_address;
            next_state.write      = request_write;
            next_state.mask       = request_mask;
            next_state.write_data = request_data;
            next_state.read_data  = '0;
        end
    end

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    // Command spacing witnesses: cycles since each command (saturating),
    // and whether the row is open. Only the assertions read them.
    logic       row_open_Q1H, next_row_open;
    logic [3:0] since_act_Q1H, since_pre_Q1H, since_read_Q1H, since_write_Q1H, since_ref_Q1H;
    logic [3:0] next_since_act, next_since_pre, next_since_read, next_since_write, next_since_ref;
    assign next_row_open    = (command == n2l_sdram_pkg::SDRAM_ACTIVATE_CMD) ||
                              (row_open_Q1H && (command != n2l_sdram_pkg::SDRAM_PRECHARGE_CMD));
    assign next_since_act   = (command == n2l_sdram_pkg::SDRAM_ACTIVATE_CMD)  ? 4'd1 : ((since_act_Q1H   == 4'hf) ? 4'hf : since_act_Q1H   + 4'd1);
    assign next_since_pre   = (command == n2l_sdram_pkg::SDRAM_PRECHARGE_CMD) ? 4'd1 : ((since_pre_Q1H   == 4'hf) ? 4'hf : since_pre_Q1H   + 4'd1);
    assign next_since_read  = (command == n2l_sdram_pkg::SDRAM_READ_CMD)      ? 4'd1 : ((since_read_Q1H  == 4'hf) ? 4'hf : since_read_Q1H  + 4'd1);
    assign next_since_write = (command == n2l_sdram_pkg::SDRAM_WRITE_CMD)     ? 4'd1 : ((since_write_Q1H == 4'hf) ? 4'hf : since_write_Q1H + 4'd1);
    assign next_since_ref   = (command == n2l_sdram_pkg::SDRAM_REFRESH_CMD)   ? 4'd1 : ((since_ref_Q1H   == 4'hf) ? 4'hf : since_ref_Q1H   + 4'd1);
    `N2A_DFF_RST(row_open_Q1H, next_row_open, clk, rst)
    `N2A_DFF_RST_VAL(since_act_Q1H, next_since_act, clk, rst, 4'hf)
    `N2A_DFF_RST_VAL(since_pre_Q1H, next_since_pre, clk, rst, 4'hf)
    `N2A_DFF_RST_VAL(since_read_Q1H, next_since_read, clk, rst, 4'hf)
    `N2A_DFF_RST_VAL(since_write_Q1H, next_since_write, clk, rst, 4'hf)
    `N2A_DFF_RST_VAL(since_ref_Q1H, next_since_ref, clk, rst, 4'hf)

    // ACTIVATE: the row closed, tRP after PRECHARGE, tRC after REFRESH
    `N2A_ASSERT_ERROR(sdram_activate_spacing, clk, rst,
                 (command == n2l_sdram_pkg::SDRAM_ACTIVATE_CMD) |->
                 (!row_open_Q1H && (since_pre_Q1H >= 4'(TRP)) &&
                  (since_ref_Q1H >= 4'(TRC))))
    // READ/WRITE: exactly tRCD after the ACTIVATE of the open row
    `N2A_ASSERT_ERROR(sdram_column_trcd, clk, rst,
                 ((command == n2l_sdram_pkg::SDRAM_READ_CMD) || (command == n2l_sdram_pkg::SDRAM_WRITE_CMD)) |->
                 (row_open_Q1H && (since_act_Q1H == 4'(TRCD))))
    // PRECHARGE of an operation: tRAS after ACTIVATE, no truncation of a
    // read burst (>= READ + BL), tWR after the last write beat
    `N2A_ASSERT_ERROR(sdram_precharge_spacing, clk, rst,
                 ((command == n2l_sdram_pkg::SDRAM_PRECHARGE_CMD) && state_Q1H.initialized) |->
                 ((since_act_Q1H >= 4'd2) &&
                  (since_read_Q1H >= 4'(BEATS)) &&
                  (since_write_Q1H >= 4'(BEATS - 1 + TWR))))
    // REFRESH with the row closed and tRP after the precharge
    `N2A_ASSERT_ERROR(sdram_refresh_closed, clk, rst,
                 (command == n2l_sdram_pkg::SDRAM_REFRESH_CMD) |->
                 (!row_open_Q1H && (since_pre_Q1H >= 4'(TRP))))
    // The response follows the precharge; park and REINIT find the row closed
    `N2A_ASSERT_ERROR_NEVER(sdram_response_row_open, clk, rst, response_valid && row_open_Q1H)
    `N2A_ASSERT_ERROR_NEVER(sdram_parked_row_open, clk, rst,
                       (state_Q1H.phase == n2l_sdram_pkg::SDRAM_SAFE_HOLD) && row_open_Q1H)
    // Ready only once the previous operation is complete (the memory
    // controller completes a write on ready): every read beat captured, the
    // last write beat tWR old, and the row closed or closing this cycle
    `N2A_ASSERT_ERROR(sdram_ready_after_completion, clk, rst,
                 request_ready |->
                 ((since_read_Q1H >= 4'(READ_CAPTURE + BEATS)) &&
                  (since_write_Q1H >= 4'(BEATS - 1 + TWR)) &&
                  (!row_open_Q1H || (command == n2l_sdram_pkg::SDRAM_PRECHARGE_CMD))))
    // No operation is captured outside IDLE while the engine is quiescing:
    // the memory controller has drained before mem_quiesce rises
    `N2A_ASSERT_ERROR_NEVER(sdram_capture_while_quiesced, clk, rst,
                       mem_quiesce && request_valid && request_ready &&
                       (state_Q1H.phase != n2l_sdram_pkg::SDRAM_IDLE))

    `N2A_ASSERT_ERROR(sdram_line_aligned, clk, rst,
                 (request_valid && request_ready) |-> (request_address[3:0] == 4'b0))
    `N2A_ASSERT_ERROR(sdram_refresh_deadline, clk, rst,
                 !state_Q1H.initialized || (state_Q1H.refresh_age <= 11'(REFRESH_DEADLINE)))
    `N2A_ASSERT_ERROR_KNOWN(sdram_accepted_payload_known, clk, rst,
                       (request_valid && request_ready) ? {request_write, request_address, request_mask} : '0)
    `N2A_ASSERT_ERROR_KNOWN(sdram_phase_known, clk, rst, state_Q1H.phase)
    // A write beat drives known data on every unmasked byte
    `N2A_ASSERT_ERROR(sdram_write_beat_known, clk, rst,
                 drive_data |-> (!$isunknown(write_beat[7:0]) || mask_low) &&
                                (!$isunknown(write_beat[15:8]) || mask_high))
    // Warm reset: the commit is consumed only while parked, after a
    // sampled pending-qualified offer, never on a refresh edge or at an age
    // where a mandatory refresh is due; the offer describes the previous
    // cycle's parked state; REINIT never answers an old read
    `N2A_ASSERT_ERROR(sdram_commit_only_parked, clk, rst,
                 reset_commit |-> ((state_Q1H.phase == n2l_sdram_pkg::SDRAM_SAFE_HOLD) &&
                                   $past(memory_safe) && $past(commit_pending)))
    `N2A_ASSERT_ERROR_NEVER(sdram_commit_with_refresh, clk, rst,
                       reset_commit && ((command == n2l_sdram_pkg::SDRAM_REFRESH_CMD) ||
                                        (32'(state_Q1H.refresh_age) >= 32'(SAFE_HOLD_R))))
    `N2A_ASSERT_ERROR(sdram_safe_offer_invariant, clk, rst,
                 memory_safe |-> $past((state_Q1H.phase == n2l_sdram_pkg::SDRAM_SAFE_HOLD) && safe_age_margin))
    `N2A_ASSERT_ERROR(sdram_mandatory_refresh_not_deferred, clk, rst,
                 ((state_Q1H.phase == n2l_sdram_pkg::SDRAM_SAFE_HOLD) &&
                  (32'(state_Q1H.refresh_age) >= 32'(SAFE_HOLD_R))) |-> (command == n2l_sdram_pkg::SDRAM_REFRESH_CMD))
    `N2A_ASSERT_ERROR_NEVER(sdram_response_during_reinit, clk, rst, state_Q1H.reinit && response_valid)
    `N2A_ASSERT_ERROR_NEVER(sdram_request_accepted_parked, clk, rst,
                       (state_Q1H.phase == n2l_sdram_pkg::SDRAM_SAFE_HOLD) && request_ready)

endmodule
