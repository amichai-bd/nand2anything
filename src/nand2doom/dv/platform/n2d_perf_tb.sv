`ifndef SYNTHESIS
// Self-contained native performance harness for the nand2doom product system.
// It preloads a sparse image while reset is held, starts the CPU through real
// UART Reset-PC/Resume packets, then records per-frame cycles, retirements,
// cache events, framebuffer CRCs and VGA rasters. N2D_PERF_SDRAM selects the
// real memory controller with a cycle-level SDRAM device; otherwise the
// two-cycle fast line model is used. All file paths come from plusargs.
module n2d_perf_tb;
    localparam int unsigned CLKS_PER_BIT = 25;
    localparam int unsigned FRAME_BYTES = 320 * 200;
    localparam int unsigned RASTER_CYCLES = 800 * 525;
    localparam logic [31:0] BOOT_MARKER = 32'hD00D3701;
    localparam logic [31:0] SCENE_MARKER = 32'hD00D3703;
    localparam logic [31:0] RUNTIME_FAILURE_MARKER = 32'hD00D37EE;

    bit clk_i;
    logic reset_i = 1'b1, uart_rx_i = 1'b1;
    logic sdram_force_error_i = 1'b0, ps2_clk_i = 1'b1, ps2_data_i = 1'b1;
    logic preload_mode_i = 1'b1, preload_valid_i = 1'b0;
    logic [25:0] preload_address_i = '0;
    logic [2047:0] preload_data_i = '0;
    logic [255:0] preload_byte_enable_i = '0;
    // The full public boundary is connected; the harness reads a subset.
    /* verilator lint_off UNUSEDSIGNAL */
    logic preload_ready_o, preload_response_valid_o, preload_response_error_o;
    logic uart_tx_o, halt_ack_o, observation_valid_o;
    logic [63:0] observation_order_o;
    logic [31:0] observation_pc_o, observation_instruction_o, observation_next_pc_o;
    logic [4:0] observation_rd_address_o;
    logic observation_rd_write_o;
    logic [31:0] observation_rd_write_data_o;
    logic observation_memory_valid_o, observation_memory_write_o;
    logic [31:0] observation_memory_address_o, observation_memory_read_data_o;
    logic [31:0] observation_memory_write_data_o;
    logic [3:0] observation_memory_read_mask_o, observation_memory_write_mask_o;
    logic observation_trap_o;
    logic [31:0] observation_cause_o, observation_trap_value_o;
    logic framebuffer_write_valid_o;
    logic [15:0] framebuffer_write_address_o;
    logic [31:0] framebuffer_write_data_o;
    logic [3:0] framebuffer_write_strobe_o;
    logic instruction_hit_event_o, instruction_miss_event_o;
    logic data_hit_event_o, data_miss_event_o;
    logic debug_memory_request_valid_o, ps2_event_consumed_o;
    logic [31:0] system_completion_o, system_tick_o;
    logic [9:0] pixel_x_o, pixel_y_o;
    logic visible_o;
    logic [3:0] vga_red_o, vga_green_o, vga_blue_o;
    logic vga_hsync_o, vga_vsync_o, frame_start_o, frame_end_o;
    logic [31:0] frame_sequence_o;
    /* verilator lint_on UNUSEDSIGNAL */

`ifdef N2D_PERF_SDRAM
    n2d_sdram_system u_dut (.*);
    localparam string BACKEND = "sdram";
`else
    n2d_integrated_system u_dut (.*);
    localparam string BACKEND = "fast";
`endif

    always #20 clk_i = ~clk_i;

    // ------------------------------------------------------------------
    // Run state shared by the stimulus and the monitors.
    longint unsigned cycle, resume_cycle, resume_retired;
    longint unsigned max_cycles = 64'd400_000_000;
    int unsigned frames_wanted;
    int report_fd, trace_fd;
    longint unsigned trace_start, trace_end;
    string ppm_dir;
    bit running;
    logic [7:0] shadow [0:FRAME_BYTES-1];
    bit written [0:FRAME_BYTES-1];
    int unsigned written_count;
    bit boot_seen, scene_marker_seen, scene_done;
    int unsigned frames_after_scene, frame_index;
    longint unsigned frame_start_cycle, frame_start_retire;
    bit frame_open;
    longint unsigned ihit, imiss, dhit, dmiss;
    longint unsigned frame_ihit, frame_imiss, frame_dhit, frame_dmiss;
    // Exclusive post-resume cycle buckets. They sum to stall_accounted.
    // memory: an I-cache line refill or a D-cache writeback/refill is in progress
    // (the fast model or the SDRAM controller is on the critical path).
    // divide: the iterative divider. pipeline: the non-pipelined hit path
    // (fetch request/response, execute, and data response while caches are not
    // servicing a line). halted: debug halt.
    longint unsigned stall_pipeline, stall_memory, stall_divide, stall_halted;
    longint unsigned stall_accounted, line_read, line_write;
    int sample_mode;
    bit [31:0] last_marker;
    // VGA raster capture state.
    bit vga_armed, vga_active;
    string vga_label;
    int unsigned vga_count;
    bit [31:0] vga_crc;
    int vga_fd;
    bit finish_after_vga;

    function automatic logic [31:0] crc32_byte(logic [31:0] crc, logic [7:0] value);
        logic [31:0] c;
        c = crc ^ {24'h0, value};
        for (int bit_index = 0; bit_index < 8; bit_index++)
            c = c[0] ? ((c >> 1) ^ 32'hEDB88320) : (c >> 1);
        return c;
    endfunction

    function automatic logic [31:0] shadow_crc();
        logic [31:0] c = 32'hFFFFFFFF;
        for (int index = 0; index < FRAME_BYTES; index++) c = crc32_byte(c, shadow[index]);
        return ~c;
    endfunction

    function automatic longint unsigned retired();
        return observation_order_o + 64'd1;
    endfunction

    // ------------------------------------------------------------------
    // Stimulus: preload, reset release, UART start.
    task automatic preload_file(input logic [25:0] base, input string path);
        int fd, count;
        logic [7:0] chunk [0:255];
        logic [25:0] address;
        fd = $fopen(path, "rb");
        if (fd == 0) $fatal(1, "cannot open preload file %s", path);
        address = base;
        forever begin
            for (int lane = 0; lane < 256; lane++) chunk[lane] = 8'h0;
            count = $fread(chunk, fd);
            if (count <= 0) break;
            @(negedge clk_i);
            preload_valid_i = 1'b1;
            preload_address_i = address;
            for (int lane = 0; lane < 256; lane++) preload_data_i[lane*8 +: 8] = chunk[lane];
            preload_byte_enable_i = (count >= 256) ? '1 : ((256'(1) << count) - 256'(1));
            address = address + 26'(count);
            if (count < 256) begin
                @(negedge clk_i);
                preload_valid_i = 1'b0;
                break;
            end
        end
        @(negedge clk_i);
        preload_valid_i = 1'b0;
        preload_byte_enable_i = '0;
        $fclose(fd);
        $fdisplay(report_fd, "preload address=0x%07h end=0x%07h path=%s", base, address, path);
    endtask

    task automatic uart_send_byte(input logic [7:0] value);
        @(negedge clk_i) uart_rx_i = 1'b0;
        repeat (CLKS_PER_BIT) @(negedge clk_i);
        for (int bit_index = 0; bit_index < 8; bit_index++) begin
            uart_rx_i = value[bit_index];
            repeat (CLKS_PER_BIT) @(negedge clk_i);
        end
        uart_rx_i = 1'b1;
        repeat (CLKS_PER_BIT) @(negedge clk_i);
    endtask

    initial begin
        string preload_list, uart_list, report_path, trace_path, path;
        int list_fd;
        logic [31:0] tokens [$];
        logic [25:0] base;
        logic [31:0] value;
        if (!$value$plusargs("preload=%s", preload_list)) $fatal(1, "+preload=<list> is required");
        if (!$value$plusargs("uart=%s", uart_list)) $fatal(1, "+uart=<hex byte list> is required");
        if (!$value$plusargs("report=%s", report_path)) $fatal(1, "+report=<path> is required");
        void'($value$plusargs("frames=%d", frames_wanted));
        void'($value$plusargs("max_cycles=%d", max_cycles));
        void'($value$plusargs("sample=%d", sample_mode));
        void'($value$plusargs("ppm_dir=%s", ppm_dir));
        report_fd = $fopen(report_path, "w");
        if (report_fd == 0) $fatal(1, "cannot open report %s", report_path);
        if ($value$plusargs("trace=%s", trace_path)) begin
            trace_fd = $fopen(trace_path, "w");
            void'($value$plusargs("trace_start=%d", trace_start));
            void'($value$plusargs("trace_end=%d", trace_end));
        end
        $fdisplay(report_fd, "start backend=%s frames=%0d max_cycles=%0d", BACKEND, frames_wanted, max_cycles);
        repeat (4) @(negedge clk_i);
        list_fd = $fopen(preload_list, "r");
        if (list_fd == 0) $fatal(1, "cannot open preload list %s", preload_list);
        while ($fscanf(list_fd, "%h %s\n", base, path) == 2) preload_file(base, path);
        $fclose(list_fd);
        @(negedge clk_i);
        preload_mode_i = 1'b0;
        @(negedge clk_i);
        reset_i = 1'b0;
        // SDRAM power-up initialization takes 5,000+ clocks on the real path.
        repeat (8000) @(negedge clk_i);
        list_fd = $fopen(uart_list, "r");
        if (list_fd == 0) $fatal(1, "cannot open UART list %s", uart_list);
        while ($fscanf(list_fd, "%h\n", value) == 1) tokens.push_back(value);
        $fclose(list_fd);
        // Tokens are packet bytes; 0x100 is a response gap. The run starts
        // when the final packet (Resume) has been fully transmitted.
        foreach (tokens[index]) begin
            if (tokens[index] == 32'h100) begin
                if (index == tokens.size() - 1) break;
                repeat (3000) @(negedge clk_i);
            end else uart_send_byte(tokens[index][7:0]);
        end
        resume_cycle = cycle;
        resume_retired = retired();
        running = 1;
        $fdisplay(report_fd, "resumed cycle=%0d retired=%0d", cycle, resume_retired);
    end

    // ------------------------------------------------------------------
    // Monitors sample on the falling edge, after every rising-edge update.
    // They are sequential testbench code, so blocking updates are intended.
    /* verilator lint_off BLKSEQ */
    always @(posedge clk_i) cycle <= cycle + 1;

    // I-cache LINE_REQUEST/LINE_RESPONSE are 3 and 4. D-cache writeback and
    // refill are 3..6. Integer compares avoid depending on the enum types.
    function automatic bit memory_wait();
        logic [2:0] istate;
        logic [3:0] dstate;
        istate = u_dut.u_system.u_icache.regs_q.state;
        dstate = u_dut.u_system.u_dcache.regs_q.state;
        return (istate == 3'd3) || (istate == 3'd4) ||
            ((dstate >= 4'd3) && (dstate <= 4'd6));
    endfunction

    task automatic finish_run(input string status);
        $fdisplay(report_fd, "stall run_cycles=%0d retired=%0d pipeline=%0d memory=%0d divide=%0d halted=%0d ihit=%0d imiss=%0d dhit=%0d dmiss=%0d line_read=%0d line_write=%0d",
                  stall_accounted, retired() - resume_retired, stall_pipeline, stall_memory,
                  stall_divide, stall_halted, ihit, imiss, dhit, dmiss, line_read, line_write);
        $fdisplay(report_fd, "done status=%s cycle=%0d run_cycles=%0d retired=%0d ihit=%0d imiss=%0d dhit=%0d dmiss=%0d",
                  status, cycle, cycle - resume_cycle, retired(), ihit, imiss, dhit, dmiss);
        $fclose(report_fd);
        if (trace_fd != 0) $fclose(trace_fd);
        if (status != "pass" && status != "sample") $fatal(1, "nand2doom perf harness: %s", status);
        $finish;
    endtask

    always @(negedge clk_i) begin
        if (running) begin
            // Stop before accounting the edge where the bound is already met,
            // so stall_accounted equals the done-line run_cycles.
            if (cycle - resume_cycle >= max_cycles)
                finish_run(sample_mode != 0 ? "sample" : "cycle-limit");
            begin
                logic [2:0] core_state;
                core_state = u_dut.u_system.u_core.regs_q.state;
                stall_accounted++;
                if (core_state == 3'd4) stall_divide++;
                else if (core_state == 3'd5) stall_halted++;
                else if (memory_wait()) stall_memory++;
                else stall_pipeline++;
            end
            for (int owner = 0; owner < 3; owner++) begin
                if (u_dut.memory_request_valid[owner] && u_dut.memory_request_ready[owner]) begin
                    if (u_dut.memory_request_write[owner]) line_write++;
                    else line_read++;
                end
            end
            if (instruction_hit_event_o) ihit++;
            if (instruction_miss_event_o) imiss++;
            if (data_hit_event_o) dhit++;
            if (data_miss_event_o) dmiss++;
            if (observation_trap_o) begin
                $fdisplay(report_fd, "trap cycle=%0d pc=0x%08h cause=0x%08h value=0x%08h",
                          cycle, observation_pc_o, observation_cause_o, observation_trap_value_o);
                finish_run("trap");
            end
            if (system_completion_o != last_marker) begin
                last_marker = system_completion_o;
                $fdisplay(report_fd, "marker cycle=%0d value=0x%08h retired=%0d",
                          cycle - resume_cycle, system_completion_o, retired());
                if (system_completion_o == BOOT_MARKER) boot_seen = 1;
                if (system_completion_o == SCENE_MARKER) scene_marker_seen = 1;
                if (system_completion_o == RUNTIME_FAILURE_MARKER
                        || system_completion_o[31:12] == 20'hD00DE)
                    finish_run("runtime-failure-marker");
            end
            if (framebuffer_write_valid_o) begin
                if (framebuffer_write_address_o == 16'h0) begin
                    frame_open = 1;
                    frame_start_cycle = cycle;
                    frame_start_retire = retired();
                    frame_ihit = ihit; frame_imiss = imiss; frame_dhit = dhit; frame_dmiss = dmiss;
                end
                for (int lane = 0; lane < 4; lane++) begin
                    if (framebuffer_write_strobe_o[lane]
                            && 32'(framebuffer_write_address_o) + 32'(lane) < FRAME_BYTES) begin
                        shadow[32'(framebuffer_write_address_o) + 32'(lane)] =
                            framebuffer_write_data_o[lane*8 +: 8];
                        if (!written[32'(framebuffer_write_address_o) + 32'(lane)]) begin
                            written[32'(framebuffer_write_address_o) + 32'(lane)] = 1;
                            written_count++;
                        end
                    end
                end
                if (32'(framebuffer_write_address_o) == FRAME_BYTES - 4 && frame_open) begin
                    frame_open = 0;
                    $fdisplay(report_fd,
                        "frame index=%0d start=%0d end=%0d retired_start=%0d retired_end=%0d crc=0x%08h ihit=%0d imiss=%0d dhit=%0d dmiss=%0d after_scene=%0d",
                        frame_index, frame_start_cycle - resume_cycle, cycle - resume_cycle,
                        frame_start_retire, retired(), shadow_crc(), ihit - frame_ihit,
                        imiss - frame_imiss, dhit - frame_dhit, dmiss - frame_dmiss, scene_done);
                    frame_index++;
                    if (scene_done) begin
                        frames_after_scene++;
                        if (frames_after_scene >= frames_wanted && !vga_armed && !vga_active) begin
                            vga_armed = 1; vga_label = "final"; finish_after_vga = 1;
                        end
                    end
                end
            end
            if (!scene_done && scene_marker_seen && written_count == FRAME_BYTES) begin
                scene_done = 1;
                $fdisplay(report_fd, "scene cycle=%0d retired=%0d crc=0x%08h boot_seen=%0d ihit=%0d imiss=%0d dhit=%0d dmiss=%0d",
                          cycle - resume_cycle, retired(), shadow_crc(), boot_seen, ihit, imiss, dhit, dmiss);
                vga_armed = 1; vga_label = "scene";
                finish_after_vga = (frames_wanted == 0);
            end
        end

        // VGA raster capture: same CRC definition as the cocotb gate (RGB444 as
        // two big-endian bytes per clock over one 800x525 raster from frame start).
            if (vga_armed && !vga_active && frame_start_o) begin
                vga_armed = 0;
                vga_active = 1;
                vga_count = 0;
                vga_crc = 32'hFFFFFFFF;
                if (ppm_dir != "") begin
                    vga_fd = $fopen({ppm_dir, "/doom-", vga_label, "-vga.ppm"}, "wb");
                    $fwrite(vga_fd, "P6\n640 480\n255\n");
                end
            end
            if (vga_active) begin
                vga_crc = crc32_byte(vga_crc, {4'h0, vga_red_o});
                vga_crc = crc32_byte(vga_crc, {vga_green_o, vga_blue_o});
                if (vga_fd != 0 && visible_o)
                    $fwrite(vga_fd, "%c%c%c", {vga_red_o, vga_red_o}, {vga_green_o, vga_green_o},
                            {vga_blue_o, vga_blue_o});
                vga_count++;
                if (vga_count == RASTER_CYCLES) begin
                    vga_active = 0;
                    if (vga_fd != 0) begin $fclose(vga_fd); vga_fd = 0; end
                    $fdisplay(report_fd, "vga label=%s crc=0x%08h cycle=%0d", vga_label, ~vga_crc,
                              cycle - resume_cycle);
                    if (finish_after_vga) finish_run("pass");
                end
            end
    end

    // Optional text trace of retirements, cache events and line traffic.
    always @(negedge clk_i) begin
        if (trace_fd != 0 && running && cycle >= trace_start && cycle < trace_end) begin
            if (observation_valid_o)
                $fdisplay(trace_fd, "%0d R pc=%08h insn=%08h", cycle, observation_pc_o,
                          observation_instruction_o);
            if (instruction_hit_event_o) $fdisplay(trace_fd, "%0d IH", cycle);
            if (instruction_miss_event_o) $fdisplay(trace_fd, "%0d IM", cycle);
            if (data_hit_event_o) $fdisplay(trace_fd, "%0d DH", cycle);
            if (data_miss_event_o) $fdisplay(trace_fd, "%0d DM", cycle);
            for (int owner = 0; owner < 3; owner++)
                if (u_dut.memory_request_valid[owner] && u_dut.memory_request_ready[owner])
                    $fdisplay(trace_fd, "%0d L%0d %s addr=%07h", cycle, owner,
                              u_dut.memory_request_write[owner] ? "W" : "R",
                              u_dut.memory_request_address[owner*26 +: 26]);
            for (int owner = 0; owner < 3; owner++)
                if (u_dut.memory_response_valid[owner])
                    $fdisplay(trace_fd, "%0d L%0d done", cycle, owner);
        end
    end
    /* verilator lint_on BLKSEQ */
endmodule
`endif
