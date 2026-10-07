// #312 study (synthesis/timing feasibility only; not a board design):
// the 100 MHz memory domain of the target configuration on the DE2-115
// device. clk_mem (100 MHz) holds n2l_mem_ctrl and n2l_sdram_ctrl (x32, BL4,
// 10 ns profile); clk_cpu (25 MHz, same PLL, aligned) holds registers that
// stand in for the cache-side TQ interface; the 4:1 crossing is the study
// one (n2l_study_xdom). DRAM_CLK is a 100 MHz PLL output shifted -3000 ps.
// Command/address outputs pass through one clk_mem register each, packed
// into the I/O element (FAST_OUTPUT_REGISTER). The cache side is virtual pins.

`include "src/common/rtl/macros.vh"

module n2l_study312_top (
    input  logic        CLOCK_50,
    input  logic        KEY0,
    // Cache side (virtual pins): requests in, responses out
    input  n2l_pkg::t_mem_line_req fetch_line_req_i, data_line_req_i, fill_line_req_i,
    input  logic [2:0]  fetch_req_id_i, fill_req_id_i,
    input  logic        fill_req_demand_i, fill_promote_valid_i,
    input  logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_promote_line_i,
    input  n2l_pkg::t_mem_word_req wr_req_i,
    input  n2l_pkg::t_mem_line_wr  wr_line_req_i,
    input  logic        quiesce_i,
    output logic        fetch_ready_o, data_ready_o, fill_ready_o, wr_ready_o,
    output logic [n2l_sdram_pkg::MC_WB_CNT_W-1:0] wr_free_o,
    output logic        writes_pending_o, drained_o,
    output logic        fetch_late_o, data_late_o, fill_late_o,
    output logic [2:0]  fetch_late_id_o, fill_late_id_o,
    output logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] fill_late_addr_o,
    output logic [n2l_pkg::CACHE_LINE_W-1:0] fetch_late_line_o, data_late_line_o, fill_late_line_o,
    output n2l_pkg::t_pmon_events pmon_o,
    // SDRAM pins (both x16 parts)
    output logic [12:0] DRAM_ADDR,
    output logic [1:0]  DRAM_BA,
    output logic        DRAM_CAS_N, DRAM_CKE, DRAM_CLK, DRAM_CS_N, DRAM_RAS_N, DRAM_WE_N,
    output logic [3:0]  DRAM_DQM,
    inout  tri   [31:0] DRAM_DQ
);
    localparam int LW = n2l_pkg::CACHE_LINE_W;

    // Clocks: c0 25 MHz (clk_cpu), c1 100 MHz (clk_mem), c2 100 MHz -3 ns (DRAM_CLK)
    logic [4:0] pll_clocks;
    logic       locked, clk_cpu, clk_mem;
    altpll #(
        .intended_device_family ("Cyclone IV E"), .lpm_type ("altpll"), .operation_mode ("NORMAL"),
        .pll_type ("AUTO"), .compensate_clock ("CLK0"), .inclk0_input_frequency (20000),
        .bandwidth_type ("AUTO"),
        .clk0_multiply_by (1), .clk0_divide_by (2), .clk0_duty_cycle (50), .clk0_phase_shift ("0"),
        .clk1_multiply_by (2), .clk1_divide_by (1), .clk1_duty_cycle (50), .clk1_phase_shift ("0"),
        .clk2_multiply_by (2), .clk2_divide_by (1), .clk2_duty_cycle (50), .clk2_phase_shift ("-3000"),
        .port_clk0 ("PORT_USED"), .port_clk1 ("PORT_USED"), .port_clk2 ("PORT_USED"),
        .port_clk3 ("PORT_UNUSED"), .port_clk4 ("PORT_UNUSED"),
        .port_locked ("PORT_USED"), .port_areset ("PORT_USED"), .port_inclk0 ("PORT_USED"),
        .port_inclk1 ("PORT_UNUSED"), .width_clock (5)
    ) u_altpll (
        .inclk ({1'b0, CLOCK_50}), .areset (!KEY0), .clk (pll_clocks), .locked (locked),
        .clkena (6'b111111), .extclkena (4'b1111), .pfdena (1'b1), .pllena (1'b1)
    );
    assign clk_cpu  = pll_clocks[0];
    assign clk_mem  = pll_clocks[1];
    assign DRAM_CLK = pll_clocks[2];

    // One reset, synchronised to clk_cpu (so it changes only at aligned edges)
    logic rst;
    n2l_reset_sync u_rst (.clk(clk_cpu), .async_reset(!KEY0 || !locked), .rst(rst));

    logic last;
    n2l_study_xdom_enable #(.RATIO(4)) u_en (.clk(clk_cpu), .fclk(clk_mem), .rst(rst), .last(last));

    // clk_cpu registers standing in for the TQ-side request registers
    n2l_pkg::t_mem_line_req fetch_q, data_q, fill_q;
    logic [2:0]  fetch_id_q, fill_id_q;
    logic        fill_demand_q, promote_q, quiesce_q;
    logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] promote_line_q;
    n2l_pkg::t_mem_word_req wr_q;
    n2l_pkg::t_mem_line_wr  wr_line_q;
    `N2A_DFF(fetch_q, fetch_line_req_i, clk_cpu)
    `N2A_DFF(data_q, data_line_req_i, clk_cpu)
    `N2A_DFF(fill_q, fill_line_req_i, clk_cpu)
    `N2A_DFF(fetch_id_q, fetch_req_id_i, clk_cpu)
    `N2A_DFF(fill_id_q, fill_req_id_i, clk_cpu)
    `N2A_DFF(fill_demand_q, fill_req_demand_i, clk_cpu)
    `N2A_DFF(promote_q, fill_promote_valid_i, clk_cpu)
    `N2A_DFF(promote_line_q, fill_promote_line_i, clk_cpu)
    `N2A_DFF(wr_q, wr_req_i, clk_cpu)
    `N2A_DFF(wr_line_q, wr_line_req_i, clk_cpu)
    `N2A_DFF(quiesce_q, quiesce_i, clk_cpu)

    // Slow-to-fast qualification (the crossing rule)
    n2l_pkg::t_mem_line_req mc_fetch, mc_data, mc_fill;
    n2l_pkg::t_mem_word_req mc_wr;
    n2l_pkg::t_mem_line_wr  mc_wr_line;
    always_comb begin
        mc_fetch = fetch_q;  mc_fetch.valid = fetch_q.valid && last;
        mc_data  = data_q;   mc_data.valid  = data_q.valid && last;
        mc_fill  = fill_q;   mc_fill.valid  = fill_q.valid && last;
        mc_wr    = wr_q;     mc_wr.wr_en    = wr_q.wr_en && last;  mc_wr.rd_en = wr_q.rd_en && last;
        mc_wr_line = wr_line_q; mc_wr_line.valid = wr_line_q.valid && last;
    end

    logic sdram_req_valid, sdram_req_write, sdram_req_ready, sdram_resp_valid, sdram_idle, sdram_init;
    logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0] sdram_req_address;
    logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0] sdram_req_data, sdram_resp_data;
    logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0] sdram_req_mask;
    logic [31:0] sdram_refresh_count;
    logic m_fetch_late, m_data_late, m_fill_late, m_fetch_ready, m_data_ready, m_fill_ready;
    logic m_wr_ready, m_writes_pending, m_drained, unused_same;
    logic [n2l_sdram_pkg::MC_WB_CNT_W-1:0] m_wr_free;
    logic [2:0]  m_fetch_id, m_fill_id;
    logic [27:0] m_fill_addr;
    logic [LW-1:0] m_fetch_line, m_data_line, m_fill_line;
    n2l_pkg::t_mem_line_resp unused_r0, unused_r1, unused_r2;
    n2l_pkg::t_pmon_events m_pmon;

    n2l_mem_ctrl #(.SLOT_TIMEOUT(n2l_sdram_pkg::MC_SLOT_TIMEOUT * 4)) u_n2l_mem_ctrl (
        .fetch_req_ready(m_fetch_ready), .data_req_ready(m_data_ready), .fill_req_ready(m_fill_ready),
        .fetch_req_id(fetch_id_q), .fill_req_id(fill_id_q), .fill_req_demand(fill_demand_q),
        .fill_promote_valid(promote_q && last), .fill_promote_line(promote_line_q),
        .fetch_late_id(m_fetch_id), .fill_late_id(m_fill_id), .fill_late_addr(m_fill_addr),
        .pmon_events(m_pmon), .clk(clk_mem), .rst(rst),
        .fetch_line_req(mc_fetch), .fetch_line_resp(unused_r0), .fetch_late(m_fetch_late), .fetch_late_line(m_fetch_line),
        .data_line_req(mc_data), .data_line_resp(unused_r1), .data_late(m_data_late), .data_late_line(m_data_line),
        .fill_line_req(mc_fill), .fill_line_resp(unused_r2), .fill_late(m_fill_late), .fill_late_line(m_fill_line),
        .wr_req_Q103H(mc_wr), .wr_line_req(mc_wr_line), .wr_ready(m_wr_ready), .wr_free(m_wr_free),
        .resp_same_cycle(unused_same), .writes_pending(m_writes_pending), .quiesce(quiesce_q), .drained(m_drained),
        .sdram_req_valid(sdram_req_valid), .sdram_req_write(sdram_req_write), .sdram_req_address(sdram_req_address),
        .sdram_req_data(sdram_req_data), .sdram_req_mask(sdram_req_mask), .sdram_req_ready(sdram_req_ready),
        .sdram_resp_valid(sdram_resp_valid), .sdram_resp_data(sdram_resp_data), .sdram_idle(sdram_idle),
        .sdram_initialized(sdram_init), .sdram_refresh_count(sdram_refresh_count));

    // SDRAM controller: x32, 100 MHz profile (tRCD 2, tRP 2, tRC 7), refresh 640/781
    logic [12:0] c_addr; logic [1:0] c_ba, c_dqm_hi; logic c_cas, c_cke, c_cs, c_ras, c_we, c_dqml, c_dqmh;
    logic unused_dram_clk, unused_safe, unused_reinit, unused_ready;
    n2l_sdram_ctrl #(
        .REFRESH_INTERVAL(640), .REFRESH_DEADLINE(781), .DQ_W(32), .TRCD(2), .TRP(2), .TRC(7),
        .POWERUP_CYCLES(20000), .EARLY_MARGIN(128), .READ_EXTRA(1)
    ) u_n2l_sdram_ctrl (
        .clk(clk_mem), .rst(rst), .request_valid(sdram_req_valid), .request_write(sdram_req_write),
        .request_address(sdram_req_address), .request_data(sdram_req_data), .request_mask(sdram_req_mask),
        .request_ready(sdram_req_ready), .response_valid(sdram_resp_valid), .response_data(sdram_resp_data),
        .idle(sdram_idle), .initialized(sdram_init), .refresh_count(sdram_refresh_count),
        .mem_quiesce(1'b0), .commit_pending(1'b0), .reset_commit(1'b0), .memory_safe(unused_safe),
        .reinit_done(unused_reinit), .engine_ready(unused_ready),
        .DRAM_ADDR(c_addr), .DRAM_BA(c_ba), .DRAM_CAS_N(c_cas), .DRAM_CKE(c_cke), .DRAM_CLK(unused_dram_clk),
        .DRAM_CS_N(c_cs), .DRAM_DQ(DRAM_DQ), .DRAM_DQM_HI(c_dqm_hi), .DRAM_DQML(c_dqml), .DRAM_RAS_N(c_ras),
        .DRAM_DQMH(c_dqmh), .DRAM_WE_N(c_we));
    // Command/address output registers (I/O element)
    logic [12:0] o_addr; logic [1:0] o_ba; logic [3:0] o_dqm; logic o_cas, o_cke, o_cs, o_ras, o_we;
    `N2A_DFF(o_addr, c_addr, clk_mem)
    `N2A_DFF(o_ba, c_ba, clk_mem)
    `N2A_DFF(o_dqm, ({c_dqm_hi, c_dqmh, c_dqml}), clk_mem)
    `N2A_DFF(o_cas, c_cas, clk_mem)
    `N2A_DFF(o_cke, c_cke, clk_mem)
    `N2A_DFF(o_cs, c_cs, clk_mem)
    `N2A_DFF(o_ras, c_ras, clk_mem)
    `N2A_DFF(o_we, c_we, clk_mem)
    assign {DRAM_ADDR, DRAM_BA, DRAM_DQM, DRAM_CAS_N, DRAM_CKE, DRAM_CS_N, DRAM_RAS_N, DRAM_WE_N} =
           {o_addr, o_ba, o_dqm, o_cas, o_cke, o_cs, o_ras, o_we};

    // Fast-to-slow: held late responses, then clk_cpu registers (TQ stand-ins)
    logic s_fetch, s_data, s_fill;
    logic [LW+2:0] s_fetch_d; logic [LW-1:0] s_data_d; logic [LW+30:0] s_fill_d;
    n2l_study_xdom_pulse #(.W(LW + 3)) u_hf (.fclk(clk_mem), .rst(rst), .last(last),
        .in_valid(m_fetch_late), .in_data({m_fetch_id, m_fetch_line}), .out_valid(s_fetch), .out_data(s_fetch_d));
    n2l_study_xdom_pulse #(.W(LW)) u_hd (.fclk(clk_mem), .rst(rst), .last(last),
        .in_valid(m_data_late), .in_data(m_data_line), .out_valid(s_data), .out_data(s_data_d));
    n2l_study_xdom_pulse #(.W(LW + 31)) u_hl (.fclk(clk_mem), .rst(rst), .last(last),
        .in_valid(m_fill_late), .in_data({m_fill_id, m_fill_addr, m_fill_line}), .out_valid(s_fill), .out_data(s_fill_d));
    n2l_pkg::t_pmon_events pmon_acc, next_pmon_acc;
    assign next_pmon_acc = last ? '0 : (pmon_acc | m_pmon);
    `N2A_DFF(pmon_acc, next_pmon_acc, clk_mem)

    // Aligned-edge (xdom_hold) registers: loaded in the mem_last cycle, so
    // they are stable for the whole next clk_cpu period (40 ns to clk_cpu)
    typedef struct packed {
        logic fetch_ready, data_ready, fill_ready, wr_ready, writes_pending, drained;
        logic [n2l_sdram_pkg::MC_WB_CNT_W-1:0] wr_free;
        logic fetch_v, data_v, fill_v;
        logic [LW+2:0]  fetch_d;
        logic [LW-1:0]  data_d;
        logic [LW+30:0] fill_d;
        n2l_pkg::t_pmon_events pmon;
    } t_view;
    t_view xdom_hold_view, next_view;
    always_comb begin
        next_view = xdom_hold_view;
        if (last) next_view = '{fetch_ready: m_fetch_ready, data_ready: m_data_ready, fill_ready: m_fill_ready,
            wr_ready: m_wr_ready, writes_pending: m_writes_pending, drained: m_drained, wr_free: m_wr_free,
            fetch_v: s_fetch, data_v: s_data, fill_v: s_fill, fetch_d: s_fetch_d, data_d: s_data_d,
            fill_d: s_fill_d, pmon: (pmon_acc | m_pmon)};
    end
    `N2A_DFF(xdom_hold_view, next_view, clk_mem)

    `N2A_DFF(fetch_ready_o, xdom_hold_view.fetch_ready, clk_cpu)
    `N2A_DFF(data_ready_o, xdom_hold_view.data_ready, clk_cpu)
    `N2A_DFF(fill_ready_o, xdom_hold_view.fill_ready, clk_cpu)
    `N2A_DFF(wr_ready_o, xdom_hold_view.wr_ready, clk_cpu)
    `N2A_DFF(wr_free_o, xdom_hold_view.wr_free, clk_cpu)
    `N2A_DFF(writes_pending_o, xdom_hold_view.writes_pending, clk_cpu)
    `N2A_DFF(drained_o, xdom_hold_view.drained, clk_cpu)
    `N2A_DFF(fetch_late_o, xdom_hold_view.fetch_v, clk_cpu)
    `N2A_DFF(data_late_o, xdom_hold_view.data_v, clk_cpu)
    `N2A_DFF(fill_late_o, xdom_hold_view.fill_v, clk_cpu)
    `N2A_DFF({fetch_late_id_o, fetch_late_line_o}, xdom_hold_view.fetch_d, clk_cpu)
    `N2A_DFF(data_late_line_o, xdom_hold_view.data_d, clk_cpu)
    `N2A_DFF({fill_late_id_o, fill_late_addr_o, fill_late_line_o}, xdom_hold_view.fill_d, clk_cpu)
    `N2A_DFF(pmon_o, xdom_hold_view.pmon, clk_cpu)
endmodule
