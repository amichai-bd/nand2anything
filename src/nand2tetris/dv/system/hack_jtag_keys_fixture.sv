// Simulation-only composition of the board's keyboard input path without the
// vendor Virtual JTAG primitive: the common endpoint offers host scan codes to
// the product decoder beside the physical PS/2 receiver, exactly as wired in
// hack_de2_115 (the endpoint output is the computer's scan_inject port).
module hack_jtag_keys_fixture (
    input  logic       clk_i,
    input  logic       reset_i,
    input  logic       ps2_clk_i,
    input  logic       ps2_data_i,
    input  logic       tck_i,
    input  logic [1:0] ir_i,
    input  logic       capture_i,
    input  logic       shift_i,
    input  logic       update_i,
    input  logic       update_ir_i,
    input  logic       tdi_i,
    output logic       tdo_o,
    output logic       inject_valid_o,
    output logic [7:0] inject_byte_o,
    output logic       inject_ready_o,
    output logic [7:0] key_code_o
);
    n2a_jtag_keyboard u_jtag_keyboard (
        .clk_i         (clk_i),
        .reset_i       (reset_i),
        .tck_i         (tck_i),
        .ir_i          (ir_i),
        .capture_i     (capture_i),
        .shift_i       (shift_i),
        .update_i      (update_i),
        .update_ir_i   (update_ir_i),
        .tdi_i         (tdi_i),
        .tdo_o         (tdo_o),
        .inject_valid_o(inject_valid_o),
        .inject_byte_o (inject_byte_o),
        .inject_ready_i(inject_ready_o)
    );

    hack_ps2_keys u_keys (
        .clk_i         (clk_i),
        .rst_i         (reset_i),
        .ps2_clk_i     (ps2_clk_i),
        .ps2_data_i    (ps2_data_i),
        .inject_valid_i(inject_valid_o),
        .inject_byte_i (inject_byte_o),
        .inject_ready_o(inject_ready_o),
        .key_code_o    (key_code_o)
    );
endmodule
