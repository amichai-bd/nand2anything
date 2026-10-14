// Deterministic Virtual JTAG scan-port stimulus (platform/DV.md "ASIC top
// equivalence"). A 10 MHz TCK; on each falling edge a xorshift state picks
// the instruction, TDI and at most one of capture/shift/update/update_ir
// (mostly shift), so every scan input of n2a_jtag_keyboard toggles. Two
// instances with the same SEED produce the same waveform.
module n2l_jtag_scan_stim #(
    parameter logic [31:0] SEED = 32'h2545_f491
) (
    output logic       tck,
    output logic       tdi,
    output logic [1:0] ir,
    output logic       capture,
    output logic       shift,
    output logic       update,
    output logic       update_ir
);
    logic [31:0] state;
    logic [31:0] next_state;

    always_comb begin
        next_state = state ^ (state << 13);
        next_state = next_state ^ (next_state >> 17);
        next_state = next_state ^ (next_state << 5);
    end

    initial begin
        state = SEED;
        {tck, tdi, ir, capture, shift, update, update_ir} = '0;
        #(1500ns);
        forever begin
            #(50ns);
            tck = 1'b1;
            #(50ns);
            tck = 1'b0;
            state = next_state;
            tdi = state[0];
            // ir changes rarely so scans stay open across several bits
            if (state[7:4] == 4'd0) ir = state[9:8];
            capture   = state[14:12] == 3'd0;
            update    = state[14:12] == 3'd1;
            update_ir = state[14:12] == 3'd2 && state[15];
            shift     = state[14:12] >= 3'd3;
        end
    end
endmodule
