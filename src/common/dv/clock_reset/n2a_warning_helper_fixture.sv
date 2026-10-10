`include "src/common/rtl/macros.vh"

// Non-product macro boundary. Python owns the vectors and output scoreboard.
// HOLD changes with a blocking assignment at the active edge deliberately:
// its history must sample the same value as the held register, not $past(HOLD).
module n2a_warning_helper_fixture;
  timeunit 1ns;
  timeprecision 1ps;

  logic clk;
  logic reset_i;
  logic hold_i;
  logic corrupt_i;
  logic [15:0] data_i;
  logic [7:0] payload_q;
  logic [7:0] payload_d;
  logic update_enable;
  logic next_hold;
  string vector_path;
  int vector_file;
  int vector_count;
  int fields;

  assign payload_d = data_i[7:0];
  assign update_enable = !hold_i || corrupt_i;
  `N2A_DFF_RST_EN(payload_q, payload_d, clk, update_enable, reset_i, 8'h00)
  `N2A_UNUSED_BITS(unused_data_bits, data_i[15:8])
  `N2A_ASSERT_ERROR_STABLE_WHEN(e_payload_stable, clk, reset_i, hold_i, payload_q)

  initial begin
    clk = 1'b0;
    forever #20 clk = ~clk;
  end

  initial begin
    reset_i = 1'b1;
    hold_i = 1'b0;
    corrupt_i = 1'b0;
    data_i = '0;
    if (!$value$plusargs("VECTORS=%s", vector_path))
      $fatal(1, "warning helper fixture requires +VECTORS");
    vector_file = $fopen(vector_path, "r");
    if (vector_file == 0)
      $fatal(1, "warning helper fixture could not open vectors");
    fields = $fscanf(vector_file, "%d\n", vector_count);
    if (fields != 1 || vector_count < 1 || vector_count > 32)
      $fatal(1, "warning helper fixture invalid vector count");
    for (int cycle = 0; cycle < vector_count; cycle++) begin
      @(negedge clk);
      fields = $fscanf(vector_file, "%b %b %b %h\n", reset_i, next_hold, corrupt_i, data_i);
      if (fields != 4)
        $fatal(1, "warning helper fixture invalid vector");
      @(posedge clk);
      hold_i = next_hold;
      #1;
      $display("HELPER_SAMPLE cycle=%0d hold=%0b payload=%02h", cycle, hold_i, payload_q);
    end
    $fclose(vector_file);
    $display("HELPER_DONE cycles=%0d", vector_count);
    $finish;
  end
endmodule
