// The image has exactly 16 one-digit words for the clamped 1-bit array so
// the only diagnostic is the parameter assertion, never an image-loading
// warning. Native targets run from the repository root, hence the path.
module n2a_rom_invalid_data_width_fixture;
  logic       clk;
  logic [3:0] address;
  logic [0:0] read_data;

  n2a_rom #(
    .DATA_WIDTH(0), .DEPTH(16),
    .INIT_FILE("src/common/dv/memory/rom_images/rom_invalid_data_width_16x1.hex")
  ) dut (
    .clk_i(clk),
    .address_i(address),
    .read_data_o(read_data)
  );

  initial begin
    clk = 1'b0;
    address = '0;
    #100ns;
    $display("unexpected invalid ROM output=%0h", read_data);
    $fatal(1, "invalid ROM data width was accepted");
  end

  always #20ns clk = ~clk;
endmodule
