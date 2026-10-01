// Opaque boundary stub for the Intel/Altera `altsyncram` megafunction.
//
// This file exists only so the RTL diagram generator can elaborate synthesis
// profiles whose Quartus source lists select the Intel memory backends
// (`n2a_sync_ram_intel.sv`, `n2a_sdp_ram_intel.sv`, `n2a_sdp_ram_dc_intel.sv`
// `n2a_tdp_ram_intel.sv` and `n2a_rom_intel.sv`, which also binds
// `init_file_layout`). It declares
// the parameter and port names those backends bind and nothing else: no
// storage, no read/write behavior, no initialization, no timing; a source
// test pins that every parameter and port a backend binds is declared here. The diagram marks every instance of this
// module as an opaque vendor boundary whose internals were not elaborated.
// It is distinct from the DV contract stub in src/common/dv/memory/, which
// models read-first semantics for tests; this file is never a simulation
// model and never a build or Quartus input.
/* verilator lint_off DECLFILENAME */
/* verilator lint_off UNUSEDPARAM */
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNDRIVEN */
module altsyncram #(
    parameter string operation_mode                     = "BIDIR_DUAL_PORT",
    parameter string intended_device_family             = "MAX 10",
    parameter string ram_block_type                     = "AUTO",
    parameter string lpm_type                           = "altsyncram",
    parameter int    width_a                            = 1,
    parameter int    widthad_a                          = 1,
    parameter int    numwords_a                         = 0,
    parameter int    width_byteena_a                    = 1,
    parameter string outdata_reg_a                      = "UNREGISTERED",
    parameter string read_during_write_mode_port_a      = "NEW_DATA_NO_NBE_READ",
    parameter int    width_b                            = 1,
    parameter int    widthad_b                          = 1,
    parameter int    numwords_b                         = 0,
    parameter int    width_byteena_b                    = 1,
    parameter string address_reg_b                      = "CLOCK1",
    parameter string indata_reg_b                       = "CLOCK1",
    parameter string wrcontrol_wraddress_reg_b          = "CLOCK1",
    parameter string byteena_reg_b                      = "CLOCK1",
    parameter string read_during_write_mode_port_b      = "NEW_DATA_NO_NBE_READ",
    parameter string rdcontrol_reg_b                    = "CLOCK1",
    parameter string outdata_reg_b                      = "UNREGISTERED",
    parameter string read_during_write_mode_mixed_ports = "DONT_CARE",
    parameter string clock_enable_input_a               = "NORMAL",
    parameter string clock_enable_output_a              = "NORMAL",
    parameter string clock_enable_input_b               = "NORMAL",
    parameter string clock_enable_output_b              = "NORMAL",
    parameter string init_file                          = "UNUSED",
    parameter string init_file_layout                   = "PORT_A",
    parameter string power_up_uninitialized             = "FALSE",
    parameter int    width_eccstatus                    = 3
) (
    input  logic                       wren_a,
    input  logic                       wren_b,
    input  logic                       rden_a,
    input  logic                       rden_b,
    input  logic [width_a-1:0]         data_a,
    input  logic [width_b-1:0]         data_b,
    input  logic [widthad_a-1:0]       address_a,
    input  logic [widthad_b-1:0]       address_b,
    input  logic                       clock0,
    input  logic                       clock1,
    input  logic                       clocken0,
    input  logic                       clocken1,
    input  logic                       clocken2,
    input  logic                       clocken3,
    input  logic                       aclr0,
    input  logic                       aclr1,
    input  logic [width_byteena_a-1:0] byteena_a,
    input  logic [width_byteena_b-1:0] byteena_b,
    input  logic                       addressstall_a,
    input  logic                       addressstall_b,
    output logic [width_a-1:0]         q_a,
    output logic [width_b-1:0]         q_b,
    output logic [width_eccstatus-1:0] eccstatus
);
    // Intentionally empty: vendor internals are not modeled here.
endmodule
/* verilator lint_on UNDRIVEN */
/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on UNUSEDPARAM */
/* verilator lint_on DECLFILENAME */
