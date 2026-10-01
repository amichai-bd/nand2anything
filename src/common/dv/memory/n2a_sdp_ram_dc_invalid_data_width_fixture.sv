module n2a_sdp_ram_dc_invalid_data_width_fixture;
  logic       write_clk;
  logic       read_clk;
  logic       write_enable;
  logic [1:0] write_address;
  logic [1:0] read_address;
  logic [0:0] write_data;
  logic [0:0] read_data;

  n2a_sdp_ram_dc #(
    .DATA_WIDTH(0), .DEPTH(4)
  ) dut (
    .write_clk_i(write_clk),
    .write_enable_i(write_enable),
    .write_address_i(write_address),
    .write_data_i(write_data),
    .read_clk_i(read_clk),
    .read_address_i(read_address),
    .read_data_o(read_data)
  );

  initial begin
    write_clk = 1'b0;
    read_clk = 1'b0;
    write_enable = 1'b0;
    write_address = '0;
    read_address = '0;
    write_data = '0;
    #100ns;
    $display("unexpected invalid RAM output=%0h", read_data);
    $fatal(1, "invalid dual-clock RAM data width was accepted");
  end

  always #20ns write_clk = ~write_clk;
  always #17ns read_clk = ~read_clk;
endmodule
