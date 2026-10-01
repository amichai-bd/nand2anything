module hack_alu (
    input  logic [15:0] x_i,
    input  logic [15:0] y_i,
    input  logic        zx_i,
    input  logic        nx_i,
    input  logic        zy_i,
    input  logic        ny_i,
    input  logic        f_i,
    input  logic        no_i,
    output logic [15:0] out_o,
    output logic        zr_o,
    output logic        ng_o
);
    logic [15:0] x_zeroed;
    logic [15:0] x_selected;
    logic [15:0] y_zeroed;
    logic [15:0] y_selected;
    logic [15:0] function_result;
    logic [15:0] final_result;

    always_comb begin
        x_zeroed = zx_i ? 16'h0000 : x_i;
        x_selected = nx_i ? ~x_zeroed : x_zeroed;
        y_zeroed = zy_i ? 16'h0000 : y_i;
        y_selected = ny_i ? ~y_zeroed : y_zeroed;

        function_result = f_i
            ? x_selected + y_selected
            : x_selected & y_selected;
        final_result = no_i ? ~function_result : function_result;

        out_o = final_result;
        zr_o = final_result == 16'h0000;
        ng_o = final_result[15];
    end
endmodule
