// Simulation-only memory-controller and SDRAM telemetry
// (wiki/src/nand2linux/perf/HAS.md groups 7-8). Read-only observation of
// n2l_mem_ctrl, the n2l_sdram_ctrl sequencer phase and the public SDRAM pins.

module n2l_perf_mem #(
    parameter int MEMORY_RATIO = 1,
    parameter int READ_CAPTURE = n2l_sdram_pkg::SDRAM_READ_CAPTURE
) (
    input  logic clk, clk_mem, clk_mc, mem_last, ctrl_mc_last,
    input  logic rst,
    input  logic en,
    input  logic [n2l_perf_pkg::PHASE_W-1:0] phase,
    input  logic dump,
    input  int   fd,
    // memory-controller producers
    input  logic fetch_req_valid,
    input  logic fetch_req_ready,
    input  logic [2:0] fetch_req_id,
    input  logic data_req_valid,
    input  logic data_req_ready,
    input  logic fill_req_valid,
    input  logic fill_req_ready,
    input  logic [2:0] fill_req_id,
    input  logic line_write,           // posted dirty-line write
    input  logic word_write,           // posted bypass word write
    // queues
    input  logic [1:0] fetch_q_count,
    input  logic [2:0] fill_q_count,
    input  logic data_slot_valid,
    input  logic [2:0] wb_count,
    input  logic wb_merge,
    input  logic wb_urgent,
    // arbitration and service
    input  logic fetch_cand,
    input  logic data_cand,
    input  logic fill_cand,
    input  logic accept,
    input  logic pick_write,
    input  logic pick_fill,
    input  logic pick_data,
    input  logic pick_fetch,
    input  logic [2:0] pick_id,
    input  logic held,
    input  logic forward_valid,
    input  logic [1:0] forward_owner,  // t_mc_owner
    input  logic [2:0] forward_id,
    input  logic inflight,
    input  logic inflight_write,
    input  logic read_done,
    input  logic write_done,
    input  logic fetch_late,
    input  logic [2:0] fetch_late_id,
    input  logic data_late,
    input  logic fill_late,
    input  logic [2:0] fill_late_id,
    input  logic sdram_req_valid,
    input  logic sdram_req_ready,
    // SDRAM sequencer and pins
    input  logic [3:0] sdram_phase,    // t_sdram_phase
    input  logic sdram_cs_n,
    input  logic [2:0] sdram_cmd,      // {RAS_N, CAS_N, WE_N}
    input  logic [1:0] sdram_ba,
    input  logic [12:0] sdram_addr
);
    localparam logic [3:0] PH_WAIT = 4'd4, PH_IDLE = 4'd5, PH_ACT = 4'd6, PH_READ = 4'd7,
        PH_WRITE = 4'd8, PH_RECOVERY = 4'd9, PH_PRE = 4'd10, PH_REFRESH = 4'd11, PH_COMPLETE = 4'd12;
    localparam logic [2:0] CMD_NOP = 3'b111, CMD_READ = 3'b101, CMD_WRITE = 3'b100, CMD_ACT = 3'b011,
        CMD_PRE = 3'b010, CMD_REF = 3'b001, CMD_MRS = 3'b000;
    localparam logic [1:0] OWN_FETCH = 2'd1, OWN_DATA = 2'd2, OWN_FILL = 2'd3;

    logic [31:0] now, accept_at, fetch_enq [8], fill_enq [8], data_enq;
    logic [12:0] open_row [4];
    logic [3:0] row_seen, refreshed_since_act;
    logic refresh_window, last_was_write, op_seen;
    logic [31:0] unused_run_a, unused_run_b, unused_run_c, unused_run_d;
    logic cmd_valid, act, rd_cmd, wr_cmd, blocked;

    assign cmd_valid = !sdram_cs_n;
    assign act = cmd_valid && sdram_cmd == CMD_ACT;
    assign rd_cmd = cmd_valid && sdram_cmd == CMD_READ;
    assign wr_cmd = cmd_valid && sdram_cmd == CMD_WRITE;
    assign blocked = sdram_req_valid && !sdram_req_ready;

    localparam int NB = 44;
    // Data-bus beats from the pin commands: a WRITE carries its eight beats
    // from the command cycle, a READ's eight beats are captured from
    // READ + SDRAM_READ_CAPTURE (bus_q holds the scheduled future beats)
    localparam logic [15:0] BEATS = (16'h0001 << n2l_sdram_pkg::SDRAM_BURST_BEATS) - 16'h0001;
    localparam logic [15:0] READ_BEATS = BEATS << READ_CAPTURE;
    logic [15:0] bus_q, bus_now;
    assign bus_now = bus_q | (wr_cmd ? BEATS : 16'h0000) | (rd_cmd ? READ_BEATS : 16'h0000);
    localparam string NAMES [NB] = '{
        "mc.enqueue.fetch", "mc.enqueue.data", "mc.enqueue.fill",
        "mc.grant.write", "mc.grant.fill", "mc.grant.data", "mc.grant.fetch", "mc.grant.write_urgent",
        "mc.forward.fetch", "mc.forward.data", "mc.forward.fill",
        "mc.post.line_write", "mc.post.word_write", "mc.wb_merge",
        "mc.wait.fetch", "mc.wait.data", "mc.wait.fill", "mc.wait.write",
        "mc.inflight_read", "mc.inflight_write", "mc.idle_with_work", "mc.idle",
        "mc.sdram_blocked.refresh", "mc.sdram_blocked.busy",
        "sdram.cmd.nop", "sdram.cmd.read", "sdram.cmd.write", "sdram.cmd.activate",
        "sdram.cmd.precharge", "sdram.cmd.refresh", "sdram.cmd.mode",
        "sdram.act.row_same", "sdram.act.row_conflict", "sdram.act.row_first",
        "sdram.turnaround.wr_to_rd", "sdram.turnaround.rd_to_wr",
        "sdram.phase.idle", "sdram.phase.timing", "sdram.phase.data", "sdram.phase.refresh",
        "sdram.phase.other", "sdram.act.row_same_no_refresh", "sdram.data_idle_with_work", "sdram.data_beats"
    };
    logic [NB-1:0] inc;
    always_comb begin
        logic any_work;
        any_work = fetch_cand || data_cand || fill_cand || (wb_count != 0);
        inc = '0;
        inc[0] = fetch_req_valid && fetch_req_ready;
        inc[1] = data_req_valid && data_req_ready;
        inc[2] = fill_req_valid && fill_req_ready;
        inc[3] = accept && pick_write;
        inc[4] = accept && pick_fill;
        inc[5] = accept && pick_data;
        inc[6] = accept && pick_fetch;
        inc[7] = accept && pick_write && wb_urgent;
        inc[8] = forward_valid && forward_owner == OWN_FETCH;
        inc[9] = forward_valid && forward_owner == OWN_DATA;
        inc[10] = forward_valid && forward_owner == OWN_FILL;
        inc[11] = line_write;
        inc[12] = word_write;
        inc[13] = wb_merge;
        // A pending class not served this cycle (arbitration or service wait)
        inc[14] = fetch_cand && !(accept && pick_fetch) && !(forward_valid && forward_owner == OWN_FETCH);
        inc[15] = data_cand && !(accept && pick_data) && !(forward_valid && forward_owner == OWN_DATA);
        inc[16] = fill_cand && !(accept && pick_fill) && !(forward_valid && forward_owner == OWN_FILL);
        inc[17] = (wb_count != 0) && !(accept && pick_write);
        inc[18] = inflight && !inflight_write;
        inc[19] = inflight && inflight_write;
        inc[20] = !inflight && any_work && !accept && !forward_valid;
        inc[21] = !inflight && !any_work;
        inc[22] = blocked && (refresh_window || sdram_phase == PH_REFRESH || sdram_phase == PH_IDLE);
        inc[23] = blocked && !(refresh_window || sdram_phase == PH_REFRESH || sdram_phase == PH_IDLE);
        inc[24] = cmd_valid && sdram_cmd == CMD_NOP;
        inc[25] = rd_cmd;
        inc[26] = wr_cmd;
        inc[27] = act;
        inc[28] = cmd_valid && sdram_cmd == CMD_PRE;
        inc[29] = cmd_valid && sdram_cmd == CMD_REF;
        inc[30] = cmd_valid && sdram_cmd == CMD_MRS;
        inc[31] = act && row_seen[sdram_ba] && open_row[sdram_ba] == sdram_addr;
        inc[32] = act && row_seen[sdram_ba] && open_row[sdram_ba] != sdram_addr;
        inc[33] = act && !row_seen[sdram_ba];
        inc[34] = rd_cmd && op_seen && last_was_write;
        inc[35] = wr_cmd && op_seen && !last_was_write;
        inc[36] = sdram_phase == PH_IDLE;
        inc[37] = (sdram_phase == PH_WAIT && !refresh_window) || sdram_phase == PH_ACT ||
                  sdram_phase == PH_RECOVERY || sdram_phase == PH_PRE || sdram_phase == PH_COMPLETE;
        inc[38] = sdram_phase == PH_READ || sdram_phase == PH_WRITE;
        inc[39] = sdram_phase == PH_REFRESH || (sdram_phase == PH_WAIT && refresh_window);
        inc[40] = !(sdram_phase inside {PH_WAIT, PH_IDLE, PH_ACT, PH_READ, PH_WRITE, PH_RECOVERY,
                                        PH_PRE, PH_REFRESH, PH_COMPLETE});
        // An ACT reopening the bank's last row with no REFRESH in between (the
        // row an open-row policy could have kept), data-bus idle cycles (no
        // beat on DQ) while the memory controller holds legal work, and beats
        inc[41] = inc[31] && !refreshed_since_act[sdram_ba];
        inc[42] = !bus_now[0] && any_work;
        inc[43] = bus_now[0];
    end
    logic dump_mem, dump_pin;
    assign dump_mem = dump && mem_last;
    // MC50's CPU-aligned level spans two controller100 edges. The existing
    // controller phase qualifier selects one, without changing count sampling.
    assign dump_pin = dump_mem && ctrl_mc_last;
    // Transaction events are exact fast-edge counts. Duration/occupancy banks
    // sample CPU edges, so fast MC residency never multiplies CPU cycle units.
    n2l_perf_bank #(.N(14), .NAMES(NAMES[0:13])) u_mc_events (
        .clk(clk_mc), .en, .phase, .inc(inc[13:0]), .dump(dump_mem), .fd);
    n2l_perf_bank #(.N(10), .NAMES(NAMES[14:23])) u_mc_cycles (
        .clk, .en, .phase, .inc(inc[23:14]), .dump, .fd);
    n2l_perf_bank #(.N(NB-24), .NAMES(NAMES[24:43])) u_pin_bank (
        .clk(clk_mem), .en, .phase, .inc(inc[43:24]), .dump(dump_pin), .fd);

    // Slow-domain timestamps stay in CPU cycles; command/beat tracking uses
    // the controller clock so no subcycle command is missed.
    always @(posedge clk) begin
        if (rst) now <= 0;
        else now <= now + 1;
        if (fetch_req_valid && fetch_req_ready) fetch_enq[fetch_req_id] <= now;
        if (fill_req_valid && fill_req_ready) fill_enq[fill_req_id] <= now;
        if (data_req_valid && data_req_ready) data_enq <= now;
    end
    // Accept/service may happen between CPU edges; their timestamp is the
    // current CPU counter, never a fast-cycle counter.
    always @(posedge clk_mc) begin
        if (rst) accept_at <= 0;
        else if (accept) accept_at <= now;
    end
    always @(posedge clk_mem) begin
        if (rst) begin
            row_seen <= '0;
            refreshed_since_act <= '0;
            bus_q <= '0;
            refresh_window <= 1'b0;
            op_seen <= 1'b0;
            last_was_write <= 1'b0;
        end else begin
            bus_q <= bus_now >> 1;
            if (cmd_valid && sdram_cmd == CMD_REF) refreshed_since_act <= '1;
            if (act) begin
                row_seen[sdram_ba] <= 1'b1;
                open_row[sdram_ba] <= sdram_addr;
                refreshed_since_act[sdram_ba] <= 1'b0;
            end
            if (rd_cmd || wr_cmd) begin
                op_seen <= 1'b1;
                last_was_write <= wr_cmd;
            end
            if (sdram_phase == PH_REFRESH) refresh_window <= 1'b1;
            else if (sdram_phase != PH_WAIT) refresh_window <= 1'b0;
        end
    end

    n2l_perf_occupancy #(.NAME("mc.fetch_q"), .CAPACITY(2)) u_fq (
        .clk, .en, .phase, .occupancy(32'(fetch_q_count)), .dump, .fd);
    n2l_perf_occupancy #(.NAME("mc.fill_q"), .CAPACITY(5)) u_dq (
        .clk, .en, .phase, .occupancy(32'(fill_q_count)), .dump, .fd);
    n2l_perf_occupancy #(.NAME("mc.data_slot"), .CAPACITY(1)) u_ds (
        .clk, .en, .phase, .occupancy(32'(data_slot_valid)), .dump, .fd);
    n2l_perf_occupancy #(.NAME("mc.wb"), .CAPACITY(4)) u_wb (
        .clk, .en, .phase, .occupancy(32'(wb_count)), .dump, .fd);
    n2l_perf_occupancy #(.NAME("mc.outstanding_reads"), .CAPACITY(8)) u_out (
        .clk, .en, .phase,
        .occupancy(32'(fetch_q_count) + 32'(fill_q_count) + 32'(data_slot_valid) + 32'(inflight && !inflight_write)),
        .dump, .fd);
    logic hs_valid_q, hs_accept_q, hs_ready_q;
    logic hs_valid, hs_accept, hs_ready;
    always @(posedge clk_mc) begin
        if (rst || mem_last) begin
            hs_valid_q <= 1'b0;
            hs_accept_q <= 1'b0;
            hs_ready_q <= 1'b0;
        end else begin
            hs_valid_q <= hs_valid_q || sdram_req_valid;
            hs_accept_q <= hs_accept_q || (sdram_req_valid && sdram_req_ready);
            hs_ready_q <= hs_ready_q || sdram_req_ready;
        end
    end
    assign hs_valid = hs_valid_q || sdram_req_valid;
    assign hs_accept = hs_accept_q || (sdram_req_valid && sdram_req_ready);
    assign hs_ready = hs_accept || (!hs_valid && (hs_ready_q || sdram_req_ready));
    n2l_perf_handshake #(.NAME("mc.sdram_req")) u_hs (
        .clk, .en, .phase, .valid(hs_valid), .ready(hs_ready), .dump, .fd,
        .blocked_run(unused_run_a));
    n2l_perf_burst #(.NAME("mc.busy")) u_busy (
        .clk, .en, .phase, .cond(inflight), .dump, .fd, .run_length(unused_run_b));
    n2l_perf_burst #(.NAME("mc.held")) u_held (
        .clk, .en, .phase, .cond(held), .dump, .fd, .run_length(unused_run_c));
    n2l_perf_burst #(.NAME("sdram.busy")) u_sbusy (
        .clk(clk_mem), .en, .phase, .cond(sdram_phase != PH_IDLE), .dump(dump_pin), .fd, .run_length(unused_run_d));
    n2l_perf_hist #(.NAME("sdram.act_bank"), .BINS(4), .LOG2(1'b0)) u_bank_hist (
        .clk(clk_mem), .en, .phase, .valid(act), .value(32'(sdram_ba)), .dump(dump_pin), .fd);
    n2l_perf_hist #(.NAME("sdram.act_row_log2"), .BINS(15), .LOG2(1'b1)) u_row_hist (
        .clk(clk_mem), .en, .phase, .valid(act), .value(32'(sdram_addr)), .dump(dump_pin), .fd);

    // Service latencies: MC acceptance to the controller's capture of the
    // first read beat (READ command + the package read capture), to read
    // completion, and write completion.
    n2l_perf_hist #(.NAME("sdram.read_first_data"), .BINS(66), .LOG2(1'b0)) u_first (
        .clk(clk_mem), .en, .phase, .valid(rd_cmd), .value(now - accept_at + 32'((READ_CAPTURE + MEMORY_RATIO - 1) / MEMORY_RATIO)), .dump(dump_pin), .fd);
    n2l_perf_hist #(.NAME("mc.read_service"), .BINS(66), .LOG2(1'b0)) u_rsvc (
        .clk(clk_mc), .en, .phase, .valid(read_done), .value(now - accept_at), .dump(dump_mem), .fd);
    n2l_perf_hist #(.NAME("mc.write_service"), .BINS(66), .LOG2(1'b0)) u_wsvc (
        .clk(clk_mc), .en, .phase, .valid(write_done), .value(now - accept_at), .dump(dump_mem), .fd);
    // Queue wait (enqueue to grant or forward) and end-to-end latency (enqueue
    // to the registered late response) per traffic class.
    n2l_perf_hist #(.NAME("mc.queue_wait.fetch"), .BINS(130), .LOG2(1'b0)) u_qw_f (
        .clk(clk_mc), .en, .phase,
        .valid((accept && pick_fetch) || (forward_valid && forward_owner == OWN_FETCH)),
        .value(now - fetch_enq[forward_valid ? forward_id : pick_id]), .dump(dump_mem), .fd);
    n2l_perf_hist #(.NAME("mc.queue_wait.fill"), .BINS(130), .LOG2(1'b0)) u_qw_d (
        .clk(clk_mc), .en, .phase,
        .valid((accept && pick_fill) || (forward_valid && forward_owner == OWN_FILL)),
        .value(now - fill_enq[forward_valid ? forward_id : pick_id]), .dump(dump_mem), .fd);
    n2l_perf_hist #(.NAME("mc.queue_wait.data"), .BINS(130), .LOG2(1'b0)) u_qw_a (
        .clk(clk_mc), .en, .phase,
        .valid((accept && pick_data) || (forward_valid && forward_owner == OWN_DATA)),
        .value(now - data_enq), .dump(dump_mem), .fd);
    n2l_perf_hist #(.NAME("mc.latency.fetch"), .BINS(130), .LOG2(1'b0)) u_lat_f (
        .clk, .en, .phase, .valid(fetch_late), .value(now - fetch_enq[fetch_late_id]), .dump, .fd);
    n2l_perf_hist #(.NAME("mc.latency.fill"), .BINS(130), .LOG2(1'b0)) u_lat_d (
        .clk, .en, .phase, .valid(fill_late), .value(now - fill_enq[fill_late_id]), .dump, .fd);
    n2l_perf_hist #(.NAME("mc.latency.data"), .BINS(130), .LOG2(1'b0)) u_lat_a (
        .clk, .en, .phase, .valid(data_late), .value(now - data_enq), .dump, .fd);
endmodule
