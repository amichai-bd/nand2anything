// ASIC top versus board top lockstep equivalence (platform/DV.md "ASIC top
// equivalence").
//----------------------------------------------------------
// Two complete chips side by side, each with its own pin-level SDRAM model:
//   u_ref   the unchanged board top n2l_de2_115 (BOOT_DMA_ENABLE=1), its
//           n2l_de2_115_pll on the n2l_altpll_model stand-in and its Virtual
//           JTAG hub on the n2l_vjtag_model stand-in;
//   u_asic  n2l_asic_top: clk_mem from the board's c1, clk_cpu from its own
//           divider, clk_pix from c3, DRAM_CLK its forwarded ~clk_mem, and
//           the JTAG scan ports from the same deterministic stimulus.
// Both see the same serial input, idle PS/2 and the same reset: the ASIC
// rst_n is the board's PLL-qualified KEY[0], the asynchronous input of the
// board's SoC reset synchronizer. The ASIC clk_mem pad starts at the c1 edge
// that puts the divider's free-running phase on c0 (any phase is legal for
// the chip; a lockstep comparison needs this one).
// At every falling clk_mem edge (mid-cycle; every compared signal changes on
// a rising c1 edge, the device-driven DQ at most 12 ns after its own device
// edge) the fixture compares the pins and the retirement stream and counts
// mismatches by group (mismatch_mask bits):
//   0 UART_TX            1 VGA RGB (and the board's {c, c} replication)
//   2 VGA HS/VS          3 VGA DAC clock
//   4 SDRAM command, address, bank, mask, CKE, CS#
//   5 SDRAM DQ           6 JTAG TDO
//   7 clk_cpu level versus c0
//   8 retire valid/PC    9 DRAM_CLK == ~clk_mem
// The board's own device clock (c2, +7 ns) and the ASIC's (+5 ns) are
// deliberately different and are not compared with each other.
//----------------------------------------------------------
module n2l_asic_top_equiv_fixture (
    input  logic        key0,
    input  logic        serial_rx,
    output logic        clk_cpu,
    output logic        uart_tx,
    output logic        cpu_run,
    output logic        sdram_initialized,
    output logic        retire_valid,
    output logic [31:0] retire_pc,
    output int          compare_count,
    output int          mismatch_count,
    output logic [9:0]  mismatch_mask,
    output longint      first_mismatch_ps,
    output int          lit_pixels,
    output int          tdo_toggles,
    output int          model_reads,
    output int          model_writes
);
    localparam int RETIRE_COMPARE = 1;

    //----------------------------------------------------------
    // Board top
    //----------------------------------------------------------

    logic clock_50;
    initial clock_50 = 1'b0;
    always #10ns clock_50 = !clock_50;

    logic [17:0] ref_ledr;
    logic [8:0]  ref_ledg;
    logic [6:0]  ref_hex [0:7];
    logic        ref_uart_tx;
    logic [7:0]  ref_r, ref_g, ref_b;
    logic        ref_hs, ref_vs, ref_vga_clk, ref_blank_n, ref_sync_n;
    logic [12:0] ref_addr;
    logic [1:0]  ref_ba;
    logic        ref_cas_n, ref_cke, ref_dram_clk, ref_cs_n, ref_ras_n, ref_we_n;
    logic [3:0]  ref_dqm;
    tri   [31:0] ref_dq;

    n2l_de2_115 #(
        .BOOT_ROM_HEX_NAME ("n2l_boot_rom_fixture.hex"),
        .BOOT_DMA_ENABLE   (1'b1)
    ) u_ref (
        .CLOCK_50(clock_50), .KEY({1'b1, key0}),
        .LEDR(ref_ledr), .LEDG(ref_ledg),
        .HEX0(ref_hex[0]), .HEX1(ref_hex[1]), .HEX2(ref_hex[2]), .HEX3(ref_hex[3]),
        .HEX4(ref_hex[4]), .HEX5(ref_hex[5]), .HEX6(ref_hex[6]), .HEX7(ref_hex[7]),
        .UART_RX(serial_rx), .UART_TX(ref_uart_tx),
        .PS2_CLK(1'b1), .PS2_DAT(1'b1),
        .VGA_R(ref_r), .VGA_G(ref_g), .VGA_B(ref_b), .VGA_HS(ref_hs), .VGA_VS(ref_vs),
        .VGA_CLK(ref_vga_clk), .VGA_BLANK_N(ref_blank_n), .VGA_SYNC_N(ref_sync_n),
        .DRAM_ADDR(ref_addr), .DRAM_BA(ref_ba), .DRAM_CAS_N(ref_cas_n),
        .DRAM_CKE(ref_cke), .DRAM_CLK(ref_dram_clk), .DRAM_CS_N(ref_cs_n),
        .DRAM_DQ(ref_dq), .DRAM_DQM(ref_dqm), .DRAM_RAS_N(ref_ras_n), .DRAM_WE_N(ref_we_n)
    );

    int ref_refreshes, ref_reads, ref_writes, ref_unwritten, ref_events, ref_event_offset;
    logic ref_event_write;
    n2l_sdram_model #(.ALLOW_UNWRITTEN(1'b1), .CLOCK_HZ(n2l_sdram_pkg::SDRAM_FAST_CLOCK_HZ),
                      .IO_DELAY_PS(12000)) u_ref_device (
        .rst(!key0), .dram_clk(ref_dram_clk), .addr(ref_addr), .bank(ref_ba),
        .ras_n(ref_ras_n), .cas_n(ref_cas_n), .we_n(ref_we_n), .cke(ref_cke),
        .cs_n(ref_cs_n), .dqm(ref_dqm), .dq(ref_dq),
        .refreshes(ref_refreshes), .reads(ref_reads), .writes(ref_writes),
        .unwritten_reads(ref_unwritten), .event_count(ref_events),
        .event_write(ref_event_write), .event_offset(ref_event_offset)
    );

    //----------------------------------------------------------
    // ASIC top
    //----------------------------------------------------------

    // Read-only taps of the board's clock and reset (the PLL stand-in's
    // outputs and its lock)
    logic c0, c1, c3, ref_locked;
    assign c0 = u_ref.clk;
    assign c1 = u_ref.clk_mem;
    assign c3 = u_ref.clk_vga;
    assign ref_locked = u_ref.pll_locked;

    // The first ASIC clk_mem edge is c1's second (origin + 10 ns), so the
    // divider's fourth edge, its first clk_cpu rise, is c0's second
    logic asic_clock_start;
    initial begin
        asic_clock_start = 1'b0;
        #(1007ns);
        asic_clock_start = 1'b1;
    end
    logic asic_clk_mem;
    assign asic_clk_mem = c1 && asic_clock_start;

    logic jtag_tck, jtag_tdi, jtag_capture, jtag_shift, jtag_update, jtag_update_ir;
    logic [1:0] jtag_ir;
    n2l_jtag_scan_stim u_jtag_stim (
        .tck(jtag_tck), .tdi(jtag_tdi), .ir(jtag_ir), .capture(jtag_capture),
        .shift(jtag_shift), .update(jtag_update), .update_ir(jtag_update_ir));

    logic        asic_uart_tx;
    logic [3:0]  asic_r, asic_g, asic_b;
    logic        asic_hs, asic_vs, asic_vga_clk, asic_jtag_tdo;
    logic [12:0] asic_addr;
    logic [1:0]  asic_ba;
    logic        asic_cas_n, asic_cke, asic_dram_clk, asic_cs_n, asic_ras_n, asic_we_n;
    logic [3:0]  asic_dqm;
    tri   [31:0] asic_dq;

    n2l_asic_top #(.BOOT_ROM_HEX_NAME ("n2l_boot_rom_fixture.hex")) u_asic (
        .clk_mem(asic_clk_mem), .clk_pix(c3), .rst_n(key0 && ref_locked),
        .UART_RX(serial_rx), .UART_TX(asic_uart_tx),
        .PS2_CLK(1'b1), .PS2_DAT(1'b1),
        .VGA_R(asic_r), .VGA_G(asic_g), .VGA_B(asic_b), .VGA_HS(asic_hs), .VGA_VS(asic_vs),
        .VGA_CLK(asic_vga_clk),
        .DRAM_ADDR(asic_addr), .DRAM_BA(asic_ba), .DRAM_CAS_N(asic_cas_n),
        .DRAM_CKE(asic_cke), .DRAM_CLK(asic_dram_clk), .DRAM_CS_N(asic_cs_n),
        .DRAM_DQ(asic_dq), .DRAM_DQM(asic_dqm), .DRAM_RAS_N(asic_ras_n), .DRAM_WE_N(asic_we_n),
        .jtag_tck(jtag_tck), .jtag_tdi(jtag_tdi), .jtag_tdo(asic_jtag_tdo), .jtag_ir(jtag_ir),
        .jtag_capture(jtag_capture), .jtag_shift(jtag_shift), .jtag_update(jtag_update),
        .jtag_update_ir(jtag_update_ir)
    );

    int asic_refreshes, asic_unwritten, asic_events, asic_event_offset;
    logic asic_event_write;
    n2l_sdram_model #(.ALLOW_UNWRITTEN(1'b1), .CLOCK_HZ(n2l_sdram_pkg::SDRAM_FAST_CLOCK_HZ),
                      .IO_DELAY_PS(12000)) u_asic_device (
        .rst(!key0), .dram_clk(asic_dram_clk), .addr(asic_addr), .bank(asic_ba),
        .ras_n(asic_ras_n), .cas_n(asic_cas_n), .we_n(asic_we_n), .cke(asic_cke),
        .cs_n(asic_cs_n), .dqm(asic_dqm), .dq(asic_dq),
        .refreshes(asic_refreshes), .reads(model_reads), .writes(model_writes),
        .unwritten_reads(asic_unwritten), .event_count(asic_events),
        .event_write(asic_event_write), .event_offset(asic_event_offset)
    );

    //----------------------------------------------------------
    // Observation (read-only taps of the ASIC top) and comparison
    //----------------------------------------------------------

    assign clk_cpu = u_asic.clk_cpu;
    assign uart_tx = asic_uart_tx;
    assign cpu_run = u_asic.boot_cpu_run;
    assign sdram_initialized = u_asic.sdram_initialized;
    assign retire_valid = u_asic.retire_valid_unused;
    assign retire_pc = u_asic.retire_unused.pc;

    logic ref_jtag_tdo;
    assign ref_jtag_tdo = u_ref.jtag_tdo;

    logic [9:0] diff;
    always_comb begin
        diff = '0;
        diff[0] = ref_uart_tx != asic_uart_tx;
        diff[1] = {ref_r, ref_g, ref_b} != {asic_r, asic_r, asic_g, asic_g, asic_b, asic_b};
        diff[2] = {ref_hs, ref_vs} != {asic_hs, asic_vs};
        diff[3] = ref_vga_clk != asic_vga_clk;
        diff[4] = {ref_addr, ref_ba, ref_cas_n, ref_ras_n, ref_we_n, ref_dqm, ref_cke, ref_cs_n} !==
                  {asic_addr, asic_ba, asic_cas_n, asic_ras_n, asic_we_n, asic_dqm, asic_cke, asic_cs_n};
        diff[5] = ref_dq !== asic_dq;
        diff[6] = ref_jtag_tdo != asic_jtag_tdo;
        diff[7] = c0 != clk_cpu;
        diff[8] = RETIRE_COMPARE != 0 &&
                  ({u_ref.retire_valid_Q104H, u_ref.retire_Q104H.pc} !=
                   {u_asic.retire_valid_unused, u_asic.retire_unused.pc});
        diff[9] = asic_dram_clk != !asic_clk_mem;
    end

    initial begin
        compare_count = 0;
        mismatch_count = 0;
        mismatch_mask = '0;
        first_mismatch_ps = -1;
        lit_pixels = 0;
        tdo_toggles = 0;
    end
    // Compare from the second c1 period after the ASIC clock starts
    always @(negedge c1) begin
        if ($time > 1100) begin
            compare_count <= compare_count + 1;
            if (diff != '0) begin
                if (mismatch_count == 0) first_mismatch_ps <= longint'($time) * 1000;
                mismatch_count <= mismatch_count + 1;
                mismatch_mask <= mismatch_mask | diff;
            end
        end
    end

    // Display and JTAG activity on the ASIC pins
    always @(posedge c3) if ({asic_r, asic_g, asic_b} != '0) lit_pixels <= lit_pixels + 1;
    logic tdo_last;
    initial tdo_last = 1'b0;
    always @(posedge jtag_tck) begin
        if (asic_jtag_tdo != tdo_last) tdo_toggles <= tdo_toggles + 1;
        tdo_last <= asic_jtag_tdo;
    end

    // Board-only outputs, not part of the ASIC top
    logic unused_board;
    assign unused_board = ^{ref_ledr, ref_ledg, ref_hex[0], ref_hex[1], ref_hex[2], ref_hex[3],
                            ref_hex[4], ref_hex[5], ref_hex[6], ref_hex[7], ref_blank_n, ref_sync_n,
                            ref_refreshes, ref_reads, ref_writes, ref_unwritten, ref_events,
                            ref_event_offset, ref_event_write, asic_refreshes, asic_unwritten,
                            asic_events, asic_event_offset, asic_event_write};
endmodule
