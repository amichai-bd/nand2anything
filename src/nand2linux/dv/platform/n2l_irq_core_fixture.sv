// Focused interrupt-acceptance and VIPT fixture for the real core (platform
// DV.md "Interrupt acceptance", "Data-side VIPT and late faults"): n2l_cpu
// over an ideal 64 KiB memory, with the data-cache readiness and the
// interrupt lines driven by the test, two emulated interrupt devices, and
// read-only taps of the control decisions.
//
// Devices (word accesses, applied once on the advancing Q103H edge like the
// SoC's): 0x0200_0000 is a CLINT-style MSIP word whose sw_irq line is
// write-through (it shows a store in the store's own Q103H cycle, as
// n2l_clint does); 0x1000_0000 is a device-style source word whose line is
// registered at the accepting edge (as the 16550's uart_irq reaches the
// PLIC), and a read of it pops it (clears it, like a UART RX read). Every
// other non-RAM data address is an access fault. Counters of accepted data
// accesses let the test prove that nothing is issued twice or by a faulting
// or replayed access. No cache, no SDRAM, no Linux attribution.
module n2l_irq_core_fixture (
    input  logic        clk, rst, load_we,
    input  logic        data_ready,
    input  logic        timer_irq, ext_irq, debug_halt,
    // Same-cycle perturbation knobs of the combinational-cone check: flip
    // bits of the Q105H load word (forwarded into the Q102H address,
    // translation and fault) and force the Q102H access fault
    input  logic [31:0] rdata_flip,
    input  logic        fault_force,
    input  logic [13:0] load_index,
    input  logic [31:0] load_word,
    output n2l_pkg::t_retire retire,
    output logic        retire_valid,
    // Control taps (read-only hierarchy references, sampled by the test)
    output logic        irq_take,
    output logic        debug_halted,
    output logic        muldiv_start, muldiv_busy, muldiv_valid,
    output logic [31:0] muldiv_result,
    output logic        dmem_wait,
    output logic        mmu_wait,
    output logic        mmu_data_walk,
    output logic        settle_ctrl,
    output logic        settle_source,
    output logic        replay,
    output logic        data_lookup,
    output logic        walk_request,
    output logic        valid_Q102H,
    output logic [31:0] pc_Q102H,
    output logic        msip_line,
    output logic        source_line,
    // VIPT taps: the Q102H redirect into the fetch, the Q101H/Q102H stall,
    // the Q103H late verdict (replay) and its kind, the replay kill, the
    // Q102H effective address, and an issued Q103H access
    output logic        redirect,
    output logic        ready_Q101H,
    output logic        q103_replay,
    output logic        q103_replay_miss,
    output logic        replay_kill,
    output logic [31:0] vaddr_Q102H,
    output logic        q103_issue,
    // Accepted data accesses: RAM writes, source-word reads (pops), MSIP
    // writes
    output logic [31:0] ram_writes,
    output logic [31:0] source_reads,
    output logic [31:0] msip_writes
);
    localparam logic [31:0] MSIP_ADDR   = 32'h0200_0000;
    localparam logic [31:0] SOURCE_ADDR = 32'h1000_0000;

    logic [31:0] memory [0:16383];
    logic [31:0] iaddr, rdata, response_Q105H, data_address;
    logic rd, request_valid, ready;
    logic msip_q, source_q;
    logic msip_write, source_write;
    n2l_pkg::t_core2mem_req request;
    logic unused_ilookup, unused_dwrite, unused_dpte;
    logic unused_datomic, unused_word, unused_atomic, unused_fence;
    logic [31:0] unused_wcheck, unused_lookup_addr;
    logic unused_check_write;
    logic data_fault;
    logic [31:0] pte_address;
    logic pte_fault;
    // Lane shaping like n2l_bus: a narrow store lands in its positioned lanes,
    // a narrow load is extracted and extended from its word in Q105H
    n2l_pkg::t_mmio_access access_Q103H, access_Q104H, access_Q105H;
    logic [3:0] byte_en_Q104H, byte_en_Q105H;
    logic signed_Q104H, signed_Q105H;
    logic [31:0] word_Q105H;
    assign access_Q103H = n2l_pkg::mmio_access_from_req(request.address, request.wr_data, request.byte_en, '0);
    assign response_Q105H = n2l_pkg::mmio_read_data_from_word(word_Q105H, access_Q105H, byte_en_Q105H,
                                                             signed_Q105H);

    assign msip_write   = !rst && ready && request_valid && (request.address == MSIP_ADDR) &&
                          (request.cmd == n2l_pkg::MEM_CMD_WRITE);
    assign source_write = !rst && ready && request_valid && (request.address == SOURCE_ADDR) &&
                          (request.cmd == n2l_pkg::MEM_CMD_WRITE);
    logic source_read;
    assign source_read  = !rst && ready && request_valid && (request.address == SOURCE_ADDR) &&
                          (request.cmd == n2l_pkg::MEM_CMD_READ);
    // Write-through like n2l_clint; registered like a device line
    assign msip_line   = msip_write ? request.wr_data[0] : msip_q;
    assign source_line = source_q;
    assign data_fault  = fault_force ||
                         !((data_address < 32'h0001_0000) || (data_address == MSIP_ADDR) ||
                           (data_address == SOURCE_ADDR));
    // The walker's PTE check port: the same windows (the cone knob forces
    // both checks)
    assign pte_fault   = fault_force ||
                         !((pte_address < 32'h0001_0000) || (pte_address == MSIP_ADDR) ||
                           (pte_address == SOURCE_ADDR));

    always @(posedge clk) begin
        if (rst) begin
            word_Q105H <= '0;
            access_Q104H <= '0;
            access_Q105H <= '0;
            byte_en_Q104H <= '0;
            byte_en_Q105H <= '0;
            signed_Q104H <= 1'b0;
            signed_Q105H <= 1'b0;
            msip_q <= 1'b0;
            source_q <= 1'b0;
            ram_writes <= '0;
            source_reads <= '0;
            msip_writes <= '0;
        end else begin
            if (ready) begin
                word_Q105H    <= rdata;
                access_Q105H  <= access_Q104H;
                byte_en_Q105H <= byte_en_Q104H;
                signed_Q105H  <= signed_Q104H;
            end
            if (ready && request_valid) begin
                access_Q104H  <= access_Q103H;
                byte_en_Q104H <= request.byte_en;
                signed_Q104H  <= request.is_signed;
            end
            if (msip_write) msip_q <= request.wr_data[0];
            if (source_write) source_q <= request.wr_data[0];
            else if (source_read) source_q <= 1'b0;
            if (msip_write) msip_writes <= msip_writes + 1;
            if (source_read) source_reads <= source_reads + 1;
            if (ready && request_valid && (request.cmd == n2l_pkg::MEM_CMD_WRITE) &&
                (request.address < 32'h0001_0000))
                ram_writes <= ram_writes + 1;
        end
        if (rst && load_we) memory[load_index] <= load_word;
        if (!rst && rd && iaddr >= 16384) $fatal(1, "irq core: instruction memory bound");
        if (!rst && ready && request_valid) begin
            if (request.address == MSIP_ADDR) rdata <= {31'b0, msip_q};
            else if (request.address == SOURCE_ADDR) rdata <= {31'b0, source_q};
            else begin
                if (request.address >= 32'h0001_0000) $fatal(1, "irq core: data memory bound");
                rdata <= memory[request.address[15:2]];
                if (request.cmd == n2l_pkg::MEM_CMD_WRITE)
                    for (int lane = 0; lane < 4; lane++)
                        if (access_Q103H.byte_en[lane])
                            memory[request.address[15:2]][8*lane +: 8] <= access_Q103H.wr_data[8*lane +: 8];
            end
        end
    end

    n2l_cpu #(.RESET_PC(0)) u_cpu (
        .external_reservation_clear(1'b0),
        .clk(clk), .rst(rst), .platform_pmon_events('0),
        .debug_halt_req(debug_halt), .debug_pc_rst(1'b0), .debug_halt_ack(debug_halted),
        .irq_lines('{timer_irq:timer_irq, sw_irq:msip_line, ext_irq:(ext_irq || source_line),
                     s_ext_irq:1'b0}),
        .mtime(64'b0), .imem_instruction_Q101H(memory[iaddr[13:0]]),
        .imem_access_fault_Q101H(1'b0), .dmem_access_fault_Q102H(data_fault),
        .dmem_pte_access_fault_Q102H(pte_fault), .dmem_pte_check_addr_Q102H(pte_address),
        .dmem_rd_data_Q105H(response_Q105H ^ rdata_flip), .imem_ready_Q101H(1'b1), .dmem_ready_Q102H(data_ready),
        .dmem_busy_Q102H(1'b0), .mem_hold_Q105H(1'b0), .dmem_pte_retry_Q105H(1'b0), .dmem_retry_Q103H(1'b0),
        .imem_word_addr_Q100H(iaddr), .imem_rd_en_Q100H(rd), .imem_lookup_Q100H(unused_ilookup),
        .dmem_lookup_Q102H(data_lookup), .dmem_lookup_write_Q102H(unused_dwrite),
        .dmem_lookup_pte_Q102H(unused_dpte), .dmem_lookup_atomic_Q102H(unused_datomic),
        .dmem_word_Q102H(unused_word), .dmem_wr_data_check_Q102H(unused_wcheck),
        .dmem_atomic_Q102H(unused_atomic), .fence_i_Q102H(unused_fence), .dmem_addr_Q102H(unused_lookup_addr),
        .dmem_check_addr_Q102H(data_address), .dmem_check_write_Q102H(unused_check_write),
        .core2dmem_req_Q103H(request), .core2dmem_req_valid_Q103H(request_valid),
        .core2dmem_ready_Q103H(ready), .retire_Q105H(retire), .retire_valid_Q105H(retire_valid)
    );

    assign muldiv_start = u_cpu.u_rv_exe.u_rv_muldiv.muldiv_start_Q102H;
    assign muldiv_busy = u_cpu.u_rv_exe.u_rv_muldiv.muldiv_busy_Q102H;
    assign muldiv_valid = u_cpu.u_rv_exe.u_rv_muldiv.muldiv_result_valid_Q102H;
    assign muldiv_result = u_cpu.u_rv_exe.u_rv_muldiv.muldiv_result_Q102H;
    assign irq_take      = u_cpu.u_rv_ctrl.irq_take_Q102H;
    assign dmem_wait     = u_cpu.u_rv_ctrl.dmem_wait_Q102H;
    assign mmu_wait      = u_cpu.u_rv_ctrl.mmu_wait_Q102H;
    assign mmu_data_walk = u_cpu.u_rv_ctrl.mmu_data_walk_Q102H;
    assign settle_ctrl   = u_cpu.u_rv_ctrl.guard_hazard_Q102H;
    assign settle_source = u_cpu.u_rv_ctrl.ctrl_valid_Q102H && u_cpu.u_rv_ctrl.irq_source_access_Q104H;
    assign replay        = u_cpu.u_rv_ctrl.replay_stall_Q102H;
    assign walk_request  = u_cpu.mmu_data_req_valid_Q102H;
    assign valid_Q102H   = u_cpu.u_rv_ctrl.ctrl_valid_Q102H;
    assign pc_Q102H      = u_cpu.pc_Q102H;
    assign redirect      = u_cpu.if_ctrl.trap_redirect_Q102H || u_cpu.if_ctrl.sel_next_pc_branch_target_Q102H;
    assign ready_Q101H   = u_cpu.ready_Q101H;
    assign q103_replay   = u_cpu.u_rv_ctrl.ctrl_valid_Q103H && u_cpu.replay_Q103H;
    assign q103_replay_miss = u_cpu.replay_miss_Q103H;
    assign replay_kill   = u_cpu.u_rv_ctrl.replay_Q104H;
    assign vaddr_Q102H   = u_cpu.dmem_vaddr_Q102H;
    assign q103_issue    = request_valid && ready;
endmodule
