// A plusarg-selected image with no plusarg on the command line: the
// portable ROM must stop at time zero with its diagnostic instead of
// simulating uninitialized contents. The native builder runs the binary
// without arguments, which is exactly the missing-plusarg case.
module n2a_rom_missing_plusarg_fixture;
  logic       clk;
  logic [3:0] address;
  logic [7:0] read_data;

  n2a_rom #(
    .DATA_WIDTH(8),
    .DEPTH(16),
    .INIT_PLUSARG_FORMAT("ROM_HEX=%s")
  ) dut (
    .clk_i(clk),
    .address_i(address),
    .read_data_o(read_data)
  );

  initial begin
    clk = 1'b0;
    address = '0;
    #100ns;
    $display("unexpected ROM output without an image=%0h", read_data);
    $fatal(1, "a missing ROM image plusarg was accepted");
  end

  always #20ns clk = ~clk;
endmodule
