// The image has exactly the clamped implementation depth (3 words) so the
// only diagnostic is the parameter assertion, never an image-loading
// warning. Native targets run from the repository root, hence the path.
module n2a_rom_invalid_depth_fixture;
  logic       clk;
  logic [1:0] address;
  logic [7:0] read_data;

  n2a_rom #(
    .DATA_WIDTH(8), .DEPTH(3), .ADDR_WIDTH(2),
    .INIT_FILE("src/common/dv/memory/rom_images/rom_invalid_depth_3x8.hex")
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
    $fatal(1, "invalid ROM depth was accepted");
  end

  always #20ns clk = ~clk;
endmodule
