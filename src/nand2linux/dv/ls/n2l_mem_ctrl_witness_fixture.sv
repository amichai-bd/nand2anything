// Production memory-controller witness (native, self-checking).
//
// Drives ONLY the public ports of n2l_mem_ctrl: posted word writes
// (wr_req_Q103H), the SDRAM request handshake (sdram_req_ready), write
// completion (sdram_idle) and reset. No DUT internals are forced or read.
//
// Positive run (no plusarg): legal buffered writes in every write-buffer slot
// with the SDRAM controller stalled (sdram_req_ready low), FIFO order and
// merged mask of the drained requests, wr_ready timing (the buffer takes a
// write next cycle and the one after: ready while count <= 2), slot wrap and
// reuse (eight allocations over the four entries), writes_pending, and a
// mid-buffer reset observed externally: no request is presented and no write
// is pending afterwards (this does not prove every internal bit cleared; no
// post-reset allocation, overlapping-byte merge, read forwarding or
// simultaneous allocation/pop is covered here). The run ends with `$finish`
// after printing one PASS line.
//
// Negative run (+WITNESS_SLOT=k, k in 0..3): k legal allocations (with one
// pop where the ready contract requires it) so the write-buffer tail is k,
// then one posted word write whose line lies outside the RAM window
// (byte address 0x8400_0000, the first line above the 64 MiB window; slots
// keep legal lines otherwise). The controller's own assertion
// mem_ctrl_addr_in_window must fail exactly once with the original identity
//   N2A_ASSERT <fixture>.dut.mem_ctrl_addr_in_window.mem_ctrl_addr_in_window failed
// followed by the simulator's `Verilog $stop`. The fixture never reaches its
// PASS line in a negative run; a run that does is a false accept.
//
// Edge table of the negative case (clock period 80 ns, rising edges R1, R2,
// R3 ...; the driver changes inputs at falling edges):
//   before R1  wr_en with the out-of-window line is presented
//   R1         the controller allocates the entry: wb_Q1H[k] <= {1, illegal}
//   R2         preponed sampling sees the entry; $past still holds the R1
//              sample (entry invalid) so the property is true at R2
//   R3         $past now holds the R2 sample (valid, illegal) -> property
//              false -> one %Error report, then $stop
// The fixture prints the R1 time and the expected R3 time; the oracle must
// match the report's time stamp to R3 exactly, not just the message.
//
// Contract words: a request never crosses the RAM window; every posted write
// is buffered and drained in order; the buffer never overflows under the
// ready rule; after reset no buffered write is presented or pending.
`include "src/common/rtl/macros.vh"
module n2l_mem_ctrl_witness_fixture;
    import n2l_pkg::*;
    import n2l_sdram_pkg::*;

    localparam int LINE_ADDR_W = CACHE_LINE_ADDR_W;
    // Legal lines: the first lines of the RAM window. Illegal: the first line
    // above it (byte 0x8400_0000) and byte address zero.
    localparam logic [LINE_ADDR_W-1:0] LEGAL_LINE0   = LINE_ADDR_W'(N2L_RAM_BASE_ADDR >> CACHE_LINE_OFFSET_W);
    localparam logic [LINE_ADDR_W-1:0] ILLEGAL_ABOVE = LINE_ADDR_W'((N2L_RAM_BASE_ADDR + N2L_RAM_SIZE_BYTES) >> CACHE_LINE_OFFSET_W);

    logic clk;
    logic rst;
    t_mem_line_req  fetch_line_req, data_line_req, fill_line_req;
    t_mem_line_resp fetch_line_resp, data_line_resp, fill_line_resp;
    logic fetch_late, data_late, fill_late;
    logic [CACHE_LINE_W-1:0] fetch_late_line, data_late_line, fill_late_line;
    t_mem_word_req  wr_req_Q103H;
    t_mem_line_wr   wr_line_req;
    logic wr_ready, resp_same_cycle, writes_pending, unused_drained;
    logic sdram_req_valid, sdram_req_write;
    logic [SDRAM_ADDR_W-1:0] sdram_req_address;
    logic [SDRAM_LINE_W-1:0] sdram_req_data;
    logic [SDRAM_MASK_W-1:0] sdram_req_mask;
    logic sdram_req_ready, sdram_resp_valid, sdram_idle, sdram_initialized;
    logic [SDRAM_LINE_W-1:0] sdram_resp_data;
    logic [31:0] sdram_refresh_count;

    n2l_pkg::t_pmon_events unused_pmon_events;
    logic unused_mc_fetch_ready, unused_mc_data_ready, unused_mc_fill_ready;
    logic [2:0] unused_mc_fetch_id, unused_mc_fill_id;
    logic [27:0] unused_mc_fill_addr;
    logic [n2l_sdram_pkg::MC_WB_CNT_W-1:0] unused_wr_free;
    logic [1:0] unused_fetch_queue_count;
    logic [2:0] unused_fill_queue_count;
    n2l_mem_ctrl dut (
        .return_delivered(3'b000), .posted_write_permission(1'b0), .cpu_tick(1'b1), .fetch_queue_count(unused_fetch_queue_count), .fill_queue_count(unused_fill_queue_count),
        .fetch_req_ready(unused_mc_fetch_ready), .data_req_ready(unused_mc_data_ready), .fill_req_ready(unused_mc_fill_ready),
        .fetch_req_id(3'd0), .fill_req_id(3'd0), .fill_req_demand(1'b0),
        .fill_promote_valid(1'b0), .fill_promote_line(28'd0),
        .fetch_late_id(unused_mc_fetch_id), .fill_late_id(unused_mc_fill_id), .fill_late_addr(unused_mc_fill_addr),
        .pmon_events (unused_pmon_events),
        .clk(clk), .rst(rst),
        .fetch_line_req(fetch_line_req), .fetch_line_resp(fetch_line_resp), .fetch_late(fetch_late), .fetch_late_line(fetch_late_line),
        .data_line_req(data_line_req),   .data_line_resp(data_line_resp),   .data_late(data_late),   .data_late_line(data_late_line),
        .fill_line_req(fill_line_req),   .fill_line_resp(fill_line_resp),   .fill_late(fill_late),   .fill_late_line(fill_late_line),
        .wr_req_Q103H(wr_req_Q103H), .wr_line_req(wr_line_req),
        .wr_ready(wr_ready), .wr_free(unused_wr_free), .resp_same_cycle(resp_same_cycle), .writes_pending(writes_pending),
        .quiesce(1'b0), .drained(unused_drained),
        .sdram_req_valid(sdram_req_valid), .sdram_req_write(sdram_req_write), .sdram_req_address(sdram_req_address),
        .sdram_req_data(sdram_req_data), .sdram_req_mask(sdram_req_mask), .sdram_req_ready(sdram_req_ready),
        .sdram_resp_valid(sdram_resp_valid), .sdram_resp_data(sdram_resp_data), .sdram_idle(sdram_idle),
        .sdram_initialized(sdram_initialized), .sdram_refresh_count(sdram_refresh_count)
    );

    // The unread response ports are witnessed here so the fixture itself is
    // warning-clean; they carry no information in a write-only run.
    logic unused_responses;
    assign unused_responses = ^{fetch_line_resp, data_line_resp, fill_line_resp, fetch_late, data_late, fill_late,
                                fetch_late_line, data_late_line, fill_late_line, resp_same_cycle, unused_drained};

    always #40ns clk <= ~clk;

    int slot;
    localparam int DEFAULT_SLOT = -1;
    `N2A_PLUSARG_INT(slot, "WITNESS_SLOT=%d", DEFAULT_SLOT)

    int errors;
    int posted;      // words posted by the driver
    int drained;     // write requests accepted by the (modelled) SDRAM controller
    time period;     // measured rising-edge period in the simulator's time unit
    time t_r1;       // capture edge of the out-of-window post (negative case)

    // Drive one posted word write for the whole clock: word address = byte
    // address >> 2; the mask is the lane enables shifted by the word offset.
    task automatic post_word(input logic [31:0] byte_addr, input logic [3:0] lanes, input logic [31:0] word);
        @(negedge clk);
        if (!wr_ready) begin
            $display("FAIL witness: driver would post while wr_ready is low (contract wr_ready_honoured)");
            errors++;
        end
        wr_req_Q103H = '{rd_en: 1'b0, wr_en: 1'b1, word_idx: byte_addr >> 2, lane_wr_en: lanes, wr_word: word};
        posted++;
        @(negedge clk);
        wr_req_Q103H = '0;
    endtask

    // Accept exactly one SDRAM request (a write here) and complete it: ready
    // for one clock, then idle so the controller's in-flight write finishes.
    // A 128-bit line holding `word` in word position `word_slot`, zero elsewhere.
    function automatic logic [SDRAM_LINE_W-1:0] lane_word(input logic [31:0] word, input int word_slot);
        logic [SDRAM_LINE_W-1:0] line;
        line = '0;
        line[word_slot*32 +: 32] = word;
        return line;
    endfunction

    // Only the bytes the mask enables are contractual; other bytes of the
    // presented line have no defined value and are not compared.
    task automatic drain_one(input logic [LINE_ADDR_W-1:0] expect_line, input logic [SDRAM_MASK_W-1:0] expect_mask,
                             input logic [SDRAM_LINE_W-1:0] expect_data);
        @(negedge clk);
        if (!(sdram_req_valid && sdram_req_write)) begin
            $display("FAIL witness: no write presented for drain %0d", drained);
            errors++;
        end
        if (sdram_req_address != SDRAM_ADDR_W'({expect_line, {CACHE_LINE_OFFSET_W{1'b0}}} - N2L_RAM_BASE_ADDR)) begin
            $display("FAIL witness: drain %0d address %h expected line %h", drained, sdram_req_address, expect_line);
            errors++;
        end
        if (sdram_req_mask != expect_mask) begin
            $display("FAIL witness: drain %0d mask %h expected %h", drained, sdram_req_mask, expect_mask);
            errors++;
        end
        for (int b = 0; b < SDRAM_MASK_W; b++) begin
            if (expect_mask[b] && (sdram_req_data[b*8 +: 8] !== expect_data[b*8 +: 8])) begin
                $display("FAIL witness: drain %0d byte %0d %h expected %h", drained, b, sdram_req_data[b*8 +: 8], expect_data[b*8 +: 8]);
                errors++;
            end
        end
        sdram_req_ready = 1'b1;
        @(negedge clk);
        sdram_req_ready = 1'b0;
        drained++;
        sdram_idle = 1'b1;        // the burst is in the device
        @(negedge clk);
        sdram_idle = 1'b0;
    endtask

    task automatic expect_ready(input logic value, input string what);
        #1ns;
        if (wr_ready !== value) begin
            $display("FAIL witness: wr_ready=%b expected %b (%s)", wr_ready, value, what);
            errors++;
        end
    endtask

    task automatic apply_reset;
        rst = 1'b1;
        repeat (2) @(negedge clk);
        rst = 1'b0;
    endtask

    initial begin
        clk = 1'b0;
        rst = 1'b1;
        fetch_line_req = '0; data_line_req = '0; fill_line_req = '0;
        wr_req_Q103H = '0; wr_line_req = '0;
        sdram_req_ready = 1'b0; sdram_resp_valid = 1'b0; sdram_resp_data = '0;
        sdram_idle = 1'b0; sdram_initialized = 1'b1; sdram_refresh_count = '0;
        errors = 0; posted = 0; drained = 0;
        @(posedge clk); period = $time;
        @(posedge clk); period = $time - period;
        @(negedge clk);
        rst = 1'b0;
        @(negedge clk);
        expect_ready(1'b1, "empty buffer");
        if (writes_pending) begin $display("FAIL witness: writes_pending after reset"); errors++; end

        if (slot >= 0) begin
            //------------------------------------------------------------
            // Negative: legal fills so the tail reaches `slot`, then one
            // out-of-window word write into that slot. The controller's
            // assertion stops the simulation; reaching PASS is a false accept.
            //------------------------------------------------------------
            if (slot > 3) begin $display("FAIL witness: WITNESS_SLOT must be 0..3"); $fatal(1, "bad plusarg"); end
            // Three legal allocations at most before the ready rule stops the driver
            // (ready while count <= 2); each lands in slot k because the tail starts at 0.
            for (int k = 0; k < slot; k++) begin
                post_word(N2L_RAM_BASE_ADDR + 32'(k) * 32'd16, 4'hf, 32'h1000_0000 + 32'(k));
            end
            if (slot == 3) begin
                // count is 3 (ready low): pop the oldest entry so the driver may post
                // again without violating wr_ready_honoured; the tail is already 3.
                drain_one(LEGAL_LINE0 + LINE_ADDR_W'(0), 16'h000f, lane_word(32'h1000_0000, 0));
            end
            expect_ready(1'b1, "before the out-of-window post");
            @(negedge clk);
            wr_req_Q103H = '{rd_en: 1'b0, wr_en: 1'b1, word_idx: {ILLEGAL_ABOVE, {CACHE_LINE_OFFSET_W{1'b0}}} >> 2,
                             lane_wr_en: 4'hf, wr_word: 32'hbad0_0000 + 32'(slot)};
            posted++;
            @(posedge clk);
            // R1: the entry is captured at this edge; the report is expected at R3,
            // exactly two measured periods later. Printed in the simulator's own
            // time unit so the oracle compares the report's time stamp verbatim.
            t_r1 = $time;
            $display("INFO witness: out-of-window line %h posted into write-buffer slot %0d; capture edge R1 at %0t; expected mem_ctrl_addr_in_window report at R3 = %0t",
                     ILLEGAL_ABOVE, slot, t_r1, t_r1 + 2 * period);
            @(negedge clk);
            wr_req_Q103H = '0;
            repeat (4) @(negedge clk);
            // Still running: the assertion did not fire.
            $display("FAIL witness: out-of-window write in slot %0d was accepted without mem_ctrl_addr_in_window failing", slot);
            $fatal(1, "witness negative case did not trigger the assertion");
        end

        //----------------------------------------------------------------
        // Positive: four legal writes into the four slots while stalled, with
        // the ready rule respected; then drain in FIFO order with exact
        // address/mask/data; then wrap/reuse; then merge; then reset clears.
        //----------------------------------------------------------------
        for (int k = 0; k < 3; k++) begin
            post_word(N2L_RAM_BASE_ADDR + 32'(k) * 32'd16 + 32'd4, 4'hf, 32'h2000_0000 + 32'(k));
        end
        expect_ready(1'b0, "three buffered writes");
        if (!writes_pending) begin $display("FAIL witness: writes_pending low with three buffered"); errors++; end
        drain_one(LEGAL_LINE0 + LINE_ADDR_W'(0), 16'h00f0, lane_word(32'h2000_0000, 1));   // slot 0 -> head 1, tail 3
        expect_ready(1'b1, "after one pop");
        post_word(N2L_RAM_BASE_ADDR + 32'd3 * 32'd16 + 32'd8, 4'h3, 32'h2000_0003);  // slot 3 (halfword lanes)
        expect_ready(1'b0, "three buffered again");
        drain_one(LEGAL_LINE0 + LINE_ADDR_W'(1), 16'h00f0, lane_word(32'h2000_0001, 1));   // slot 1
        drain_one(LEGAL_LINE0 + LINE_ADDR_W'(2), 16'h00f0, lane_word(32'h2000_0002, 1));   // slot 2
        // halfword lanes: only the two enabled bytes of word 2 are compared
        drain_one(LEGAL_LINE0 + LINE_ADDR_W'(3), 16'h0300, lane_word(32'h2000_0003, 2));   // slot 3 -> head 0 (wrap)
        @(negedge clk);
        if (writes_pending) begin $display("FAIL witness: writes_pending after full drain"); errors++; end
        // Reuse: slots 0..3 again after the wrap, then a same-line merge into slot 0.
        for (int k = 0; k < 2; k++) begin
            post_word(N2L_RAM_BASE_ADDR + 32'(16 + k) * 32'd16, 4'hf, 32'h3000_0000 + 32'(k));
        end
        post_word(N2L_RAM_BASE_ADDR + 32'd16 * 32'd16 + 32'd12, 4'hf, 32'h3333_0000);  // merges into the first entry (word 3)
        expect_ready(1'b1, "two entries after a merge");
        // merged entry: word 0 from the first post AND word 3 from the merge, both compared
        drain_one(LEGAL_LINE0 + LINE_ADDR_W'(16), 16'hf00f, lane_word(32'h3000_0000, 0) | lane_word(32'h3333_0000, 3));
        drain_one(LEGAL_LINE0 + LINE_ADDR_W'(17), 16'h000f, lane_word(32'h3000_0001, 0));
        // Reset with two buffered entries: externally nothing is presented or pending.
        post_word(N2L_RAM_BASE_ADDR + 32'd40 * 32'd16, 4'hf, 32'h4000_0000);
        post_word(N2L_RAM_BASE_ADDR + 32'd41 * 32'd16, 4'hf, 32'h4000_0001);
        apply_reset();
        @(negedge clk);
        if (sdram_req_valid || writes_pending) begin
            $display("FAIL witness: request or pending write survived reset");
            errors++;
        end
        expect_ready(1'b1, "after reset");
        if (errors != 0) $fatal(1, "witness positive run failed with %0d errors", errors);
        $display("PASS mem_ctrl witness posted=%0d drained=%0d slots wrapped and reused, reset cleared", posted, drained);
        $finish;
    end
endmodule
