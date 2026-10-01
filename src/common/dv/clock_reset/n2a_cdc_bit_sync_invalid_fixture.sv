module n2a_cdc_bit_sync_invalid_fixture;
  logic clk;
  logic reset;
  logic async_level;
  logic synchronized_level;

  n2a_cdc_bit_sync #(
    .STAGES(1)
  ) dut (
    .clk_i(clk),
    .reset_i(reset),
    .async_i(async_level),
    .sync_o(synchronized_level)
  );

  initial begin
    clk = 1'b0;
    reset = 1'b0;
    async_level = 1'b0;
    #100ns;
    $display("unexpected synchronized level=%0b", synchronized_level);
    $fatal(1, "invalid CDC synchronizer parameter was accepted");
  end

  always #20ns clk = ~clk;
endmodule
