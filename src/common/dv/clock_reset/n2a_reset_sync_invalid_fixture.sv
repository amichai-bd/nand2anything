module n2a_reset_sync_invalid_fixture;
  logic clk;
  logic reset;
  logic synchronized_reset;

  n2a_reset_sync #(
    .STAGES(1)
  ) dut (
    .clk_i(clk),
    .async_reset_i(reset),
    .reset_o(synchronized_reset)
  );

  initial begin
    clk = 1'b0;
    reset = 1'b0;
    #100ns;
    $display("unexpected synchronized reset=%0b", synchronized_reset);
    $fatal(1, "invalid reset synchronizer parameter was accepted");
  end

  always #20ns clk = ~clk;
endmodule
