// DV-only Verilator model of the IHP SG13G2 input pad cell (sg13g2_io):
// p2c follows pad. The PDK pin is inout; every use here is input-only, so
// the model declares it as an input. Never listed by a synthesis source list.
module sg13g2_IOPadIn (
    input  logic pad,
    output logic p2c
);
    assign p2c = pad;
endmodule
