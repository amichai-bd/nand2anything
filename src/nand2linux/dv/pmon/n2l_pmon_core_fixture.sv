// Ideal memory real-core PMON test; no cache, Linux or SDRAM attribution.
module n2l_pmon_core_fixture (
    input logic clk, rst, load_we,
    input logic data_ready, timer_irq,
    output logic data_lookup,
    output logic csr_accept,
    output logic [31:0] csr_pc,
    output logic [11:0] csr_address,
    output logic [31:0] data_address,
    input logic [9:0] load_index,
    input logic [31:0] load_word,
    output n2l_pkg::t_retire retire,
    output logic retire_valid,
    output n2l_pkg::t_pmon_events events
);
    logic [31:0] memory [0:1023];
    logic [31:0] iaddr, rdata, response_Q105H;
    logic rd, request_valid, ready;
    n2l_pkg::t_core2mem_req request;
    logic unused_halt, unused_ilookup, unused_dwrite, unused_dpte;
    logic unused_datomic, unused_word, unused_atomic, unused_fence;
    logic [31:0] unused_wcheck, unused_check_addr, unused_pte_check_addr;
    logic unused_check_write;
    always @(posedge clk) begin
        if (rst) response_Q105H <= '0;
        else if (ready) response_Q105H <= rdata;
        if (rst && load_we) memory[load_index] <= load_word;
        if (!rst && rd && iaddr >= 1024) $fatal(1,"PMON instruction memory bound");
        if (!rst && ready && request_valid) begin
            if (request.address >= 4096) $fatal(1,"PMON data memory bound");
            rdata <= memory[request.address[11:2]];
            if (request.cmd == n2l_pkg::MEM_CMD_WRITE)
                memory[request.address[11:2]] <= request.wr_data;
        end
    end
    n2l_cpu #(.RESET_PC(0)) u_cpu (
        .external_reservation_clear(1'b0),
        .clk(clk), .rst(rst), .platform_pmon_events('0),
        .debug_halt_req(1'b0), .debug_pc_rst(1'b0), .debug_halt_ack(unused_halt),
        .irq_lines('{timer_irq:timer_irq, default:'0}), .mtime(64'b0), .imem_instruction_Q101H(memory[iaddr[9:0]]),
        .imem_access_fault_Q101H(1'b0), .dmem_access_fault_Q102H(1'b0),
        .dmem_pte_access_fault_Q102H(1'b0), .dmem_pte_check_addr_Q102H(unused_pte_check_addr),
        .dmem_rd_data_Q105H(response_Q105H), .imem_ready_Q101H(1'b1), .dmem_ready_Q102H(data_ready),
        .dmem_busy_Q102H(1'b0), .mem_hold_Q105H(1'b0), .dmem_pte_retry_Q105H(1'b0), .dmem_retry_Q103H(1'b0),
        .imem_word_addr_Q100H(iaddr), .imem_rd_en_Q100H(rd), .imem_lookup_Q100H(unused_ilookup),
        .dmem_lookup_Q102H(data_lookup), .dmem_lookup_write_Q102H(unused_dwrite),
        .dmem_lookup_pte_Q102H(unused_dpte), .dmem_lookup_atomic_Q102H(unused_datomic),
        .dmem_word_Q102H(unused_word), .dmem_wr_data_check_Q102H(unused_wcheck),
        .dmem_atomic_Q102H(unused_atomic), .fence_i_Q102H(unused_fence), .dmem_addr_Q102H(data_address),
        .dmem_check_addr_Q102H(unused_check_addr), .dmem_check_write_Q102H(unused_check_write),
        .core2dmem_req_Q103H(request), .core2dmem_req_valid_Q103H(request_valid),
        .core2dmem_ready_Q103H(ready), .retire_Q105H(retire), .retire_valid_Q105H(retire_valid)
    );
    // Observe the CSR's public event input, not a generated Verilator internal.
    assign events = u_cpu.u_rv_csr.pmon_events;
    assign csr_accept = u_cpu.u_rv_csr.csr_req_valid_Q102H;
    assign csr_pc = u_cpu.pc_Q102H;
    assign csr_address = u_cpu.csr_req_Q102H.addr;
endmodule
