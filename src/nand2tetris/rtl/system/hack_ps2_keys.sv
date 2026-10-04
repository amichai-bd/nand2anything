`include "src/common/rtl/macros.vh"

// PS/2 scan-code set 2 to Hack keyboard code.
//
// key_code_o is the Hack code of the key currently held (0 when none).
// Scan bytes come from the common n2a_ps2_rx or from the inject port (the
// board's JTAG keyboard endpoint, n2a_jtag_keyboard), merged into one stream:
// a physical frame owns its cycle and the offer is refused (inject_ready_o
// low) only in that cycle, so the host endpoint retries exactly that byte.
// F0 marks a break, E0 an extended key. The decoder remembers the raw identity {extended, scan} of the last
// key made and clears it when that same key breaks, so a release always
// matches its press even when shift changed in between. Shift keys only set
// the shift flags and never become the held key. Unmapped keys are held as
// code 0. Frames with a parity or stop error are ignored.
module hack_ps2_keys #(
    parameter int unsigned CLOCK_HZ = 25000000
) (
    input  logic       clk_i,
    input  logic       rst_i,
    input  logic       ps2_clk_i,
    input  logic       ps2_data_i,
    input  logic       inject_valid_i,
    input  logic [7:0] inject_byte_i,
    output logic       inject_ready_o,
    output logic [7:0] key_code_o
);
    localparam logic [7:0] SCAN_BREAK = 8'hF0;
    localparam logic [7:0] SCAN_EXTENDED = 8'hE0;
    localparam logic [7:0] SCAN_SHIFT_LEFT = 8'h12;
    localparam logic [7:0] SCAN_SHIFT_RIGHT = 8'h59;

    typedef struct packed {
        logic       break_pending;
        logic       extended_pending;
        logic       shift_left;
        logic       shift_right;
        logic       held_extended;
        logic [7:0] held_scan;
    } decoder_t;

    localparam decoder_t DECODER_RESET = '{default: '0};

    decoder_t   q;
    decoder_t   d;
    logic       rx_valid;
    logic [7:0] rx_byte;
    logic       parity_error;
    logic       frame_error;
    logic       inject_accepted;
    logic       byte_accepted;
    logic [7:0] byte_value;
    logic       byte_is_shift;
    logic       shift_held;
    logic       held_any;
    logic [7:0] unshifted_code;
    logic [7:0] shifted_code;

    // The common receiver resets asynchronously; rst_i is a synchronous
    // system reset, so its release is already aligned to clk_i.
    // Timeout and raw activity strobes are diagnostics this decoder ignores.
    /* verilator lint_off PINCONNECTEMPTY */
    n2a_ps2_rx #(
        .CLOCK_HZ(CLOCK_HZ)
    ) u_ps2_rx (
        .clk_i         (clk_i),
        .reset_i       (rst_i),
        .enable_i      (1'b1),
        .abort_i       (1'b0),
        .ps2_clk_i     (ps2_clk_i),
        .ps2_data_i    (ps2_data_i),
        .byte_valid_o  (rx_valid),
        .byte_o        (rx_byte),
        .parity_error_o(parity_error),
        .frame_error_o (frame_error),
        .timeout_o     (),
        .activity_o    ()
    );
    /* verilator lint_on PINCONNECTEMPTY */

    // Any physical frame event (good or malformed) owns the cycle; an injected
    // byte is accepted in every other cycle and never alters a physical frame.
    assign inject_ready_o = !rx_valid;
    assign inject_accepted = inject_valid_i && inject_ready_o;
    assign byte_accepted =
        (rx_valid && !parity_error && !frame_error) || inject_accepted;
    assign byte_value = rx_valid ? rx_byte : inject_byte_i;
    assign byte_is_shift =
        byte_value == SCAN_SHIFT_LEFT || byte_value == SCAN_SHIFT_RIGHT;

    always_comb begin
        d = q;
        if (byte_accepted) begin
            if (byte_value == SCAN_BREAK) begin
                d.break_pending = 1'b1;
            end else if (byte_value == SCAN_EXTENDED) begin
                d.extended_pending = 1'b1;
            end else begin
                d.break_pending = 1'b0;
                d.extended_pending = 1'b0;
                if (byte_is_shift && !q.extended_pending) begin
                    if (byte_value == SCAN_SHIFT_LEFT) begin
                        d.shift_left = !q.break_pending;
                    end else begin
                        d.shift_right = !q.break_pending;
                    end
                end else if (!q.break_pending) begin
                    d.held_extended = q.extended_pending;
                    d.held_scan = byte_value;
                end else if (q.held_extended == q.extended_pending &&
                             q.held_scan == byte_value) begin
                    d.held_extended = 1'b0;
                    d.held_scan = '0;
                end
            end
        end
    end

    `N2A_DFF_RST_VAL(q, d, clk_i, rst_i, DECODER_RESET)

    assign shift_held = q.shift_left || q.shift_right;
    assign held_any = q.held_extended || (q.held_scan != 8'h00);

    // Set-2 table for the held key: unshifted and shifted Hack codes.
    // Letters are lowercase ASCII, uppercase with shift; special keys use the
    // Hack codes 128..152; unmapped keys give 0.
    always_comb begin
        unshifted_code = 8'd0;
        shifted_code = 8'd0;
        if (q.held_extended) begin
            unique case (q.held_scan)
                8'h6B: unshifted_code = 8'd130;  // left
                8'h75: unshifted_code = 8'd131;  // up
                8'h74: unshifted_code = 8'd132;  // right
                8'h72: unshifted_code = 8'd133;  // down
                8'h6C: unshifted_code = 8'd134;  // home
                8'h69: unshifted_code = 8'd135;  // end
                8'h7D: unshifted_code = 8'd136;  // page up
                8'h7A: unshifted_code = 8'd137;  // page down
                8'h70: unshifted_code = 8'd138;  // insert
                8'h71: unshifted_code = 8'd139;  // delete
                8'h5A: unshifted_code = 8'd128;  // keypad enter
                default: unshifted_code = 8'd0;
            endcase
            shifted_code = unshifted_code;
        end else begin
            unique case (q.held_scan)
                8'h1C: begin unshifted_code = "a"; shifted_code = "A"; end
                8'h32: begin unshifted_code = "b"; shifted_code = "B"; end
                8'h21: begin unshifted_code = "c"; shifted_code = "C"; end
                8'h23: begin unshifted_code = "d"; shifted_code = "D"; end
                8'h24: begin unshifted_code = "e"; shifted_code = "E"; end
                8'h2B: begin unshifted_code = "f"; shifted_code = "F"; end
                8'h34: begin unshifted_code = "g"; shifted_code = "G"; end
                8'h33: begin unshifted_code = "h"; shifted_code = "H"; end
                8'h43: begin unshifted_code = "i"; shifted_code = "I"; end
                8'h3B: begin unshifted_code = "j"; shifted_code = "J"; end
                8'h42: begin unshifted_code = "k"; shifted_code = "K"; end
                8'h4B: begin unshifted_code = "l"; shifted_code = "L"; end
                8'h3A: begin unshifted_code = "m"; shifted_code = "M"; end
                8'h31: begin unshifted_code = "n"; shifted_code = "N"; end
                8'h44: begin unshifted_code = "o"; shifted_code = "O"; end
                8'h4D: begin unshifted_code = "p"; shifted_code = "P"; end
                8'h15: begin unshifted_code = "q"; shifted_code = "Q"; end
                8'h2D: begin unshifted_code = "r"; shifted_code = "R"; end
                8'h1B: begin unshifted_code = "s"; shifted_code = "S"; end
                8'h2C: begin unshifted_code = "t"; shifted_code = "T"; end
                8'h3C: begin unshifted_code = "u"; shifted_code = "U"; end
                8'h2A: begin unshifted_code = "v"; shifted_code = "V"; end
                8'h1D: begin unshifted_code = "w"; shifted_code = "W"; end
                8'h22: begin unshifted_code = "x"; shifted_code = "X"; end
                8'h35: begin unshifted_code = "y"; shifted_code = "Y"; end
                8'h1A: begin unshifted_code = "z"; shifted_code = "Z"; end
                8'h45: begin unshifted_code = "0"; shifted_code = ")"; end
                8'h16: begin unshifted_code = "1"; shifted_code = "!"; end
                8'h1E: begin unshifted_code = "2"; shifted_code = "@"; end
                8'h26: begin unshifted_code = "3"; shifted_code = "#"; end
                8'h25: begin unshifted_code = "4"; shifted_code = "$"; end
                8'h2E: begin unshifted_code = "5"; shifted_code = "%"; end
                8'h36: begin unshifted_code = "6"; shifted_code = "^"; end
                8'h3D: begin unshifted_code = "7"; shifted_code = "&"; end
                8'h3E: begin unshifted_code = "8"; shifted_code = "*"; end
                8'h46: begin unshifted_code = "9"; shifted_code = "("; end
                8'h29: begin unshifted_code = " "; shifted_code = " "; end
                8'h4E: begin unshifted_code = "-"; shifted_code = "_"; end
                8'h55: begin unshifted_code = "="; shifted_code = "+"; end
                8'h54: begin unshifted_code = "["; shifted_code = "{"; end
                8'h5B: begin unshifted_code = "]"; shifted_code = "}"; end
                8'h5D: begin unshifted_code = 8'h5C; shifted_code = "|"; end   // backslash
                8'h4C: begin unshifted_code = ";"; shifted_code = ":"; end
                8'h52: begin unshifted_code = "'"; shifted_code = 8'h22; end   // double quote
                8'h0E: begin unshifted_code = "`"; shifted_code = "~"; end
                8'h41: begin unshifted_code = ","; shifted_code = "<"; end
                8'h49: begin unshifted_code = "."; shifted_code = ">"; end
                8'h4A: begin unshifted_code = "/"; shifted_code = "?"; end
                8'h5A: begin unshifted_code = 8'd128; shifted_code = 8'd128; end  // enter
                8'h66: begin unshifted_code = 8'd129; shifted_code = 8'd129; end  // backspace
                8'h76: begin unshifted_code = 8'd140; shifted_code = 8'd140; end  // esc
                8'h05: begin unshifted_code = 8'd141; shifted_code = 8'd141; end  // F1
                8'h06: begin unshifted_code = 8'd142; shifted_code = 8'd142; end  // F2
                8'h04: begin unshifted_code = 8'd143; shifted_code = 8'd143; end  // F3
                8'h0C: begin unshifted_code = 8'd144; shifted_code = 8'd144; end  // F4
                8'h03: begin unshifted_code = 8'd145; shifted_code = 8'd145; end  // F5
                8'h0B: begin unshifted_code = 8'd146; shifted_code = 8'd146; end  // F6
                8'h83: begin unshifted_code = 8'd147; shifted_code = 8'd147; end  // F7
                8'h0A: begin unshifted_code = 8'd148; shifted_code = 8'd148; end  // F8
                8'h01: begin unshifted_code = 8'd149; shifted_code = 8'd149; end  // F9
                8'h09: begin unshifted_code = 8'd150; shifted_code = 8'd150; end  // F10
                8'h78: begin unshifted_code = 8'd151; shifted_code = 8'd151; end  // F11
                8'h07: begin unshifted_code = 8'd152; shifted_code = 8'd152; end  // F12
                default: begin unshifted_code = 8'd0; shifted_code = 8'd0; end
            endcase
        end
    end

    always_comb begin
        key_code_o = 8'd0;
        if (held_any) begin
            key_code_o = shift_held ? shifted_code : unshifted_code;
        end
    end
endmodule
