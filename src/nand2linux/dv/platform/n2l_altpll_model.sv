// Simulation-only stand-in for the Intel altpll megafunction as
// n2l_de2_115_pll instantiates it (platform/DV.md "ASIC top equivalence").
// Not a Quartus model: each output k is an ideal clock whose period is
// inclk0_input_frequency * clkk_divide_by / clkk_multiply_by and whose rising
// edges fall at ORIGIN_PS + clkk_phase_shift + n * period, so the board top
// runs unchanged with the relationships its parameters state (c0 25 MHz/0,
// c1 100 MHz/0, c2 100 MHz/-3 ns, c3 25 MHz/0, c4 25 MHz/180). The model
// ignores inclk; locked follows !areset one ORIGIN later.
/* verilator lint_off DECLFILENAME */
/* verilator lint_off UNUSEDPARAM */
/* verilator lint_off ZERODLY */
/* verilator lint_off UNUSEDSIGNAL */
module altpll #(
    parameter string intended_device_family = "",
    parameter string lpm_type               = "",
    parameter string operation_mode         = "",
    parameter string pll_type               = "",
    parameter string compensate_clock       = "",
    parameter int    inclk0_input_frequency = 20000,
    parameter string bandwidth_type         = "",
    parameter int    clk0_multiply_by       = 1,
    parameter int    clk0_divide_by         = 1,
    parameter int    clk0_duty_cycle        = 50,
    parameter string clk0_phase_shift       = "0",
    parameter int    clk1_multiply_by       = 1,
    parameter int    clk1_divide_by         = 1,
    parameter int    clk1_duty_cycle        = 50,
    parameter string clk1_phase_shift       = "0",
    parameter int    clk2_multiply_by       = 1,
    parameter int    clk2_divide_by         = 1,
    parameter int    clk2_duty_cycle        = 50,
    parameter string clk2_phase_shift       = "0",
    parameter int    clk3_multiply_by       = 1,
    parameter int    clk3_divide_by         = 1,
    parameter int    clk3_duty_cycle        = 50,
    parameter string clk3_phase_shift       = "0",
    parameter int    clk4_multiply_by       = 1,
    parameter int    clk4_divide_by         = 1,
    parameter int    clk4_duty_cycle        = 50,
    parameter string clk4_phase_shift       = "0",
    parameter string port_clk0              = "",
    parameter string port_clk1              = "",
    parameter string port_clk2              = "",
    parameter string port_clk3              = "",
    parameter string port_clk4              = "",
    parameter string port_locked            = "",
    parameter string port_areset            = "",
    parameter string port_inclk0            = "",
    parameter string port_inclk1            = "",
    parameter int    width_clock            = 5
) (
    input  logic [1:0]             inclk,
    input  logic                   areset,
    output logic [width_clock-1:0] clk,
    output logic                   locked,
    input  logic [5:0]             clkena,
    input  logic [3:0]             extclkena,
    input  logic                   pfdena,
    input  logic                   pllena
);
    // Common phase origin of every output (the first c0/c1 rising edge)
    localparam longint ORIGIN_PS = 1000000;

    function automatic longint phase_ps(input string text);
        int value;
        value = 0;
        void'($sscanf(text, "%d", value));
        return longint'(value);
    endfunction

    initial clk = '0;

    for (genvar k = 0; k < 5; k++) begin : g_clock
        localparam int MULTIPLY = k == 0 ? clk0_multiply_by : k == 1 ? clk1_multiply_by :
                                  k == 2 ? clk2_multiply_by : k == 3 ? clk3_multiply_by : clk4_multiply_by;
        localparam int DIVIDE   = k == 0 ? clk0_divide_by : k == 1 ? clk1_divide_by :
                                  k == 2 ? clk2_divide_by : k == 3 ? clk3_divide_by : clk4_divide_by;
        localparam longint PERIOD_PS = longint'(inclk0_input_frequency) * longint'(DIVIDE) / longint'(MULTIPLY);
        initial begin
            longint shift;
            shift = phase_ps(k == 0 ? clk0_phase_shift : k == 1 ? clk1_phase_shift :
                             k == 2 ? clk2_phase_shift : k == 3 ? clk3_phase_shift : clk4_phase_shift);
            shift = ((shift % PERIOD_PS) + PERIOD_PS) % PERIOD_PS;
            #((ORIGIN_PS + shift) * 1ps);
            forever begin
                clk[k] = 1'b1;
                #((PERIOD_PS / 2) * 1ps);
                clk[k] = 1'b0;
                #((PERIOD_PS - PERIOD_PS / 2) * 1ps);
            end
        end
    end

    initial locked = 1'b0;
    always @(areset) begin
        if (areset) locked = 1'b0;
        else begin
            #(ORIGIN_PS * 1ps);
            locked = !areset;
        end
    end
endmodule
/* verilator lint_on ZERODLY */
/* verilator lint_on UNUSEDSIGNAL */
/* verilator lint_on UNUSEDPARAM */
