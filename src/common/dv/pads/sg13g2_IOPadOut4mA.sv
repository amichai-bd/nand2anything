// DV-only Verilator model of the IHP SG13G2 4 mA output pad cell
// (sg13g2_io): pad follows c2p. The PDK pin is inout; every use here is
// output-only, so the model declares it as an output. Never listed by a
// synthesis source list.
module sg13g2_IOPadOut4mA (
    input  logic c2p,
    output logic pad
);
    assign pad = c2p;
endmodule
