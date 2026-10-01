// Writeback stage (Q105H)
//----------------------------------------------------------
// 1. Select the final writeback value for the destination register.
// 2. Suppress writes to x0 and writes from non-committed payloads.
// 3. Build the committed retire record for DV observation; an lr/sc/amo
//    publishes its recorded memory effect and the value it returned to rd.
//----------------------------------------------------------
// Control qualifies commit through `t_wb_ctrl`; this module only shapes the
// values that a qualified commit publishes.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_wb
(
    input  logic                 clk,
    input  logic                 rst,
    input  n2l_pkg::t_wb_ctrl             ctrl,
    input  logic [n2l_pkg::RV_ADDR_W-1:0] pc_Q105H,
    input  logic [n2l_pkg::RV_INSN_W-1:0] instruction_Q105H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   pre_wb_data_Q105H,
    input  logic [n2l_pkg::RV_XLEN-1:0]   dmem_rd_data_Q105H,
    input  n2l_pkg::t_csr_trace          csr_trace_Q105H,
    input  n2l_pkg::t_core2mem_req        core2dmem_req_Q105H,
    input  logic                 core2dmem_req_valid_Q105H,

    output n2l_pkg::t_wb2rf_req           wb2rf_req_Q105H,
    output n2l_pkg::t_retire              retire_Q105H,
    output logic                 retire_valid_Q105H
);

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    logic [n2l_pkg::RV_XLEN-1:0] wb_data_Q105H;
    logic               rd_is_x0_Q105H;
    logic               reg_write_en_Q105H;
    logic               mem_read_Q105H;
    logic               mem_write_Q105H;
    logic               atomic_Q105H;

    //----------------------------------------------------------
    // Writeback data selection
    //----------------------------------------------------------

    // Mux for the writeback data: a load takes the memory response, every other
    // source was already selected into `pre_wb_data_Q105H` by rv_ma
    assign wb_data_Q105H = (ctrl.sel_wb_Q105H == n2l_pkg::WB_SEL_MEM) ? dmem_rd_data_Q105H :
                                                               pre_wb_data_Q105H;

    //----------------------------------------------------------
    // Register writeback request
    //----------------------------------------------------------

    // x0 is hardwired to zero, so it never accepts a write
    assign rd_is_x0_Q105H     = ctrl.rd_Q105H == n2l_pkg::RV_REG_ZERO;
    assign reg_write_en_Q105H = ctrl.reg_write_en_Q105H && !rd_is_x0_Q105H;

    assign wb2rf_req_Q105H.reg_write_en_Q105H = reg_write_en_Q105H;
    assign wb2rf_req_Q105H.rd_Q105H           = ctrl.rd_Q105H;
    assign wb2rf_req_Q105H.wb_data_Q105H      = wb_data_Q105H;

    //----------------------------------------------------------
    // Retire record
    //----------------------------------------------------------

    // Control already qualified commit, this module just publishes the record
    assign retire_valid_Q105H = ctrl.retire_valid_Q105H;

    assign mem_read_Q105H  = core2dmem_req_valid_Q105H &&
                             (core2dmem_req_Q105H.cmd == n2l_pkg::MEM_CMD_READ);
    assign mem_write_Q105H = core2dmem_req_valid_Q105H &&
                             (core2dmem_req_Q105H.cmd == n2l_pkg::MEM_CMD_WRITE);
    // An lr/sc/amo finished its accesses while held in Q102H: the staged
    // record is its effect and pre_wb_data_Q105H is what it returned to rd
    assign atomic_Q105H    = ctrl.sel_wb_Q105H == n2l_pkg::WB_SEL_ATOMIC;

    assign retire_Q105H.pc          = pc_Q105H;
    assign retire_Q105H.instruction = instruction_Q105H;

    // A store still carries an rd field, so the register fields are zeroed unless
    // the instruction really writes, keeping the record deterministic to compare
    assign retire_Q105H.rf_write_en = reg_write_en_Q105H;
    assign retire_Q105H.rf_rd       = reg_write_en_Q105H ? ctrl.rd_Q105H : '0;
    assign retire_Q105H.rf_data     = reg_write_en_Q105H ? wb_data_Q105H : '0;

    // Memory effect fields describe the access, so an instruction that made no
    // access publishes zeros instead of the stale staged request
    assign retire_Q105H.mem_valid   = core2dmem_req_valid_Q105H;
    assign retire_Q105H.mem_write   = mem_write_Q105H;
    assign retire_Q105H.mem_addr    = core2dmem_req_valid_Q105H ? core2dmem_req_Q105H.address : '0;
    assign retire_Q105H.mem_byte_en = core2dmem_req_valid_Q105H ? core2dmem_req_Q105H.byte_en : '0;
    assign retire_Q105H.mem_wdata   = mem_write_Q105H ? core2dmem_req_Q105H.wr_data : '0;
    // Mux for the published read data: an lr.w or amo returns the loaded word
    // (a successful sc.w returns 0) through rd, a plain load through the bus
    assign retire_Q105H.mem_rdata   = atomic_Q105H   ? (core2dmem_req_valid_Q105H ? pre_wb_data_Q105H : '0) :
                                      mem_read_Q105H ? dmem_rd_data_Q105H :
                                                       '0;

    assign retire_Q105H.csr_valid = csr_trace_Q105H.valid;
    assign retire_Q105H.csr_write = csr_trace_Q105H.write;
    assign retire_Q105H.csr_addr  = csr_trace_Q105H.valid ? csr_trace_Q105H.addr : '0;
    assign retire_Q105H.csr_rdata = csr_trace_Q105H.valid ? csr_trace_Q105H.rd_data : '0;
    assign retire_Q105H.csr_wdata = csr_trace_Q105H.write ? csr_trace_Q105H.wr_data : '0;

    assign retire_Q105H.trap       = ctrl.trap_Q105H;
    assign retire_Q105H.trap_cause = ctrl.trap_cause_Q105H;
    // The privilege level the instruction executed in (staged with the trace)
    assign retire_Q105H.priv       = csr_trace_Q105H.priv;

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(wb_sel_known, clk, rst, ctrl.sel_wb_Q105H)
    `N2A_ASSERT_ERROR_KNOWN(wb_retire_valid_known, clk, rst, retire_valid_Q105H)
    `N2A_ASSERT_ERROR_NEVER(wb_no_x0_write, clk, rst,
                       wb2rf_req_Q105H.reg_write_en_Q105H && rd_is_x0_Q105H)
    `N2A_ASSERT_ERROR_NEVER(wb_no_write_without_retire, clk, rst,
                       wb2rf_req_Q105H.reg_write_en_Q105H && !retire_valid_Q105H)
    `N2A_ASSERT_ERROR(wb_retire_fields_known, clk, rst,
                 retire_valid_Q105H |-> !$isunknown({retire_Q105H.pc,
                                                     retire_Q105H.instruction,
                                                     retire_Q105H.rf_write_en,
                                                     retire_Q105H.rf_rd,
                                                     retire_Q105H.rf_data,
                                                     retire_Q105H.priv}))
    // A committed instruction ran in a supported privilege level
    `N2A_ASSERT_ERROR(wb_retire_priv_supported, clk, rst,
                 retire_valid_Q105H |-> (retire_Q105H.priv != n2l_pkg::PRIV_RESERVED))

    // A published memory effect must carry byte lanes and one direction.
    `N2A_ASSERT_ERROR(wb_retire_mem_effect_legal, clk, rst,
                 retire_Q105H.mem_valid |->
                     ((retire_Q105H.mem_byte_en != n2l_pkg::MEM_BYTE_EN_NONE) &&
                      (mem_read_Q105H != mem_write_Q105H)))

endmodule
