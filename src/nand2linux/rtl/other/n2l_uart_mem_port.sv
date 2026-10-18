`include "src/common/rtl/macros.vh"

// One common-endpoint word at a time. The SDRAM leg is a dedicated loader
// owner, never the public host-RAM port. VGA uses the normal admitted host
// read port and does not halt the hart. Requests are rechecked here so a bad
// integration cannot write the immutable ROM overlay or running SDRAM.
module n2l_uart_mem_port (
    input logic clk, rst,
    input logic held,
    input logic req_valid,
    output logic req_ready,
    input logic req_write,
    input logic [31:0] req_address, req_data,
    output logic rsp_valid, rsp_error,
    output logic [31:0] rsp_data,
    output logic busy,

    output logic ram_valid, ram_write,
    output logic [25:0] ram_address,
    output logic [127:0] ram_data,
    output logic [15:0] ram_mask,
    input logic ram_ready, ram_response, ram_idle,
    input logic [127:0] ram_line,

    output n2l_pkg::t_host_mem_req screen_req,
    input logic screen_ready,
    input n2l_pkg::t_host_mem_resp screen_rsp
);
    localparam logic [2:0] IDLE = 3'd0, RAM_REQUEST = 3'd1,
        RAM_WAIT = 3'd2, SCREEN_REQUEST = 3'd3, SCREEN_WAIT = 3'd4,
        REPLY = 3'd5;
    logic [2:0] state_q, state_d;
    logic [31:0] address_q, address_d, data_q, data_d, result_q, result_d;
    logic write_q, write_d, error_q, error_d;
    logic ram_range, screen_range, aligned;

    assign ram_range = req_address >= 32'h8000_1000 && req_address < 32'h8400_0000;
    assign screen_range = req_address >= 32'h3000_0000 && req_address < 32'h3000_4000;
    assign aligned = req_address[1:0] == 2'b00;
    assign req_ready = state_q == IDLE;
    assign busy = state_q != IDLE;
    assign rsp_valid = state_q == REPLY;
    assign rsp_error = error_q;
    assign rsp_data = result_q;
    assign ram_valid = state_q == RAM_REQUEST;
    assign ram_write = write_q;
    assign ram_address = {address_q[25:4], 4'b0000};
    assign ram_data = {96'b0, data_q} << {address_q[3:2], 5'b00000};
    assign ram_mask = 16'h000f << {address_q[3:2], 2'b00};
    always_comb begin
        screen_req = '0;
        screen_req.address = address_q;
        screen_req.byte_en = 4'hf;
        if (state_q == SCREEN_REQUEST) screen_req.cmd = n2l_pkg::MEM_CMD_READ;
    end

    always_comb begin
        state_d = state_q;
        address_d = address_q;
        data_d = data_q;
        write_d = write_q;
        result_d = result_q;
        error_d = error_q;
        case (state_q)
            IDLE: if (req_valid) begin
                address_d = req_address;
                data_d = req_data;
                write_d = req_write;
                result_d = '0;
                error_d = !aligned || !(ram_range && held || screen_range && !req_write);
                state_d = error_d ? REPLY : screen_range ? SCREEN_REQUEST : RAM_REQUEST;
            end
            RAM_REQUEST: if (ram_ready) state_d = RAM_WAIT;
            RAM_WAIT: if (write_q ? ram_idle : ram_response) begin
                if (!write_q) result_d = ram_line[32*address_q[3:2] +: 32];
                state_d = REPLY;
            end
            SCREEN_REQUEST: if (screen_ready) state_d = SCREEN_WAIT;
            SCREEN_WAIT: if (screen_rsp.status != n2l_pkg::HOST_MEM_STATUS_IDLE) begin
                error_d = screen_rsp.status != n2l_pkg::HOST_MEM_STATUS_DONE;
                result_d = screen_rsp.rd_data;
                state_d = REPLY;
            end
            REPLY: state_d = IDLE;
            default: state_d = IDLE;
        endcase
    end
    `N2A_DFF_ARST_VAL(state_q, state_d, clk, rst, IDLE)
    `N2A_DFF_ARST_VAL(address_q, address_d, clk, rst, '0)
    `N2A_DFF_ARST_VAL(data_q, data_d, clk, rst, '0)
    `N2A_DFF_ARST_VAL(write_q, write_d, clk, rst, '0)
    `N2A_DFF_ARST_VAL(result_q, result_d, clk, rst, '0)
    `N2A_DFF_ARST_VAL(error_q, error_d, clk, rst, '0)
    `N2A_ASSERT_CLOCKED_ARST_FATAL(clk, rst, !ram_valid || held,
        "loader SDRAM request escaped coherent hold")
    `N2A_ASSERT_CLOCKED_ARST_FATAL(clk, rst,
        !(ram_valid && screen_req.cmd != n2l_pkg::MEM_CMD_NONE), "two endpoint memory owners")
endmodule
