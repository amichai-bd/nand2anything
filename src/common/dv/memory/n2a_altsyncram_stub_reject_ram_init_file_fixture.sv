// Adverse probe of the DV-only altsyncram port stub: it requests a parameter
// shape outside the common backend contracts and must be rejected at
// elaboration. Every pin is connected so the only diagnostic is the stub's.
module n2a_altsyncram_stub_reject_ram_init_file_fixture;
  logic       clock0;
  logic       clock1;
  logic [7:0] q_a;
  logic [7:0] q_b;
  logic [2:0] eccstatus;

  altsyncram #(
    .operation_mode("SINGLE_PORT"),
    .intended_device_family("MAX 10"),
    .ram_block_type("M9K"),
    .lpm_type("altsyncram"),
    .width_a(8),
    .widthad_a(4),
    .numwords_a(16),
    .width_byteena_a(1),
    .outdata_reg_a("UNREGISTERED"),
    .read_during_write_mode_port_a("OLD_DATA"),
    .width_b(8),
    .widthad_b(4),
    .numwords_b(16),
    .outdata_reg_b("UNREGISTERED"),
    .clock_enable_input_a("BYPASS"),
    .clock_enable_output_a("BYPASS"),
    .clock_enable_input_b("BYPASS"),
    .clock_enable_output_b("BYPASS"),
    .address_reg_b("CLOCK0"),
    .rdcontrol_reg_b("CLOCK0"),
    .read_during_write_mode_mixed_ports("OLD_DATA"),
    .init_file("src/common/dv/memory/rom_images/rom_16x8.hex"),
    .power_up_uninitialized("FALSE")
  ) dut (
    .wren_a(1'b0),
    .wren_b(1'b0),
    .rden_a(1'b1),
    .rden_b(1'b1),
    .data_a(8'h00),
    .data_b(8'h00),
    .address_a(4'h0),
    .address_b(4'h0),
    .clock0(clock0),
    .clock1(clock1),
    .clocken0(1'b1),
    .clocken1(1'b1),
    .clocken2(1'b1),
    .clocken3(1'b1),
    .aclr0(1'b0),
    .aclr1(1'b0),
    .byteena_a(1'b1),
    .byteena_b(1'b1),
    .addressstall_a(1'b0),
    .addressstall_b(1'b0),
    .q_a(q_a),
    .q_b(q_b),
    .eccstatus(eccstatus)
  );

  initial begin
    clock0 = 1'b0;
    clock1 = 1'b0;
    #100ns;
    $display("unexpected stub outputs q_a=%0h q_b=%0h eccstatus=%0h", q_a, q_b, eccstatus);
    $fatal(1, "altsyncram stub accepted an initialized RAM");
  end

  always #20ns clock0 = ~clock0;
  always #17ns clock1 = ~clock1;
endmodule
