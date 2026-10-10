// nand2linux SDR SDRAM controller (platform/MAS.md "SDRAM command sequencer")
//----------------------------------------------------------
// 1. Power-up initialisation: the 200 us wait, PRECHARGE ALL, eight
//    REFRESHes, the mode register (CL2, sequential, BL4).
// 2. Periodic refresh: request_ready drops at the interval and the sequencer
//    refreshes when it returns to IDLE (the deadline is asserted); an IDLE
//    engine with nothing to do refreshes early (opportunistic refresh).
// 3. One captured 16-byte line operation at a time, closed row:
//    ACTIVATE, the column command exactly tRCD later, then
//    - READ: PRECHARGE ALL at READ + BL inside the capture window; the
//      response (COMPLETE) follows the last captured beat;
//    - WRITE: four beats with per-beat DQM[3:0] masks, PRECHARGE ALL
//      exactly tWR after the last beat.
//    The next operation is captured at IDLE, in a read's COMPLETE cycle or
//    in a write's PRECHARGE cycle; its ACTIVATE then meets tRP exactly.
// 4. Legacy25 uses the inverse controller device clock and direct pins.
//    FAST_IO100 registers next-state command/data/OE at the IO, uses the
//    board PLL device edge +7ns after launch, captures CL+1 into IO input
//    registers, and transfers each beat to the line on the following edge.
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
//    Warm reset never asserts the cold reset; a cold assertion aborts any burst.
//----------------------------------------------------------
// Beyond the phases above the controller drives the per-beat byte mask and
// reports `initialized` and `refresh_count`; the read-capture offset comes
// from the package (platform/MAS.md "SDRAM command sequencer"). Fixed cycle
// counts: legacy25 direct-pin DV profile, fast100 board IO profile.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_sdram_ctrl #(
    // Legacy unit compositions retain their 25 MHz direct-pin profile.
    // The board and fast-domain acceptance compositions select FAST_IO.
    parameter bit FAST_IO = 1'b0,
    parameter int REFRESH_INTERVAL = FAST_IO ? n2l_sdram_pkg::SDRAM_FAST_REFRESH_INTERVAL : n2l_sdram_pkg::SDRAM_REFRESH_INTERVAL,
    parameter int REFRESH_DEADLINE = FAST_IO ? n2l_sdram_pkg::SDRAM_FAST_REFRESH_DEADLINE : n2l_sdram_pkg::SDRAM_REFRESH_DEADLINE,
    parameter int READ_CAPTURE = FAST_IO ? n2l_sdram_pkg::SDRAM_FAST_READ_CAPTURE : n2l_sdram_pkg::SDRAM_READ_CAPTURE,
    // Fast cycles reserved for the registered slow safe-offer/commit roundtrip.
    parameter int SAFE_OFFER_MARGIN = FAST_IO ? 2 + 2 * 4 : 2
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
    output logic                                      parked_empty,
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
    inout  tri   [n2l_sdram_pkg::SDRAM_DATA_W-1:0]    DRAM_DQ,
    output logic [3:0]                                DRAM_DQM,
    output logic                                      DRAM_RAS_N,
    output logic                                      DRAM_WE_N
);

    n2l_sdram_pkg::t_sdram_state   state_Q1H;
    n2l_sdram_pkg::t_sdram_state   next_state;
    n2l_sdram_pkg::t_sdram_state   autonomous_next;
    n2l_sdram_pkg::t_sdram_command command;
    logic           drive_data;
    logic [n2l_sdram_pkg::SDRAM_DATA_W-1:0] write_beat;
    logic           refresh_issued;
    logic           memory_safe_d;
    logic           safe_age_margin;
    logic           capture_point;
    logic           take;

    localparam int TRC = FAST_IO ? n2l_sdram_pkg::SDRAM_FAST_TRC : n2l_sdram_pkg::SDRAM_TRC;
    localparam int POWERUP_CYCLES = FAST_IO ? n2l_sdram_pkg::SDRAM_FAST_POWERUP_CYCLES : n2l_sdram_pkg::SDRAM_POWERUP_CYCLES;
    localparam int EARLY_MARGIN = FAST_IO ? n2l_sdram_pkg::SDRAM_FAST_EARLY_MARGIN : n2l_sdram_pkg::SDRAM_REFRESH_EARLY_MARGIN;

    // Last age at which a refresh can still start and finish inside the
    // deadline; the offer needs two more cycles of margin (offer, commit)
    localparam int SAFE_HOLD_R = REFRESH_DEADLINE - (TRC + 2);

    `N2A_ASSERT_PARAM(g_safe_hold_margin, REFRESH_INTERVAL < SAFE_HOLD_R - SAFE_OFFER_MARGIN,
        "n2l_sdram_ctrl REFRESH_INTERVAL must leave the SAFE_HOLD offer margin")

    // An idle engine refreshes early from this age (opportunistic refresh)
    localparam int REFRESH_EARLY = REFRESH_INTERVAL - EARLY_MARGIN;

    // The sequencer's exact spacings need these lower bounds: one WAIT cycle
    // after ACTIVATE, RECOVERY and a write's PRECHARGE; the read PRECHARGE
    // (at READ + BL) inside the capture window; tRP met by a capture in the
    // response cycle (READ + READ_CAPTURE + BL + 1 >= READ + BL + tRP)
    `N2A_ASSERT_PARAM(g_sequencer_spacing,
        (n2l_sdram_pkg::SDRAM_TRCD >= 2) && (n2l_sdram_pkg::SDRAM_TRP >= 2) &&
        (n2l_sdram_pkg::SDRAM_TWR >= 2) && (READ_CAPTURE >= 1) &&
        (READ_CAPTURE + 1 >= n2l_sdram_pkg::SDRAM_TRP) &&
        (REFRESH_EARLY > 0) && (REFRESH_EARLY < REFRESH_INTERVAL),
        "n2l_sdram_ctrl timing profile violates the sequencer spacing bounds")

    `N2A_ASSERT_PARAM(g_fast_powerup_profile,
        !FAST_IO || (POWERUP_CYCLES >= n2l_sdram_pkg::SDRAM_FAST_CLOCK_HZ / 5000),
        "n2l_sdram_ctrl fast power-up must cover 200 us")

    generate
    if (FAST_IO) begin : g_state_Q1H_async
        `N2A_DFF_ARST_VAL(state_Q1H, next_state, clk, rst, '0)
    end else begin : g_state_Q1H_sync
        `N2A_DFF_RST_VAL(state_Q1H, next_state, clk, rst, '0)
    end
    endgenerate

    assign idle          = !rst && (state_Q1H.phase == n2l_sdram_pkg::SDRAM_IDLE);
    // Application work is empty only in the actual registered SAFE_HOLD phase.
    // This status is independent of the transient safe-offer age permission.
    assign parked_empty = !rst && (state_Q1H.phase == n2l_sdram_pkg::SDRAM_SAFE_HOLD);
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
    assign safe_age_margin = (32'(state_Q1H.refresh_age) + 32'(SAFE_OFFER_MARGIN)) < 32'(SAFE_HOLD_R);
    assign memory_safe_d   = (state_Q1H.phase == n2l_sdram_pkg::SDRAM_SAFE_HOLD) && commit_pending &&
                             safe_age_margin && !reset_commit;
    generate
    if (FAST_IO) begin : g_memory_safe_async
        `N2A_DFF_ARST_VAL(memory_safe, memory_safe_d, clk, rst, '0)
    end else begin : g_memory_safe_sync
        `N2A_DFF_RST_VAL(memory_safe, memory_safe_d, clk, rst, '0)
    end
    endgenerate

    // Next-state decode feeds I/O registers without another command cycle.
    // SAFE_HOLD observes the actual registered REFRESH command: a pending
    // control may change at an aligned edge after its decode was sampled.
    n2l_sdram_pkg::t_sdram_pins pins_q;
    logic [31:0] read_beat;
    logic [1:0] read_index;
    generate
    if (FAST_IO) begin : g_fast_io
        n2l_sdram_pkg::t_sdram_pins pins_next;
        localparam n2l_sdram_pkg::t_sdram_pins RESET_PINS =
            '{13'b0, 2'b0, n2l_sdram_pkg::SDRAM_NOP_CMD, 4'b1111, 32'b0, 1'b0};
        logic [31:0] dq_input_q;
        logic cke_q, cs_q;
        // Decode autonomous controller state once; accepted payload is
        // already registered before any WRITE beat. Capture-point overrides
        // preserve the original command/address at this very same edge.
        always_comb begin
            pins_next = n2l_sdram_pkg::sdram_decode_pins(autonomous_next.phase,
                autonomous_next.count, autonomous_next.refresh_age, autonomous_next.initialized,
                autonomous_next.address[25:2], autonomous_next.write_data, autonomous_next.mask,
                commit_pending, reset_commit, REFRESH_INTERVAL, SAFE_HOLD_R);
            if (take) begin
                if ((state_Q1H.phase == n2l_sdram_pkg::SDRAM_IDLE) ||
                    (state_Q1H.phase == n2l_sdram_pkg::SDRAM_COMPLETE)) begin
                    pins_next.command = n2l_sdram_pkg::SDRAM_ACTIVATE_CMD;
                    pins_next.address = '0;
                    pins_next.address[n2l_sdram_pkg::SDRAM_ROW_W-1:0] = request_address[23:12];
                    pins_next.bank = request_address[n2l_sdram_pkg::SDRAM_ADDR_W-1 -: n2l_sdram_pkg::SDRAM_BANK_W];
                end else if (state_Q1H.phase == n2l_sdram_pkg::SDRAM_PRECHARGE) begin
                    // The tRP WAIT emits NOP but its visible bank changes
                    // with the newly accepted operation in the old decoder.
                    pins_next.bank = request_address[n2l_sdram_pkg::SDRAM_ADDR_W-1 -: n2l_sdram_pkg::SDRAM_BANK_W];
                end
            end
        end
        `N2A_DFF_ARST_VAL(pins_q, pins_next, clk, rst, RESET_PINS)
        `N2A_DFF(dq_input_q, DRAM_DQ, clk)
        `N2A_DFF_ARST_VAL(cke_q, 1'b1, clk, rst, 1'b0)
        `N2A_DFF_ARST_VAL(cs_q, 1'b0, clk, rst, 1'b1)
        assign read_beat = dq_input_q;
        assign command = pins_q.command;
        assign DRAM_CKE = cke_q;
        assign DRAM_CS_N = cs_q;
        assign DRAM_DQM = pins_q.mask;
        assign drive_data = pins_q.drive;
    end else begin : g_direct_io
        assign pins_q = n2l_sdram_pkg::sdram_decode_pins(state_Q1H.phase,
            state_Q1H.count, state_Q1H.refresh_age, state_Q1H.initialized,
            state_Q1H.address[25:2], state_Q1H.write_data, state_Q1H.mask,
            commit_pending, reset_commit, REFRESH_INTERVAL, SAFE_HOLD_R);
        assign read_beat = DRAM_DQ;
        assign command = rst ? n2l_sdram_pkg::SDRAM_NOP_CMD : pins_q.command;
        assign DRAM_CKE = !rst;
        assign DRAM_CS_N = rst;
        assign DRAM_DQM = rst ? 4'b1111 : pins_q.mask;
        assign drive_data = pins_q.drive && !rst;
    end
    endgenerate
    assign DRAM_CLK = ~clk;
    assign {DRAM_RAS_N, DRAM_CAS_N, DRAM_WE_N} = command;
    assign DRAM_ADDR = pins_q.address;
    assign DRAM_BA = pins_q.bank;
    assign write_beat = pins_q.data;
    assign DRAM_DQ = drive_data ? write_beat : 32'bz;
    assign read_index = state_Q1H.count[1:0] - 2'(READ_CAPTURE);

    // Refreshes after initialisation (the eight of the power-up excluded)
    assign refresh_issued = (state_Q1H.phase == n2l_sdram_pkg::SDRAM_REFRESH) ||
                            ((state_Q1H.phase == n2l_sdram_pkg::SDRAM_SAFE_HOLD) &&
                             (command == n2l_sdram_pkg::SDRAM_REFRESH_CMD));
    logic [31:0] next_refresh_count;
    assign next_refresh_count = refresh_count + 32'(refresh_issued);
    generate
    if (FAST_IO) begin : g_refresh_count_async
        `N2A_DFF_ARST_VAL(refresh_count, next_refresh_count, clk, rst, '0)
    end else begin : g_refresh_count_sync
        `N2A_DFF_RST_VAL(refresh_count, next_refresh_count, clk, rst, '0)
    end
    endgenerate

    always_comb begin
        autonomous_next = state_Q1H;
        // Age since the last refresh, saturating
        if (state_Q1H.initialized && (state_Q1H.refresh_age != 11'h7ff))
            autonomous_next.refresh_age = state_Q1H.refresh_age + 1'b1;

        case (state_Q1H.phase)
            // Power-up wait before the first command
            n2l_sdram_pkg::SDRAM_POWERUP: begin
                if (state_Q1H.count == 16'(POWERUP_CYCLES - 1)) begin
                    autonomous_next.count = '0;
                    autonomous_next.phase = n2l_sdram_pkg::SDRAM_INIT_PRECHARGE;
                end else begin
                    autonomous_next.count = state_Q1H.count + 1'b1;
                end
            end
            // PRECHARGE ALL (A10 set), then tRP
            n2l_sdram_pkg::SDRAM_INIT_PRECHARGE,
            n2l_sdram_pkg::SDRAM_PRECHARGE: begin

                autonomous_next.count      = 16'(n2l_sdram_pkg::SDRAM_TRP - 1);
                autonomous_next.phase      = n2l_sdram_pkg::SDRAM_WAIT;
                autonomous_next.after_wait = n2l_sdram_pkg::SDRAM_INIT_REFRESH;
                if (state_Q1H.initialized) begin
                    // A write's tail (the only operation PRECHARGE phase):
                    // the burst is in the device, so this is a capture point;
                    // the next ACTIVATE follows exactly tRP later
                    autonomous_next.count      = 16'(n2l_sdram_pkg::SDRAM_TRP - 2);
                    autonomous_next.after_wait = n2l_sdram_pkg::SDRAM_IDLE;
                end
            end
            // REFRESH, then tRC; eight of them during initialisation
            n2l_sdram_pkg::SDRAM_INIT_REFRESH,
            n2l_sdram_pkg::SDRAM_REFRESH: begin

                autonomous_next.refresh_age = '0;
                autonomous_next.count       = 16'(TRC - 1);
                autonomous_next.phase       = n2l_sdram_pkg::SDRAM_WAIT;
                // A refresh taken while parked returns to SAFE_HOLD
                autonomous_next.after_wait  = state_Q1H.parked ? n2l_sdram_pkg::SDRAM_SAFE_HOLD : n2l_sdram_pkg::SDRAM_IDLE;
                if (!state_Q1H.initialized) begin
                    autonomous_next.init_refreshes = state_Q1H.init_refreshes + 1'b1;
                    autonomous_next.after_wait = (state_Q1H.init_refreshes == 4'd7) ? n2l_sdram_pkg::SDRAM_MODE : n2l_sdram_pkg::SDRAM_INIT_REFRESH;
                end
            end
            // Mode register, then tMRD
            n2l_sdram_pkg::SDRAM_MODE: begin

                autonomous_next.count       = 16'(n2l_sdram_pkg::SDRAM_TMRD - 1);
                autonomous_next.phase       = n2l_sdram_pkg::SDRAM_WAIT;
                autonomous_next.after_wait  = n2l_sdram_pkg::SDRAM_IDLE;
                autonomous_next.initialized = 1'b1;
                autonomous_next.refresh_age = '0;
            end
            // Countdown between commands
            n2l_sdram_pkg::SDRAM_WAIT: begin
                if (state_Q1H.count == '0) begin
                    autonomous_next.phase = state_Q1H.after_wait;
                    // Reaching IDLE completes a cold or warm initialisation
                    if (state_Q1H.after_wait == n2l_sdram_pkg::SDRAM_IDLE) begin
                        autonomous_next.ready  = 1'b1;
                        autonomous_next.reinit = 1'b0;
                    end
                end else begin
                    autonomous_next.count = state_Q1H.count - 1'b1;
                end
            end
            // Refresh first when due, else capture an operation
            n2l_sdram_pkg::SDRAM_IDLE: begin
                autonomous_next.count = '0;
                if (!request_ready) begin
                    autonomous_next.phase = n2l_sdram_pkg::SDRAM_REFRESH;
                end else if (mem_quiesce) begin
                    // Park only from IDLE: an accepted operation always finishes
                    autonomous_next.phase  = n2l_sdram_pkg::SDRAM_SAFE_HOLD;
                    autonomous_next.parked = 1'b1;
                end else if (state_Q1H.refresh_age >= 11'(REFRESH_EARLY)) begin
                    // Opportunistic: nothing to do, so refresh before the
                    // interval forces a refresh in front of a request
                    autonomous_next.phase = n2l_sdram_pkg::SDRAM_REFRESH;
                end
            end
            // Open the row; the column command follows exactly tRCD later
            n2l_sdram_pkg::SDRAM_ACTIVATE: begin

                autonomous_next.phase      = n2l_sdram_pkg::SDRAM_WAIT;
                autonomous_next.after_wait = state_Q1H.write ? n2l_sdram_pkg::SDRAM_WRITE : n2l_sdram_pkg::SDRAM_READ;
                autonomous_next.count      = 16'(n2l_sdram_pkg::SDRAM_TRCD - 2);
            end
            // READ at count 0; PRECHARGE ALL at count BL (the earliest
            // precharge that does not truncate the CL2 burst, so it overlaps
            // the capture); beats land from SDRAM_READ_CAPTURE on and the
            // response follows the last one
            n2l_sdram_pkg::SDRAM_READ: begin
                if (state_Q1H.count >= 16'(READ_CAPTURE))
                    autonomous_next.read_data[{read_index, 5'b00000} +: 32] = read_beat;
                if (state_Q1H.count == 16'(READ_CAPTURE + n2l_sdram_pkg::SDRAM_BURST_BEATS - 1)) begin
                    autonomous_next.phase = n2l_sdram_pkg::SDRAM_COMPLETE;
                    autonomous_next.count = '0;
                end else begin
                    autonomous_next.count = state_Q1H.count + 1'b1;
                end
            end
            // WRITE at count 0 with beat 0; beats 1..3 follow, masks per beat
            n2l_sdram_pkg::SDRAM_WRITE: begin

                if (state_Q1H.count == 16'(n2l_sdram_pkg::SDRAM_BURST_BEATS - 1)) begin
                    autonomous_next.phase = n2l_sdram_pkg::SDRAM_RECOVERY;
                    autonomous_next.count = 16'(n2l_sdram_pkg::SDRAM_TWR - 2);
                end else begin
                    autonomous_next.count = state_Q1H.count + 1'b1;
                end
            end
            // tWR before the precharge: PRECHARGE lands exactly tWR after
            // the last data beat
            n2l_sdram_pkg::SDRAM_RECOVERY: begin
                if (state_Q1H.count == '0) autonomous_next.phase = n2l_sdram_pkg::SDRAM_PRECHARGE;
                else                       autonomous_next.count = state_Q1H.count - 1'b1;
            end
            // Parked: commit first, then a mandatory refresh, then an
            // optional refresh only without pending intent, else hold; the
            // offer margin makes commit and mandatory refresh exclusive
            n2l_sdram_pkg::SDRAM_SAFE_HOLD: begin
                autonomous_next.count = '0;
                if (reset_commit) begin
                    // REINIT: the cold initialisation chain from PRECHARGE ALL,
                    // no power-up wait; clock, CKE and CS# ownership are kept
                    autonomous_next.phase          = n2l_sdram_pkg::SDRAM_INIT_PRECHARGE;
                    autonomous_next.initialized    = 1'b0;
                    autonomous_next.init_refreshes = '0;
                    autonomous_next.refresh_age    = '0;
                    autonomous_next.parked         = 1'b0;
                    autonomous_next.ready          = 1'b0;
                    autonomous_next.reinit         = 1'b1;
                end else if (command == n2l_sdram_pkg::SDRAM_REFRESH_CMD) begin
                    // The parked contract emits the command at this age,
                    // not one cycle later through the ordinary dispatch phase.

                    autonomous_next.refresh_age = '0;
                    autonomous_next.count       = 16'(TRC - 1);
                    autonomous_next.phase       = n2l_sdram_pkg::SDRAM_WAIT;
                    autonomous_next.after_wait  = n2l_sdram_pkg::SDRAM_SAFE_HOLD;
                end else if (!mem_quiesce) begin
                    autonomous_next.phase  = n2l_sdram_pkg::SDRAM_IDLE;
                    autonomous_next.parked = 1'b0;
                end
            end
            // A read's response cycle (its precharge already issued, tRP
            // met by the next cycle): a capture point straight into ACTIVATE
            n2l_sdram_pkg::SDRAM_COMPLETE:
                autonomous_next.phase = n2l_sdram_pkg::SDRAM_IDLE;
            default: autonomous_next = '0;
        endcase
        // S0_next: the shared take=0 recurrence supplies FAST pins without
        // duplicating the FSM. Operation capture below keeps its old priority.
        next_state = autonomous_next;
        // Every capture point loads the operation the same way
        if (take) begin
            if ((state_Q1H.phase == n2l_sdram_pkg::SDRAM_IDLE) ||
                (state_Q1H.phase == n2l_sdram_pkg::SDRAM_COMPLETE))
                next_state.phase = n2l_sdram_pkg::SDRAM_ACTIVATE;
            else if (state_Q1H.phase == n2l_sdram_pkg::SDRAM_PRECHARGE)
                next_state.after_wait = n2l_sdram_pkg::SDRAM_ACTIVATE;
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
    generate
    if (FAST_IO) begin : g_row_open_Q1H_async
        `N2A_DFF_ARST_VAL(row_open_Q1H, next_row_open, clk, rst, '0)
    end else begin : g_row_open_Q1H_sync
        `N2A_DFF_RST_VAL(row_open_Q1H, next_row_open, clk, rst, '0)
    end
    endgenerate
    generate
    if (FAST_IO) begin : g_since_act_Q1H_async
        `N2A_DFF_ARST_VAL(since_act_Q1H, next_since_act, clk, rst, 4'hf)
    end else begin : g_since_act_Q1H_sync
        `N2A_DFF_RST_VAL(since_act_Q1H, next_since_act, clk, rst, 4'hf)
    end
    endgenerate
    generate
    if (FAST_IO) begin : g_since_pre_Q1H_async
        `N2A_DFF_ARST_VAL(since_pre_Q1H, next_since_pre, clk, rst, 4'hf)
    end else begin : g_since_pre_Q1H_sync
        `N2A_DFF_RST_VAL(since_pre_Q1H, next_since_pre, clk, rst, 4'hf)
    end
    endgenerate
    generate
    if (FAST_IO) begin : g_since_read_Q1H_async
        `N2A_DFF_ARST_VAL(since_read_Q1H, next_since_read, clk, rst, 4'hf)
    end else begin : g_since_read_Q1H_sync
        `N2A_DFF_RST_VAL(since_read_Q1H, next_since_read, clk, rst, 4'hf)
    end
    endgenerate
    generate
    if (FAST_IO) begin : g_since_write_Q1H_async
        `N2A_DFF_ARST_VAL(since_write_Q1H, next_since_write, clk, rst, 4'hf)
    end else begin : g_since_write_Q1H_sync
        `N2A_DFF_RST_VAL(since_write_Q1H, next_since_write, clk, rst, 4'hf)
    end
    endgenerate
    generate
    if (FAST_IO) begin : g_since_ref_Q1H_async
        `N2A_DFF_ARST_VAL(since_ref_Q1H, next_since_ref, clk, rst, 4'hf)
    end else begin : g_since_ref_Q1H_sync
        `N2A_DFF_RST_VAL(since_ref_Q1H, next_since_ref, clk, rst, 4'hf)
    end
    endgenerate

    // ACTIVATE: the row closed, tRP after PRECHARGE, tRC after REFRESH
    `N2A_ASSERT_ERROR(sdram_activate_spacing, clk, rst,
                 (command == n2l_sdram_pkg::SDRAM_ACTIVATE_CMD) |->
                 (!row_open_Q1H && (since_pre_Q1H >= 4'(n2l_sdram_pkg::SDRAM_TRP)) &&
                  (since_ref_Q1H >= 4'(TRC))))
    // READ/WRITE: exactly tRCD after the ACTIVATE of the open row
    `N2A_ASSERT_ERROR(sdram_column_trcd, clk, rst,
                 ((command == n2l_sdram_pkg::SDRAM_READ_CMD) || (command == n2l_sdram_pkg::SDRAM_WRITE_CMD)) |->
                 (row_open_Q1H && (since_act_Q1H == 4'(n2l_sdram_pkg::SDRAM_TRCD))))
    // PRECHARGE of an operation: tRAS after ACTIVATE, no truncation of a
    // read burst (>= READ + BL), tWR after the last write beat
    `N2A_ASSERT_ERROR(sdram_precharge_spacing, clk, rst,
                 ((command == n2l_sdram_pkg::SDRAM_PRECHARGE_CMD) && state_Q1H.initialized) |->
                 ((since_act_Q1H >= 4'(FAST_IO ? 5 : 2)) &&
                  (since_read_Q1H >= 4'(n2l_sdram_pkg::SDRAM_BURST_BEATS)) &&
                  (since_write_Q1H >= 4'(n2l_sdram_pkg::SDRAM_BURST_BEATS - 1 + n2l_sdram_pkg::SDRAM_TWR))))
    // REFRESH with the row closed and tRP after the precharge
    `N2A_ASSERT_ERROR(sdram_refresh_closed, clk, rst,
                 (command == n2l_sdram_pkg::SDRAM_REFRESH_CMD) |->
                 (!row_open_Q1H && (since_pre_Q1H >= 4'(n2l_sdram_pkg::SDRAM_TRP))))
    // The response follows the precharge; park and REINIT find the row closed
    `N2A_ASSERT_ERROR_NEVER(sdram_response_row_open, clk, rst, response_valid && row_open_Q1H)
    `N2A_ASSERT_ERROR_NEVER(sdram_parked_row_open, clk, rst,
                       (state_Q1H.phase == n2l_sdram_pkg::SDRAM_SAFE_HOLD) && row_open_Q1H)
    // Ready only once the previous operation is complete (the memory
    // controller completes a write on ready): every read beat captured, the
    // last write beat tWR old, and the row closed or closing this cycle
    `N2A_ASSERT_ERROR(sdram_ready_after_completion, clk, rst,
                 request_ready |->
                 ((since_read_Q1H >= 4'(READ_CAPTURE + n2l_sdram_pkg::SDRAM_BURST_BEATS)) &&
                  (since_write_Q1H >= 4'(n2l_sdram_pkg::SDRAM_BURST_BEATS - 1 + n2l_sdram_pkg::SDRAM_TWR)) &&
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
`ifndef N2A_DISABLE_ASSERTIONS
    for (genvar lane = 0; lane < 4; lane++) begin : g_write_lane
        `N2A_ASSERT_ERROR(sdram_write_beat_known, clk, rst,
            drive_data |-> (!$isunknown(write_beat[lane*8 +: 8]) || pins_q.mask[lane]))
    end
`endif
    // Warm reset: the commit is consumed only while parked, after a
    // sampled pending-qualified offer, never on a refresh edge or at an age
    // where a mandatory refresh is due; the offer describes the previous
    // cycle's parked state; REINIT never answers an old read
    generate
    if (FAST_IO) begin : g_related_commit
        // Permission was sampled in the slow supervisor domain and is checked
        // by the crossing; $past on this fast clock cannot represent it.
        `N2A_ASSERT_ERROR(sdram_commit_only_parked, clk, rst,
            reset_commit |-> (state_Q1H.phase == n2l_sdram_pkg::SDRAM_SAFE_HOLD))
    end else begin : g_single_commit
    `N2A_ASSERT_ERROR(sdram_commit_only_parked, clk, rst,
                 reset_commit |-> ((state_Q1H.phase == n2l_sdram_pkg::SDRAM_SAFE_HOLD) &&
                                   $past(memory_safe) && $past(commit_pending)))
    end
    endgenerate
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
