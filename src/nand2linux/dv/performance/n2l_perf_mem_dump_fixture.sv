// Passive telemetry unit: actual learned CPU25/MC50/controller100 phases.
module n2l_perf_mem_dump_fixture #(
    parameter int CLOCK_OFFSET_PS = 2000
) (
    input logic rst, en, dump, pin_busy,
    input logic [n2l_perf_pkg::PHASE_W-1:0] phase,
    output logic clk_cpu, clk_mc, clk_ctrl, mem_last, ctrl_mc_last,
    output logic cpu_phase_valid, ctrl_phase_valid
);
    timeunit 1ns;
    timeprecision 1ps;
    initial begin clk_cpu = 0; #(CLOCK_OFFSET_PS * 1ps); forever #20ns clk_cpu = !clk_cpu; end
    initial begin clk_mc = 1; #(CLOCK_OFFSET_PS * 1ps); forever #10ns clk_mc = !clk_mc; end
    initial begin clk_ctrl = 1; #(CLOCK_OFFSET_PS * 1ps); forever #5ns clk_ctrl = !clk_ctrl; end
    n2l_memory_phase #(.CLOCK_RATIO(2)) u_cpu_phase (
        .clk_slow(clk_cpu), .clk_fast(clk_mc), .rst(rst),
        .phase_valid(cpu_phase_valid), .fast_last(mem_last)
    );
    n2l_memory_phase #(.CLOCK_RATIO(2)) u_ctrl_phase (
        .clk_slow(clk_mc), .clk_fast(clk_ctrl), .rst(rst),
        .phase_valid(ctrl_phase_valid), .fast_last(ctrl_mc_last)
    );
    for (genvar old_gate = 0; old_gate < 2; old_gate++) begin : g_observer
        int fd;
        initial fd = $fopen($sformatf("dump-monitor-%0d.txt", old_gate), "w");
        always @(negedge clk_ctrl) $fflush(fd);
        n2l_perf_mem #(.MEMORY_RATIO(4), .READ_CAPTURE(3)) u_observer (
            .clk(clk_cpu),
            .clk_mem(clk_ctrl),
            .clk_mc(clk_mc),
            .mem_last(mem_last),
            .ctrl_mc_last(old_gate ? 1'b1 : ctrl_mc_last),
            .rst(rst),
            .en(en),
            .phase(phase),
            .dump(dump),
            .fd(fd),
            .fetch_req_valid('0),
            .fetch_req_ready('0),
            .fetch_req_id('0),
            .data_req_valid('0),
            .data_req_ready('0),
            .fill_req_valid('0),
            .fill_req_ready('0),
            .fill_req_id('0),
            .line_write(1'b1),
            .word_write('0),
            .fetch_q_count('0),
            .fill_q_count('0),
            .data_slot_valid('0),
            .wb_count('0),
            .wb_merge('0),
            .wb_urgent('0),
            .fetch_cand(1'b1),
            .data_cand('0),
            .fill_cand('0),
            .accept(1'b1),
            .pick_write(phase == 3),
            .pick_fill(phase == 1),
            .pick_data(phase == 2),
            .pick_fetch(phase == 0),
            .pick_id('0),
            .held('0),
            .forward_valid('0),
            .forward_owner('0),
            .forward_id('0),
            .inflight(1'b1),
            .inflight_write('0),
            .read_done(phase != 3),
            .write_done(phase == 3),
            .fetch_late(phase == 0),
            .fetch_late_id('0),
            .data_late(phase == 2),
            .fill_late(phase == 1),
            .fill_late_id('0),
            .sdram_req_valid('0),
            .sdram_req_ready('0),
            .sdram_phase(pin_busy ? 4'd6 : 4'd5),
            .sdram_cs_n(!pin_busy),
            .sdram_cmd(3'b011),
            .sdram_ba('0),
            .sdram_addr('0)
        );
    end
endmodule
