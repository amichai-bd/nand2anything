// Simulation-only CPU and independent M-unit observation fixture.
// Combinational instruction RAM; one-cycle data response; no cache/OS/SDRAM.
`timescale 1ns/1ps
module n2l_cpu_perf_fixture(input logic clk, rst,
 input logic force_hold,
 input logic load_we, input logic [14:0] load_index, input logic [31:0] load_word,
 input logic unit_rst, unit_req, unit_ready, unit_kill,
 input n2l_pkg::t_muldiv_op unit_op,
 input logic [31:0] unit_a, unit_b,
 output logic unit_busy, unit_valid, output logic [31:0] unit_result,
 output logic trace_valid, output logic [31:0] trace_pc, trace_instruction,
 output logic trace_write, output logic [4:0] trace_rd, output logic [31:0] trace_data,
 output logic trace_mem_valid, trace_mem_write,
 output logic bus_valid, bus_write,
 output logic [31:0] bus_address, bus_wdata,
 output logic [3:0] bus_mask,
 output logic csr_accept,
 output logic [31:0] csr_pc,
 output logic [11:0] csr_address,
 output logic [31:0] trace_addr, trace_wdata,
 output logic load_hold, redirect, multiply_wait, divide_wait,
 output logic done,
 output logic [31:0] digest, cycles, retired, mul_wait, div_wait,
 output logic [255:0] mcounts, output logic [31:0] last_pc, output logic trap);
 n2l_muldiv u_unit(.clk(clk),.rst(unit_rst),.muldiv_req_valid_Q102H(unit_req),.kill_Q102H(unit_kill),
 .ready_Q102H(unit_ready),.muldiv_op_Q102H(unit_op),.rs1_data_Q102H(unit_a),.rs2_data_Q102H(unit_b),
 .muldiv_busy_Q102H(unit_busy),.muldiv_result_valid_Q102H(unit_valid),.muldiv_result_Q102H(unit_result));
 import n2l_pkg::*;
logic unused_debug_halt_ack;
logic unused_imem_lookup_Q100H;
logic unused_dmem_lookup_Q102H;
logic unused_dmem_lookup_write_Q102H;
logic unused_dmem_lookup_pte_Q102H;
logic unused_dmem_lookup_atomic_Q102H;
logic unused_dmem_word_Q102H;
logic [31:0] unused_dmem_wr_data_check_Q102H;
logic unused_dmem_atomic_Q102H;
logic unused_fence_i_Q102H;
logic [31:0] unused_dmem_addr_Q102H, unused_dmem_check_addr_Q102H, unused_dmem_pte_check_addr_Q102H;
logic unused_dmem_check_write_Q102H;
 logic [31:0] mem[0:32767];
 logic [31:0] iaddr, instruction, rdata, response_Q105H;
 logic ird, req_valid, req_ready, rvalid;
 t_core2mem_req req;
 t_retire retirement;
 t_mmio_access access;
 logic measuring;
 integer index;
 initial begin
   for(index=0;index<32768;index=index+1) mem[index]=0;

 end
 assign trace_valid=rvalid;
 assign trace_pc=retirement.pc;
 assign trace_instruction=retirement.instruction;
 assign trace_write=retirement.rf_write_en;
 assign trace_rd=retirement.rf_rd;
 assign trace_data=retirement.rf_data;
 assign trace_mem_valid=retirement.mem_valid;
 assign trace_mem_write=retirement.mem_write;
 assign trace_addr=retirement.mem_addr;
 assign trace_wdata=retirement.mem_wdata;
 assign bus_valid=req_ready && req_valid;
 assign bus_write=req.cmd==MEM_CMD_WRITE;
 assign bus_address=req.address;
 assign bus_wdata=req.wr_data;
 assign bus_mask=req.byte_en;
 assign csr_accept=u_cpu.u_rv_csr.csr_req_valid_Q102H;
 assign csr_pc=u_cpu.pc_Q102H;
 assign csr_address=u_cpu.csr_req_Q102H.addr;
 assign load_hold=u_cpu.u_rv_ctrl.load_use_hazard_Q102H;
 assign redirect=u_cpu.fetch_redirect_Q100H;
 assign multiply_wait=u_cpu.u_rv_exe.u_rv_muldiv.muldiv_req_valid_Q102H &&
                      !u_cpu.u_rv_exe.u_rv_muldiv.muldiv_result_valid_Q102H && !u_cpu.instruction_Q102H[14];
 assign divide_wait=u_cpu.u_rv_exe.u_rv_muldiv.muldiv_req_valid_Q102H &&
                    !u_cpu.u_rv_exe.u_rv_muldiv.muldiv_result_valid_Q102H && u_cpu.instruction_Q102H[14];
 assign access=mmio_access_from_req(req.address,req.wr_data,req.byte_en,0);
 assign instruction=mem[iaddr[14:0]];
 always @(posedge clk) begin
   // Memory service stays one edge as in the baseline. This extra interface
   // register aligns its already-returned response with canonical WB105.
   if (rst) response_Q105H <= '0;
   else if (req_ready) response_Q105H <= rdata;
   if(load_we && rst) mem[load_index] <= load_word;
   if(!rst && ird && iaddr>=32768) $fatal(1,"instruction address outside memory");
   if(!rst && req_ready && req_valid && req.address>=131072) $fatal(1,"data address outside memory");
   if(req_ready && req_valid) begin
     rdata <= mmio_read_data_from_word(mem[req.address[16:2]],access,req.byte_en,req.is_signed);
     if(req.cmd==MEM_CMD_WRITE) begin
       for(integer lane=0;lane<4;lane=lane+1)
         if(access.byte_en[lane]) mem[req.address[16:2]][lane*8+:8]<=access.wr_data[lane*8+:8];
     end
   end
   if(rst) begin
     done<=0;digest<=0;cycles<=0;retired<=0;mul_wait<=0;div_wait<=0;mcounts<=0;measuring<=0;last_pc<=0;trap<=0;
   end else begin
     if(measuring) begin
       cycles<=cycles+1;
       if(u_cpu.u_rv_exe.u_rv_muldiv.muldiv_req_valid_Q102H && !u_cpu.u_rv_exe.u_rv_muldiv.muldiv_result_valid_Q102H) begin
         if(u_cpu.instruction_Q102H[14]) div_wait<=div_wait+1;
         else mul_wait<=mul_wait+1;
       end
     end
     if(rvalid) begin
       last_pc<=retirement.pc;
       if(retirement.trap) begin trap<=1; $fatal(1,"Unexpected trap PC=%h cause=%h",retirement.pc,retirement.trap_cause); end
       if(measuring) begin
         retired<=retired+1;
         if(retirement.instruction[6:0]==7'h33 && retirement.instruction[31:25]==7'h01)
           mcounts[32*retirement.instruction[14:12]+:32]<=mcounts[32*retirement.instruction[14:12]+:32]+1;
       end
       if(retirement.mem_valid && retirement.mem_write && retirement.mem_addr==32'h1fff0) begin
         if(retirement.mem_wdata==1) measuring<=1;
         if(retirement.mem_wdata==2) measuring<=0;
         if(retirement.mem_wdata==3) done<=1;
       end
       if(retirement.mem_valid && retirement.mem_write && retirement.mem_addr==32'h1fff4) digest<=retirement.mem_wdata;
     end
   end
 end
 n2l_cpu #(.RESET_PC(0)) u_cpu(
  .external_reservation_clear(1'b0),
 .platform_pmon_events('0),
 .clk(clk),.rst(rst),.debug_halt_req(1'b0),.debug_pc_rst(1'b0),.debug_halt_ack(unused_debug_halt_ack),
 .irq_lines('0),.mtime(64'b0),.imem_instruction_Q101H(instruction),
 .imem_access_fault_Q101H(1'b0),.dmem_access_fault_Q102H(1'b0),.dmem_pte_access_fault_Q102H(1'b0),.dmem_pte_check_addr_Q102H(unused_dmem_pte_check_addr_Q102H),.dmem_rd_data_Q105H(response_Q105H),
 .imem_ready_Q101H(1'b1),.dmem_ready_Q102H(1'b1),.dmem_busy_Q102H(1'b0),
 .mem_hold_Q105H(force_hold),.dmem_pte_retry_Q105H(1'b0), .dmem_retry_Q103H(1'b0),
 .imem_word_addr_Q100H(iaddr),.imem_rd_en_Q100H(ird),.imem_lookup_Q100H(unused_imem_lookup_Q100H),
 .dmem_lookup_Q102H(unused_dmem_lookup_Q102H),.dmem_lookup_write_Q102H(unused_dmem_lookup_write_Q102H),.dmem_lookup_pte_Q102H(unused_dmem_lookup_pte_Q102H),.dmem_lookup_atomic_Q102H(unused_dmem_lookup_atomic_Q102H),
 .dmem_word_Q102H(unused_dmem_word_Q102H),.dmem_wr_data_check_Q102H(unused_dmem_wr_data_check_Q102H),.dmem_atomic_Q102H(unused_dmem_atomic_Q102H),.fence_i_Q102H(unused_fence_i_Q102H),.dmem_addr_Q102H(unused_dmem_addr_Q102H),.dmem_check_addr_Q102H(unused_dmem_check_addr_Q102H),.dmem_check_write_Q102H(unused_dmem_check_write_Q102H),
 .core2dmem_req_Q103H(req),.core2dmem_req_valid_Q103H(req_valid),.core2dmem_ready_Q103H(req_ready),
 .retire_Q105H(retirement),.retire_valid_Q105H(rvalid));
endmodule
