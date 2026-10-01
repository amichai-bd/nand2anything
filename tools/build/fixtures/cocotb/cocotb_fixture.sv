module cocotb_fixture (
  input  logic       clk_i,
  input  logic       rst_ni,
  input  logic [7:0] data_i,
  output logic [7:0] data_o
);
  always_ff @(posedge clk_i) begin
    if (!rst_ni) begin
      data_o <= 8'h00;
    end else begin
      data_o <= data_i + 8'h01;
    end
  end
endmodule
