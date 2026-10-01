module build_fixture;
  initial begin
    assert (8'h2a == 8'h2a)
      else $fatal(1, "fixture assertion failed");
    $display("build_fixture: PASS");
    $finish;
  end
endmodule
