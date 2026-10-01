// Register file (Q102H read, Q105H writeback)
//----------------------------------------------------------
// 1. Store the architectural integer registers.
// 2. Keep x0 hardwired to zero.
// 3. Provide two asynchronous read ports and one writeback port.
// 4. Bypass the in-flight Q105H write into the same-cycle Q102H reads.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_regfile
(
    input  logic                    clk,
    input  logic                    rst,

    input  logic [n2l_pkg::RV_REG_IDX_W-1:0] rs1_addr_Q102H,
    input  logic [n2l_pkg::RV_REG_IDX_W-1:0] rs2_addr_Q102H,

    input  n2l_pkg::t_wb2rf_req              wb2rf_req_Q105H,

    output logic [n2l_pkg::RV_XLEN-1:0]      rs1_data_Q102H,
    output logic [n2l_pkg::RV_XLEN-1:0]      rs2_data_Q102H
);

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    logic [n2l_pkg::RV_XLEN-1:0] rf [0:n2l_pkg::RV_REG_COUNT-1];
    logic [n2l_pkg::RV_XLEN-1:0] next_rf_Q105H [0:n2l_pkg::RV_REG_COUNT-1];
    logic               rf_write_en_Q105H;

    logic [n2l_pkg::RV_XLEN-1:0] rf_rs1_data_Q102H;  // raw storage read, before bypass
    logic [n2l_pkg::RV_XLEN-1:0] rf_rs2_data_Q102H;
    logic               bypass_rs1_Q102H;
    logic               bypass_rs2_Q102H;

    //----------------------------------------------------------
    // Register file write
    //----------------------------------------------------------

    // x0 ignores writes, so only x1-x31 can update from writeback.
    assign rf_write_en_Q105H =
        wb2rf_req_Q105H.reg_write_en_Q105H &&
        (wb2rf_req_Q105H.rd_Q105H != n2l_pkg::RV_REG_ZERO);

    genvar reg_idx;
    generate
        for (reg_idx = 0; reg_idx < n2l_pkg::RV_REG_COUNT; reg_idx++) begin : gen_next_rf
            localparam logic [n2l_pkg::RV_REG_IDX_W-1:0] REG_ADDR = reg_idx;

            if (reg_idx == 0) begin : gen_x0
                assign next_rf_Q105H[reg_idx] = '0;
            end else begin : gen_writable_reg
                // Declared where it is driven and read: x0 has no write enable
                logic rf_entry_write_en_Q105H;
                assign rf_entry_write_en_Q105H =
                    rf_write_en_Q105H && (wb2rf_req_Q105H.rd_Q105H === REG_ADDR);

                assign next_rf_Q105H[reg_idx] =
                    rf_entry_write_en_Q105H ? wb2rf_req_Q105H.wb_data_Q105H : rf[reg_idx];
            end
        end
    endgenerate

    //----------------------------------------------------------
    // Register file read
    //----------------------------------------------------------

    // Reads from x0 are hardwired to zero, independent of stored state.
    assign rf_rs1_data_Q102H = (rs1_addr_Q102H == n2l_pkg::RV_REG_ZERO) ? '0 : rf[rs1_addr_Q102H];
    assign rf_rs2_data_Q102H = (rs2_addr_Q102H == n2l_pkg::RV_REG_ZERO) ? '0 : rf[rs2_addr_Q102H];

    // Write-to-read bypass: the Q105H write only lands at the end of this cycle,
    // so a same-cycle Q102H read would otherwise see the stale value. Execute
    // forwarding also covers this producer; the local bypass keeps the register
    // file interface independently coherent.
    assign bypass_rs1_Q102H = rf_write_en_Q105H && (wb2rf_req_Q105H.rd_Q105H === rs1_addr_Q102H);
    assign bypass_rs2_Q102H = rf_write_en_Q105H && (wb2rf_req_Q105H.rd_Q105H === rs2_addr_Q102H);

    // Mux to choose between the stored value and the in-flight Q105H write
    assign rs1_data_Q102H = bypass_rs1_Q102H ? wb2rf_req_Q105H.wb_data_Q105H : rf_rs1_data_Q102H;
    assign rs2_data_Q102H = bypass_rs2_Q102H ? wb2rf_req_Q105H.wb_data_Q105H : rf_rs2_data_Q102H;

    //----------------------------------------------------------
    // Pipeline registers
    //----------------------------------------------------------

    `N2A_DFF_ARRAY_RST_EN(rf, next_rf_Q105H, clk, 1'b1, rst)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(regfile_rs1_addr_known, clk, rst, rs1_addr_Q102H)
    `N2A_ASSERT_ERROR_KNOWN(regfile_rs2_addr_known, clk, rst, rs2_addr_Q102H)
    `N2A_ASSERT_ERROR(regfile_x0_zero, clk, rst, rf[n2l_pkg::RV_REG_ZERO] == '0)
    `N2A_ASSERT_ERROR_NEVER(regfile_no_x0_bypass, clk, rst,
                       bypass_rs1_Q102H && (rs1_addr_Q102H == n2l_pkg::RV_REG_ZERO))
    `N2A_ASSERT_ERROR_NEVER(regfile_no_x0_bypass_rs2, clk, rst,
                       bypass_rs2_Q102H && (rs2_addr_Q102H == n2l_pkg::RV_REG_ZERO))

endmodule
