`include "src/common/rtl/macros.vh"

module n2a_nba_fixture (
    input logic clk_i,
    input logic reset_i,
    input logic index_i,
    input logic [7:0] data_i,
    output logic [7:0] q_o,
    output logic [7:0] old_q_o,
    output logic [7:0] array_old_o,
    output logic [7:0] priority_o
);
    // Two actual word registers; the aggregate is a read-only indexed view.
    // Selection logic keeps indexed-address coverage while macro operands are
    // named. Direct indexed macro-argument coverage no longer fits the BKM.
    logic [7:0] word0_q, word1_q;
    logic [7:0] words [0:1];
    logic [7:0] selected_old_word;
    assign words[0] = word0_q;
    assign words[1] = word1_q;
    assign selected_old_word = words[index_i];
    always_ff @(posedge clk_i) begin
        if (reset_i) begin
            `N2A_NBA(q_o, 8'h12);
            `N2A_NBA(old_q_o, 8'h00);
            `N2A_NBA(word0_q, 8'h34);
            `N2A_NBA(word1_q, 8'h56);
            `N2A_NBA(array_old_o, 8'h00);
            `N2A_NBA(priority_o, 8'h00);
        end else begin
            `N2A_NBA(q_o, data_i);
            `N2A_NBA(old_q_o, q_o);
            // An unknown index writes neither register, just as an indexed
            // array write does; a bare if/else would incorrectly write word0.
            if (index_i == 1'b0) begin
                `N2A_NBA(word0_q, data_i);
            end
            if (index_i == 1'b1) begin
                `N2A_NBA(word1_q, data_i);
            end
            `N2A_NBA(array_old_o, selected_old_word);
            `N2A_NBA(priority_o, 8'hAA);
            `N2A_NBA(priority_o, data_i);
        end
`ifndef SYNTHESIS
        `N2A_ASSERT_IMMEDIATE(1'b1);
        `N2A_ASSERT_IMMEDIATE_FATAL(1'b1, "immediate fixture failure");
`endif
    end
endmodule
