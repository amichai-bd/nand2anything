// Core-local interruptor (CLINT): msip, mtimecmp, mtime
//----------------------------------------------------------
// 1. Count mtime once every MTIME_DIVIDE SoC clocks (the timebase
//    N2L_CLINT_TIMEBASE_HZ: 1 on the 12.5 MHz DE10-Lite, 2 on the 25 MHz
//    DE2-115, so the device tree's timebase-frequency is board-neutral), or,
//    in golden-model compare runs (MTIME_SOURCE = CLINT_MTIME_SOURCE_RETIRE),
//    by Spike's constants: +50 every 5000 retired steps.
// 2. Hold the hart-0 msip and the 64-bit mtimecmp/mtime registers behind
//    the n2l_bus device window at N2L_CLINT_BASE_ADDR.
// 3. Serve the core (Q103H word request, Q104H word) and the host port.
// 4. Drive the level-sensitive machine timer and software interrupt lines.
//----------------------------------------------------------
// SiFive-compatible layout: msip at +0x0000 (bit 0 only), mtimecmp lo/hi at
// +0x4000/+0x4004, mtime lo/hi at +0xBFF8/+0xBFFC; every other word of the
// 64 KiB window reads zero and ignores writes. The interrupt lines reflect
// a write landing in the current cycle, so the instruction after a CLINT
// store already observes the new msip/mtimecmp (wiki/src/dv/golden-model.md
// "Interrupt Synchronization"). Simulation-only: a real SoC reclocks these
// lines (roadmap M8).
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_clint #(
    // Simulation-only mtime source selector (rv_pkg::CLINT_MTIME_SOURCE_*):
    // the clock-driven counter is the platform default; the retire-indexed
    // counter reproduces Spike's mtime for the trace compare
    parameter int MTIME_SOURCE = n2l_pkg::CLINT_MTIME_SOURCE_CLOCK,
    // SoC clocks per clock-driven mtime tick: the SoC clock over the timebase
    parameter int MTIME_DIVIDE = 1
)
(
    input  logic                         clk,
    input  logic                         rst,
    input  logic                         ready_Q103H,  // data response advance enable
    // Committed retire strobe from rv_cpu: the retire-indexed mtime steps on it
    input  logic                         retire_valid_Q104H,

    // Core word access (region-local word index from n2l_bus)
    input  n2l_pkg::t_mem_word_req        req_Q103H,
    // Host/image-load word access, served every cycle
    input  n2l_pkg::t_mem_word_req        host_req,

    output logic [n2l_pkg::RV_XLEN-1:0]   rd_word_Q104H,
    output logic [n2l_pkg::RV_XLEN-1:0]   host_rd_word,

    // mip.MTIP and mip.MSIP sources for rv_cpu.irq_lines
    output logic                         timer_irq,
    output logic                         sw_irq,
    // The mtime register, the value the core's time/timeh CSRs read
    output logic [63:0]                  mtime_value
);

    //----------------------------------------------------------
    // Register word indexes inside the window
    //----------------------------------------------------------

    localparam logic [n2l_pkg::RV_ADDR_W-1:0] MSIP_WORD        = n2l_pkg::CLINT_MSIP_OFFSET >> 2;
    localparam logic [n2l_pkg::RV_ADDR_W-1:0] MTIMECMP_LO_WORD = n2l_pkg::CLINT_MTIMECMP_LO_OFFSET >> 2;
    localparam logic [n2l_pkg::RV_ADDR_W-1:0] MTIMECMP_HI_WORD = n2l_pkg::CLINT_MTIMECMP_HI_OFFSET >> 2;
    localparam logic [n2l_pkg::RV_ADDR_W-1:0] MTIME_LO_WORD    = n2l_pkg::CLINT_MTIME_LO_OFFSET >> 2;
    localparam logic [n2l_pkg::RV_ADDR_W-1:0] MTIME_HI_WORD    = n2l_pkg::CLINT_MTIME_HI_OFFSET >> 2;

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    logic [n2l_pkg::RV_XLEN-1:0] msip;
    logic [n2l_pkg::RV_XLEN-1:0] next_msip;
    logic [63:0]                mtimecmp;
    logic [63:0]                next_mtimecmp;
    logic [63:0]                mtime;
    logic [63:0]                next_mtime;
    logic                       mtime_write;
    // Retire-indexed source: retires since the last +50 tick (mod 5000)
    logic [12:0]                retire_step;
    logic [12:0]                next_retire_step;
    logic                       retire_tick;
    logic [63:0]                mtime_free_run;
    // Clock-driven tick: SoC clocks since the last mtime increment
    logic [7:0]                 mtime_prescale;
    logic [7:0]                 next_mtime_prescale;
    logic                       mtime_tick;

    // Core write first, host write second: a same-cycle collision lands in the
    // documented order (host after core), as in n2l_ram
    n2l_pkg::t_mem_word_req      write_reqs [0:1];

    assign write_reqs[0] = req_Q103H;
    assign write_reqs[1] = host_req;

    //----------------------------------------------------------
    // Next-state: free-running mtime, lane-merged register writes
    //----------------------------------------------------------

    // Spike (riscv-isa-sim v1.1.0) advances mtime by INTERLEAVE /
    // INSNS_PER_RTC_TICK = 50 once every INTERLEAVE = 5000 steps, where a step
    // is one retired instruction or one taken trap: exactly one t_retire each.
    // Its count includes the boot-ROM steps that precede the program, so the
    // counter is seeded with them (rv_pkg::CLINT_SPIKE_BOOT_ROM_STEPS)
    localparam logic [12:0] RETIRE_STEP_RESET =
        (MTIME_SOURCE == n2l_pkg::CLINT_MTIME_SOURCE_RETIRE) ?
        13'(n2l_pkg::CLINT_SPIKE_BOOT_ROM_STEPS) : 13'd0;

    assign retire_tick      = retire_valid_Q104H &&
                              (retire_step == 13'(n2l_pkg::CLINT_RETIRE_TICK_STEPS - 1));
    assign next_retire_step = !retire_valid_Q104H ? retire_step :
                              retire_tick         ? '0 : retire_step + 13'd1;

    // One clock-driven tick every MTIME_DIVIDE clocks (every clock for 1)
    assign mtime_tick          = mtime_prescale == 8'(MTIME_DIVIDE - 1);
    assign next_mtime_prescale = mtime_tick ? 8'd0 : mtime_prescale + 8'd1;

    // Free-running value before this cycle's software write
    assign mtime_free_run = (MTIME_SOURCE == n2l_pkg::CLINT_MTIME_SOURCE_RETIRE) ?
                            (retire_tick ? mtime + n2l_pkg::CLINT_RETIRE_TICK_INCREMENT : mtime) :
                            mtime + 64'(mtime_tick);

    always_comb begin
        next_msip      = msip;
        next_mtimecmp  = mtimecmp;
        next_mtime     = mtime_free_run;
        mtime_write    = 1'b0;
        for (int i = 0; i < 2; i++) begin
            if (write_reqs[i].wr_en) begin
                case (write_reqs[i].word_idx)
                    // msip: only bit 0 is implemented, the rest read zero
                    MSIP_WORD: begin
                        next_msip = n2l_pkg::mmio_merge_word(next_msip, write_reqs[i].wr_word,
                                                            write_reqs[i].lane_wr_en) &
                                    n2l_pkg::CLINT_MSIP_WR_MASK;
                    end
                    MTIMECMP_LO_WORD: begin
                        next_mtimecmp[31:0] = n2l_pkg::mmio_merge_word(next_mtimecmp[31:0],
                                                                      write_reqs[i].wr_word,
                                                                      write_reqs[i].lane_wr_en);
                    end
                    MTIMECMP_HI_WORD: begin
                        next_mtimecmp[63:32] = n2l_pkg::mmio_merge_word(next_mtimecmp[63:32],
                                                                       write_reqs[i].wr_word,
                                                                       write_reqs[i].lane_wr_en);
                    end
                    // A software write to mtime replaces this cycle's increment
                    MTIME_LO_WORD: begin
                        next_mtime[31:0] = n2l_pkg::mmio_merge_word(mtime[31:0],
                                                                   write_reqs[i].wr_word,
                                                                   write_reqs[i].lane_wr_en);
                        if (!mtime_write) next_mtime[63:32] = mtime[63:32];
                        mtime_write = 1'b1;
                    end
                    MTIME_HI_WORD: begin
                        next_mtime[63:32] = n2l_pkg::mmio_merge_word(mtime[63:32],
                                                                    write_reqs[i].wr_word,
                                                                    write_reqs[i].lane_wr_en);
                        if (!mtime_write) next_mtime[31:0] = mtime[31:0];
                        mtime_write = 1'b1;
                    end
                    default: begin end
                endcase
            end
        end
    end

    //----------------------------------------------------------
    // Interrupt lines: write-through so the successor of a CLINT store sees it
    //----------------------------------------------------------

    assign sw_irq    = next_msip[0];
    assign timer_irq = mtime >= next_mtimecmp;
    // The registered counter: a time CSR read and an mtime load issued in the
    // same cycle return the same value
    assign mtime_value = mtime;

    //----------------------------------------------------------
    // Registers
    //----------------------------------------------------------

    `N2A_DFF_RST_VAL(msip, next_msip, clk, rst, '0)
    `N2A_DFF_RST_VAL(mtimecmp, next_mtimecmp, clk, rst, n2l_pkg::CLINT_MTIMECMP_RESET)
    `N2A_DFF_RST_VAL(mtime, next_mtime, clk, rst, n2l_pkg::CLINT_MTIME_RESET)
    `N2A_DFF_RST_VAL(retire_step, next_retire_step, clk, rst, RETIRE_STEP_RESET)
    `N2A_DFF_RST_VAL(mtime_prescale, next_mtime_prescale, clk, rst, '0)

    // Q103H -> Q104H: the word answers next cycle, like the flat RAM
    logic [n2l_pkg::RV_XLEN-1:0] rd_word_Q104H_next;
    assign rd_word_Q104H_next = n2l_pkg::clint_read_word(req_Q103H.word_idx, msip, mtimecmp, mtime);
    `N2A_DFF_RST_EN(rd_word_Q104H, rd_word_Q104H_next, clk, ready_Q103H, rst, '0)
    logic [n2l_pkg::RV_XLEN-1:0] host_rd_word_next;
    assign host_rd_word_next = n2l_pkg::clint_read_word(host_req.word_idx, msip, mtimecmp, mtime);
    logic host_rd_word_update_enable;
    assign host_rd_word_update_enable = host_req.rd_en;
    `N2A_DFF_RST_EN(host_rd_word, host_rd_word_next, clk, host_rd_word_update_enable, rst, '0)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(clint_req_known, clk, rst, req_Q103H)
    `N2A_ASSERT_ERROR_KNOWN(clint_irq_lines_known, clk, rst, {timer_irq, sw_irq})

    `N2A_ASSERT_ERROR_NEVER(clint_write_without_lanes, clk, rst,
                       req_Q103H.wr_en && (req_Q103H.lane_wr_en == n2l_pkg::MEM_BYTE_EN_NONE))
    `N2A_ASSERT_ERROR_NEVER(clint_host_write_without_lanes, clk, rst,
                       host_req.wr_en && (host_req.lane_wr_en == n2l_pkg::MEM_BYTE_EN_NONE))

    // Reserved msip bits never become state
    `N2A_ASSERT_ERROR(clint_msip_reserved_zero, clk, rst,
                 (msip & ~n2l_pkg::CLINT_MSIP_WR_MASK) == '0)

    // The write-through lines publish exactly the state that lands in the
    // registers at the next edge: last cycle's sw_irq is this cycle's msip[0],
    // and last cycle's timer_irq is last cycle's mtime compared with the
    // mtimecmp that has now landed
    `N2A_ASSERT_ERROR(clint_sw_irq_lands_in_msip, clk, rst,
                 $past(!rst) |-> (msip[0] == $past(sw_irq)))
    `N2A_ASSERT_ERROR(clint_timer_irq_lands_in_compare, clk, rst,
                 $past(!rst) |-> ($past(timer_irq) == ($past(mtime) >= mtimecmp)))

    // The retire-indexed step counter stays below one Spike interleave, and a
    // clock-driven mtime that software did not write advances by exactly one
    // on each tick (every MTIME_DIVIDE clocks) and holds otherwise
    `N2A_ASSERT_PARAM(g_clint_mtime_divide, (MTIME_DIVIDE >= 1) && (MTIME_DIVIDE <= 256),
                      "n2l_clint: MTIME_DIVIDE must be 1..256")
    `N2A_ASSERT_ERROR(clint_retire_step_in_range, clk, rst,
                 retire_step < 13'(n2l_pkg::CLINT_RETIRE_TICK_STEPS))
    `N2A_ASSERT_ERROR(clint_mtime_prescale_in_range, clk, rst,
                 mtime_prescale < 8'(MTIME_DIVIDE))
    `N2A_ASSERT_ERROR(clint_clock_mtime_counts_by_one, clk, rst,
                 ((MTIME_SOURCE == n2l_pkg::CLINT_MTIME_SOURCE_CLOCK) && $past(!rst && !mtime_write)) |->
                     (mtime == $past(mtime) + 64'($past(mtime_tick))))

endmodule
