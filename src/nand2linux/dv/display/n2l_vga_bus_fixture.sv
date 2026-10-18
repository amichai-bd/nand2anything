// Actual canonical bus and VGA storage; no CPU, raster or fake VGA reply.
module n2l_vga_bus_fixture #(
    parameter logic [31:0] RAM_READ_WORD = 32'h11223344
) (
    input logic clk, rst, valid, advance, signed_read,
    input logic [1:0] command, host_command,
    input logic [31:0] address, write_data, lookup_address,
    input logic [3:0] byte_enable,
    input logic [31:0] host_address, host_data,
    input logic [3:0] host_mask,
    output logic fetch_fault, data_fault, response_valid, response_error,
    output logic [31:0] read_data, host_read_data,
    output logic [7:0] host_status,
    output logic host_ready, host_inflight,
    output logic vga_read, vga_write,
    output logic [31:0] vga_word_index, vga_write_data,
    output logic [3:0] vga_lanes,
    output logic [3:0] ram_read_byte_en_Q103H,
    output logic [5:0] other_core_select, other_host_select,
    output logic hsync, vsync,
    output logic [3:0] red, green, blue
);
    logic unused_628_pixel_reset_ack_0;

    n2l_pkg::t_core2mem_req request;
    n2l_pkg::t_core2mem_resp response;
    n2l_pkg::t_host_mem_req host_request;
    n2l_pkg::t_host_mem_resp host_response;
    n2l_pkg::t_mem_word_req ram_req, clint_req, plic_req, uart_req, vga_req, warm_req;
    n2l_pkg::t_mem_word_req host_ram, host_clint, host_plic, host_uart, host_vga, host_warm;
    n2l_pkg::t_ps2_req ps2_req;
    logic [31:0] vga_response, host_vga_response;
    logic unused_request_fields;
    logic unused_pte_fault;
    assign request = '{cmd:n2l_pkg::t_mem_cmd'(command), address:address,
                      wr_data:write_data, byte_en:byte_enable, is_signed:signed_read};
    assign host_request = '{cmd:n2l_pkg::t_mem_cmd'(host_command), address:host_address,
                           wr_data:host_data, byte_en:host_mask};
    assign response_valid = response.valid;
    assign response_error = response.error;
    assign read_data = response.rd_data;
    assign host_status = host_response.status;
    assign host_read_data = host_response.rd_data;
    assign vga_read = vga_req.rd_en;
    assign vga_write = vga_req.wr_en;
    assign vga_word_index = vga_req.word_idx;
    assign vga_write_data = vga_req.wr_word;
    assign vga_lanes = vga_req.lane_wr_en;
    assign other_core_select = {ps2_req.valid, warm_req.rd_en || warm_req.wr_en,
        uart_req.rd_en || uart_req.wr_en, plic_req.rd_en || plic_req.wr_en,
        clint_req.rd_en || clint_req.wr_en, ram_req.rd_en || ram_req.wr_en};
    assign other_host_select = {1'b0, host_warm.rd_en || host_warm.wr_en,
        host_uart.rd_en || host_uart.wr_en, host_plic.rd_en || host_plic.wr_en,
        host_clint.rd_en || host_clint.wr_en, host_ram.rd_en || host_ram.wr_en};
    // Other peripherals are decode sentinels, not models of their registers.
    // The shared window and mailbox arms are decode sentinels here too
    n2l_pkg::t_mem_word_req hostwin_req, mailbox_req, host_hostwin, host_mailbox;
    assign unused_request_fields = ^{ram_req, clint_req, plic_req, uart_req,
        warm_req, ps2_req, host_ram, host_clint, host_plic, host_uart, host_warm,
        hostwin_req, mailbox_req, host_hostwin, host_mailbox};
    n2l_bus u_bus (
        .clk(clk), .rst(rst), .fetch_addr_Q100H(lookup_address),
        .data_addr_Q102H(lookup_address), .data_write_Q102H(command == n2l_pkg::MEM_CMD_WRITE),
        .data_word_Q102H(byte_enable == 4'hf), .data_wr_data_Q102H(write_data),
        .data_atomic_Q102H(1'b0), .data_pte_Q102H(1'b0),
        .fetch_access_fault_Q101H(fetch_fault), .data_access_fault_Q102H(data_fault),
        .pte_addr_Q102H(lookup_address), .pte_access_fault_Q102H(unused_pte_fault),
        .ready_Q103H(advance), .mem_req_Q103H(request), .mem_req_valid_Q103H(valid), .device_wait_Q103H(1'b0),
        .ram_rd_word_Q105H(RAM_READ_WORD), .clint_rd_word_Q104H(32'h22334455),
        .plic_rd_word_Q104H(32'h33445566), .uart_rd_word_Q104H(32'h44556677),
        .vga_rd_word_Q104H(vga_response), .ps2_rd_word_Q104H(32'h55667788),
        .ps2_rd_error_Q104H(1'b0), .ps2_req_Q103H(ps2_req),
        .warm_reset_rd_word_Q104H(32'h66778899), .ram_req_Q103H(ram_req),
        .ram_read_byte_en_Q103H(ram_read_byte_en_Q103H),
        .clint_req_Q103H(clint_req), .plic_req_Q103H(plic_req), .uart_req_Q103H(uart_req),
        .vga_req_Q103H(vga_req), .warm_reset_req_Q103H(warm_req), .mem_resp_Q105H(response),
        .hostwin_rd_word_Q104H(32'h77889900), .mailbox_rd_word_Q104H(32'h8899aa11),
        .hostwin_req_Q103H(hostwin_req), .mailbox_req_Q103H(mailbox_req),
        .host_hostwin_rd_word(32'h77889900), .host_mailbox_rd_word(32'h8899aa11),
        .host_hostwin_req(host_hostwin), .host_mailbox_req(host_mailbox),
        .quiesce(1'b0), .host_inflight(host_inflight), .host_mem_req(host_request),
        .host_ram_rd_word(32'h11223344), .host_ram_rd_done(1'b0),
        .host_clint_rd_word(32'h22334455), .host_plic_rd_word(32'h33445566),
        .host_uart_rd_word(32'h44556677), .host_vga_rd_word(host_vga_response),
        .host_warm_reset_rd_word(32'h66778899), .host_ram_req(host_ram),
        .host_clint_req(host_clint), .host_plic_req(host_plic), .host_uart_req(host_uart),
        .host_vga_req(host_vga), .host_warm_reset_req(host_warm),
        .host_mem_req_ready(host_ready), .host_mem_resp(host_response)
    );
    n2l_vga #(.SCANOUT_ENABLE(1'b0)) u_vga (
        .pixel_reset_ack(unused_628_pixel_reset_ack_0),
        .clk(clk), .rst(rst), .ready_Q103H(advance), .req_Q103H(vga_req),
        .host_req(host_vga), .rd_word_Q104H(vga_response), .host_rd_word(host_vga_response),
        .pix_clk(clk), .vga_hsync(hsync), .vga_vsync(vsync),
        .vga_r(red), .vga_g(green), .vga_b(blue)
    );
endmodule
