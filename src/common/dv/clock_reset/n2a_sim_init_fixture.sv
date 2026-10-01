`include "src/common/rtl/macros.vh"

// Native fixture for the simulation-initialization forms. Without +ROM_HEX it
// terminates through the missing-image fatal (the registry target is an
// expected-nonzero run); the evidence runner executes the same binary with
// explicit plusarg vectors and reads the SIM_INIT line.
module n2a_sim_init_fixture;
  logic [15:0] rom_a [0:3];
  logic [15:0] rom_b [0:3];
  int          knob;
  logic        mode;

  `N2A_MEM_INIT_FILE(rom_a, "src/common/dv/clock_reset/n2a_sim_init_rom.hex")
  localparam int unsigned ROM_PATH_BITS = 8*64;
  `N2A_MEM_INIT_PLUSARG(rom_b, "ROM_HEX=%s", ROM_PATH_BITS, "n2a_sim_init_fixture: +ROM_HEX=<path> is required in simulation")
  `N2A_PLUSARG_INT(knob, "KNOB=%d", 0)
  `N2A_PLUSARG_CHOICE2(mode, "MODE=%s", 1'b0, "a", 1'b0, "b", 1'b1,
      "n2a_sim_init_fixture: +MODE=%s is neither a nor b")

  initial begin
    #1;
    $display("SIM_INIT rom_a=%h,%h,%h,%h rom_b=%h,%h,%h,%h knob=%0d mode=%0d",
        rom_a[0], rom_a[1], rom_a[2], rom_a[3],
        rom_b[0], rom_b[1], rom_b[2], rom_b[3], knob, mode);
    $finish;
  end
endmodule
