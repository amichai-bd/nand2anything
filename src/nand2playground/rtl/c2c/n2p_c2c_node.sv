`include "src/common/rtl/macros.vh"

// One c2c node (wiki/src/nand2playground/c2c/HAS.md). Every board runs this
// same node: a UART host port, a c2c link port, a small control-register (CR)
// file and a word memory. A request whose hop count is zero executes here; a
// request from the UART with a nonzero hop count is forwarded over the link
// with the count decremented, and the peer's response is streamed back. One
// transaction is in flight at a time.
//
// rst is the synchronous node reset. The common UART and synchronizer blocks
// assert it asynchronously by their own contracts; its release is already
// synchronous to clk, so the mixed use is intended (as in hack_computer).
/* verilator lint_off SYNCASYNCNET */
module n2p_c2c_node #(
    parameter logic [3:0]  NODE_ID = 4'd0,
    parameter int unsigned CLKS_PER_BIT = 217,
    parameter int unsigned MEM_WORDS = 1024,
    parameter int unsigned TIMEOUT_CYCLES = 1 << 20,
    parameter int unsigned LINK_UP_DELAY = 16
) (
    input  logic        clk,
    input  logic        rst,
    input  logic        uart_rx_i,
    output logic        uart_tx_o,
    output logic [31:0] led_o,
    output logic        link_up_o,
    // c2c board pins, see n2p_c2c_link.
    output logic        c2c_ready_n_o,
    output logic        c2c_tx_req_o,
    output logic [3:0]  c2c_tx_d_o,
    output logic        c2c_rx_ack_o,
    input  logic        c2c_peer_ready_n_i,
    input  logic        c2c_rx_req_i,
    input  logic [3:0]  c2c_rx_d_i,
    input  logic        c2c_tx_ack_i
);
    import n2p_c2c_pkg::*;

    localparam int unsigned MEM_AW = $clog2(MEM_WORDS);
    localparam int unsigned TIMER_W = $clog2(TIMEOUT_CYCLES + 1);
    localparam logic [TIMER_W-1:0] TIMER_LAST = TIMER_W'(TIMEOUT_CYCLES);
    localparam logic PORT_UART = 1'b0;
    localparam logic PORT_C2C = 1'b1;

    typedef enum logic [3:0] {
        E_IDLE,
        E_COUNT,
        E_ADDR0,
        E_ADDR1,
        E_DECODE,
        E_DRAIN,
        E_RESP,
        E_WRITE,
        E_RD_STATUS,
        E_RD_ISSUE,
        E_RD_LATCH,
        E_RD_SEND,
        E_F_HDR,
        E_F_DATA,
        E_F_STATUS,
        E_F_RDATA
    } state_t;

    `N2A_ASSERT_PARAM(g_invalid_mem_words,
        (MEM_WORDS >= 256) && (MEM_WORDS <= 65536) &&
        ((MEM_WORDS & (MEM_WORDS - 1)) == 0),
        "n2p_c2c_node MEM_WORDS must be a power of two in 256..65536")

    // Byte ports.
    logic       urx_pulse, urx_framing_error, unused_urx_busy;
    logic [7:0] urx_byte;
    logic       urx_valid_q, urx_valid_d;
    logic [7:0] urx_hold_q, urx_hold_d;
    logic       urx_overflow_q, urx_overflow_d;
    logic       urx_framing_q, urx_framing_d;
    logic       utx_valid, utx_ready, unused_utx_busy;
    logic       link_tx_valid, link_tx_ready;
    logic       link_rx_valid, link_rx_ready;
    logic [7:0] link_rx_byte;
    logic       link_up, peer_ready;

    // Engine-facing port selection.
    logic       in_port, in_valid, in_pop;
    logic [7:0] in_byte;
    logic       out_port, out_valid, out_ready;
    logic [7:0] out_byte;

    // Engine state.
    state_t       state_q, state_d;
    logic         src_q, src_d;
    logic [7:0]   cmd_q, cmd_d;
    logic [7:0]   count_m1_q, count_m1_d;
    logic [15:0]  addr_q, addr_d;
    logic [10:0]  bytes_left_q, bytes_left_d;
    logic [31:0]  word_q, word_d;
    logic [7:0]   status_q, status_d;
    logic [1:0]   hdr_index_q, hdr_index_d;
    logic [TIMER_W-1:0] timer_q, timer_d;

    // Control registers and counters.
    logic [31:0]  scratch0_q, scratch0_d;
    logic [31:0]  scratch1_q, scratch1_d;
    logic [31:0]  led_q, led_d;
    logic [31:0]  tx_bytes_q, tx_bytes_d;
    logic [31:0]  rx_bytes_q, rx_bytes_d;
    logic [31:0]  requests_q, requests_d;
    logic [31:0]  cr_rdata;

    // Memory port.
    logic         mem_we;
    logic [31:0]  mem_rdata;

    // Decode helpers.
    logic [1:0]   op;
    logic         is_write, is_mem;
    logic [9:0]   word_count;
    logic [10:0]  frame_bytes;
    logic [16:0]  addr_end;
    logic [16:0]  space_words;
    logic [31:0]  word_next;
    logic         progress;

    n2a_uart_rx #(.CLKS_PER_BIT(CLKS_PER_BIT)) u_uart_rx (
        .clk_i(clk), .reset_i(rst), .rx_i(uart_rx_i),
        .byte_o(urx_byte), .byte_valid_o(urx_pulse), .busy_o(unused_urx_busy),
        .framing_error_o(urx_framing_error)
    );
    n2a_uart_tx #(.CLKS_PER_BIT(CLKS_PER_BIT)) u_uart_tx (
        .clk_i(clk), .reset_i(rst), .byte_valid_i(utx_valid),
        .byte_ready_o(utx_ready), .byte_i(out_byte), .busy_o(unused_utx_busy),
        .tx_o(uart_tx_o)
    );
    n2p_c2c_link #(.UP_DELAY(LINK_UP_DELAY)) u_link (
        .clk(clk), .rst(rst),
        .tx_valid_i(link_tx_valid), .tx_byte_i(out_byte),
        .tx_ready_o(link_tx_ready),
        .rx_valid_o(link_rx_valid), .rx_byte_o(link_rx_byte),
        .rx_ready_i(link_rx_ready),
        .link_up_o(link_up), .peer_ready_o(peer_ready),
        .c2c_ready_n_o(c2c_ready_n_o), .c2c_tx_req_o(c2c_tx_req_o),
        .c2c_tx_d_o(c2c_tx_d_o), .c2c_rx_ack_o(c2c_rx_ack_o),
        .c2c_peer_ready_n_i(c2c_peer_ready_n_i), .c2c_rx_req_i(c2c_rx_req_i),
        .c2c_rx_d_i(c2c_rx_d_i), .c2c_tx_ack_i(c2c_tx_ack_i)
    );
    n2a_sync_ram #(.DATA_WIDTH(32), .DEPTH(MEM_WORDS)) u_mem (
        .clk_i(clk), .write_enable_i(mem_we), .address_i(addr_q[MEM_AW-1:0]),
        .write_data_i(word_next), .read_data_o(mem_rdata)
    );

    // The UART receiver pulses one byte per character time; a one-byte
    // holding register is enough because the engine drains it far faster.
    always_comb begin
        urx_valid_d = urx_valid_q;
        urx_hold_d = urx_hold_q;
        urx_overflow_d = urx_overflow_q;
        urx_framing_d = urx_framing_q || urx_framing_error;
        if (in_pop && (in_port == PORT_UART)) begin
            urx_valid_d = 1'b0;
        end
        if (urx_pulse) begin
            if (urx_valid_d) begin
                urx_overflow_d = 1'b1;
            end
            urx_valid_d = 1'b1;
            urx_hold_d = urx_byte;
        end
    end

    assign in_valid = (in_port == PORT_C2C) ? link_rx_valid : urx_valid_q;
    assign in_byte = (in_port == PORT_C2C) ? link_rx_byte : urx_hold_q;
    assign link_rx_ready = in_pop && (in_port == PORT_C2C);
    assign out_ready = (out_port == PORT_C2C) ? link_tx_ready : utx_ready;
    assign utx_valid = out_valid && (out_port == PORT_UART);
    assign link_tx_valid = out_valid && (out_port == PORT_C2C);

    assign op = cmd_q[1:0];
    always_comb begin
        unique case (op)
            OP_CR_WRITE:  {is_mem, is_write} = 2'b01;
            OP_CR_READ:   {is_mem, is_write} = 2'b00;
            OP_MEM_WRITE: {is_mem, is_write} = 2'b11;
            OP_MEM_READ:  {is_mem, is_write} = 2'b10;
            default:      {is_mem, is_write} = 2'b00;
        endcase
    end
    assign word_count = {2'b00, count_m1_q} + 10'd1;
    assign frame_bytes = {word_count[8:0], 2'b00};
    assign addr_end = {1'b0, addr_q} + {7'd0, word_count};
    assign space_words = is_mem ? 17'(MEM_WORDS) : 17'(CR_WORDS);
    assign word_next = {in_byte, word_q[31:8]};

    always_comb begin
        unique case (addr_q)
            CR_ID:        cr_rdata = {ID_MAGIC, 12'h000, NODE_ID};
            CR_SCRATCH0:  cr_rdata = scratch0_q;
            CR_SCRATCH1:  cr_rdata = scratch1_q;
            CR_LED:       cr_rdata = led_q;
            CR_STATUS:    cr_rdata = {28'd0, urx_framing_q, urx_overflow_q,
                                        peer_ready, link_up};
            CR_TX_BYTES:  cr_rdata = tx_bytes_q;
            CR_RX_BYTES:  cr_rdata = rx_bytes_q;
            CR_REQUESTS:  cr_rdata = requests_q;
            CR_MEM_WORDS: cr_rdata = 32'(MEM_WORDS);
            default:      cr_rdata = 32'd0;
        endcase
    end

    // Request engine. Frame: command, count-1, address low, address high,
    // then 4*count little-endian data bytes for writes. Response: status,
    // then 4*count data bytes for a successful read.
    always_comb begin
        state_d = state_q;
        src_d = src_q;
        cmd_d = cmd_q;
        count_m1_d = count_m1_q;
        addr_d = addr_q;
        bytes_left_d = bytes_left_q;
        word_d = word_q;
        status_d = status_q;
        hdr_index_d = hdr_index_q;
        scratch0_d = scratch0_q;
        scratch1_d = scratch1_q;
        led_d = led_q;
        requests_d = requests_q;

        in_port = src_q;
        in_pop = 1'b0;
        out_port = src_q;
        out_valid = 1'b0;
        out_byte = status_q;
        mem_we = 1'b0;

        unique case (state_q)
            E_IDLE: begin
                // The UART host has priority; the link carries requests only
                // on the far side of a hop.
                in_port = urx_valid_q ? PORT_UART : PORT_C2C;
                if (in_valid) begin
                    in_pop = 1'b1;
                    src_d = in_port;
                    cmd_d = in_byte;
                    state_d = E_COUNT;
                end
            end
            E_COUNT: begin
                if (in_valid) begin
                    in_pop = 1'b1;
                    count_m1_d = in_byte;
                    state_d = E_ADDR0;
                end
            end
            E_ADDR0: begin
                if (in_valid) begin
                    in_pop = 1'b1;
                    addr_d[7:0] = in_byte;
                    state_d = E_ADDR1;
                end
            end
            E_ADDR1: begin
                if (in_valid) begin
                    in_pop = 1'b1;
                    addr_d[15:8] = in_byte;
                    state_d = E_DECODE;
                end
            end
            E_DECODE: begin
                bytes_left_d = is_write ? frame_bytes : 11'd0;
                hdr_index_d = 2'd0;
                if (cmd_q[5:2] != 4'd0) begin
                    status_d = STATUS_BAD_CMD;
                    state_d = E_DRAIN;
                end else if (cmd_q[7:6] != 2'd0) begin
                    if ((src_q == PORT_UART) && link_up) begin
                        state_d = E_F_HDR;
                    end else begin
                        status_d = STATUS_NO_ROUTE;
                        state_d = E_DRAIN;
                    end
                end else if (addr_end > space_words) begin
                    status_d = STATUS_RANGE;
                    state_d = E_DRAIN;
                end else begin
                    status_d = STATUS_OK;
                    requests_d = requests_q + 1'b1;
                    if (is_write) begin
                        state_d = E_WRITE;
                    end else begin
                        bytes_left_d = frame_bytes;
                        state_d = E_RD_STATUS;
                    end
                end
            end
            E_DRAIN: begin
                // Consume the write data of a rejected frame so the next frame
                // starts on a frame boundary, then report the status.
                if (bytes_left_q == 11'd0) begin
                    state_d = E_RESP;
                end else if (in_valid) begin
                    in_pop = 1'b1;
                    bytes_left_d = bytes_left_q - 1'b1;
                end
            end
            E_RESP: begin
                out_valid = 1'b1;
                out_byte = status_q;
                if (out_ready) begin
                    state_d = E_IDLE;
                end
            end
            E_WRITE: begin
                if (bytes_left_q == 11'd0) begin
                    state_d = E_RESP;
                end else if (in_valid) begin
                    in_pop = 1'b1;
                    word_d = word_next;
                    bytes_left_d = bytes_left_q - 1'b1;
                    if (bytes_left_q[1:0] == 2'd1) begin
                        addr_d = addr_q + 1'b1;
                        if (is_mem) begin
                            mem_we = 1'b1;
                        end else begin
                            unique case (addr_q)
                                CR_SCRATCH0: scratch0_d = word_next;
                                CR_SCRATCH1: scratch1_d = word_next;
                                CR_LED:      led_d = word_next;
                                default: ;
                            endcase
                        end
                    end
                end
            end
            E_RD_STATUS: begin
                out_valid = 1'b1;
                out_byte = STATUS_OK;
                if (out_ready) begin
                    state_d = E_RD_ISSUE;
                end
            end
            E_RD_ISSUE: begin
                // The memory registers mem[addr_q] on this edge.
                state_d = E_RD_LATCH;
            end
            E_RD_LATCH: begin
                word_d = is_mem ? mem_rdata : cr_rdata;
                state_d = E_RD_SEND;
            end
            E_RD_SEND: begin
                out_valid = 1'b1;
                out_byte = word_q[7:0];
                if (out_ready) begin
                    word_d = {8'h00, word_q[31:8]};
                    bytes_left_d = bytes_left_q - 1'b1;
                    if (bytes_left_q == 11'd1) begin
                        state_d = E_IDLE;
                    end else if (bytes_left_q[1:0] == 2'd1) begin
                        addr_d = addr_q + 1'b1;
                        state_d = E_RD_ISSUE;
                    end
                end
            end
            E_F_HDR: begin
                out_port = PORT_C2C;
                unique case (hdr_index_q)
                    2'd0: out_byte = {cmd_q[7:6] - 2'd1, cmd_q[5:0]};
                    2'd1: out_byte = count_m1_q;
                    2'd2: out_byte = addr_q[7:0];
                    default: out_byte = addr_q[15:8];
                endcase
                if (!link_up) begin
                    status_d = STATUS_NO_ROUTE;
                    state_d = E_DRAIN;
                end else begin
                    out_valid = 1'b1;
                    if (out_ready) begin
                        hdr_index_d = hdr_index_q + 1'b1;
                        if (hdr_index_q == 2'd3) begin
                            state_d = (bytes_left_q == 11'd0) ? E_F_STATUS
                                                               : E_F_DATA;
                        end
                    end
                end
            end
            E_F_DATA: begin
                out_port = PORT_C2C;
                out_byte = in_byte;
                if (!link_up) begin
                    status_d = STATUS_NO_ROUTE;
                    state_d = E_DRAIN;
                end else if (bytes_left_q == 11'd0) begin
                    state_d = E_F_STATUS;
                end else begin
                    out_valid = in_valid;
                    if (in_valid && out_ready) begin
                        in_pop = 1'b1;
                        bytes_left_d = bytes_left_q - 1'b1;
                    end
                end
            end
            E_F_STATUS: begin
                in_port = PORT_C2C;
                out_byte = in_byte;
                if (!link_up) begin
                    status_d = STATUS_NO_ROUTE;
                    state_d = E_RESP;
                end else begin
                    out_valid = in_valid;
                    if (in_valid && out_ready) begin
                        in_pop = 1'b1;
                        if ((in_byte == STATUS_OK) && !is_write) begin
                            bytes_left_d = frame_bytes;
                            state_d = E_F_RDATA;
                        end else begin
                            state_d = E_IDLE;
                        end
                    end
                end
            end
            E_F_RDATA: begin
                in_port = PORT_C2C;
                out_byte = in_byte;
                if (!link_up) begin
                    // Part of the data already reached the host; it detects
                    // the short response by its own timeout.
                    state_d = E_IDLE;
                end else begin
                    out_valid = in_valid;
                    if (in_valid && out_ready) begin
                        in_pop = 1'b1;
                        bytes_left_d = bytes_left_q - 1'b1;
                        if (bytes_left_q == 11'd1) begin
                            state_d = E_IDLE;
                        end
                    end
                end
            end
            default: state_d = E_IDLE;
        endcase

        // A frame that stops making progress (a host that sent a partial
        // frame, or a silent peer) returns the engine to idle.
        progress = in_pop || (out_valid && out_ready);
        if (state_q == E_IDLE || progress) begin
            timer_d = '0;
        end else if (timer_q == TIMER_LAST) begin
            timer_d = '0;
            state_d = E_IDLE;
        end else begin
            timer_d = timer_q + 1'b1;
        end

        // A request that arrived over the link dies with the link: its
        // requester has reset or gone, and the bytes it would still send or
        // expect must never resume as a new frame after the link recovers.
        if ((state_q != E_IDLE) && (src_q == PORT_C2C) && !link_up) begin
            state_d = E_IDLE;
        end
    end

    always_comb begin
        tx_bytes_d = tx_bytes_q + {31'd0, link_tx_valid && link_tx_ready};
        rx_bytes_d = rx_bytes_q + {31'd0, link_rx_valid && link_rx_ready};
    end

    assign led_o = led_q;
    assign link_up_o = link_up;

    `N2A_DFF_RST_VAL(urx_valid_q, urx_valid_d, clk, rst, 1'b0)
    `N2A_DFF_RST_VAL(urx_hold_q, urx_hold_d, clk, rst, 8'h00)
    `N2A_DFF_RST_VAL(urx_overflow_q, urx_overflow_d, clk, rst, 1'b0)
    `N2A_DFF_RST_VAL(urx_framing_q, urx_framing_d, clk, rst, 1'b0)
    `N2A_DFF_RST_VAL(state_q, state_d, clk, rst, E_IDLE)
    `N2A_DFF_RST_VAL(src_q, src_d, clk, rst, PORT_UART)
    `N2A_DFF_RST_VAL(cmd_q, cmd_d, clk, rst, 8'h00)
    `N2A_DFF_RST_VAL(count_m1_q, count_m1_d, clk, rst, 8'h00)
    `N2A_DFF_RST_VAL(addr_q, addr_d, clk, rst, 16'h0000)
    `N2A_DFF_RST_VAL(bytes_left_q, bytes_left_d, clk, rst, 11'd0)
    `N2A_DFF_RST_VAL(word_q, word_d, clk, rst, 32'd0)
    `N2A_DFF_RST_VAL(status_q, status_d, clk, rst, STATUS_OK)
    `N2A_DFF_RST_VAL(hdr_index_q, hdr_index_d, clk, rst, 2'd0)
    `N2A_DFF_RST_VAL(timer_q, timer_d, clk, rst, '0)
    `N2A_DFF_RST_VAL(scratch0_q, scratch0_d, clk, rst, 32'd0)
    `N2A_DFF_RST_VAL(scratch1_q, scratch1_d, clk, rst, 32'd0)
    `N2A_DFF_RST_VAL(led_q, led_d, clk, rst, 32'd0)
    `N2A_DFF_RST_VAL(tx_bytes_q, tx_bytes_d, clk, rst, 32'd0)
    `N2A_DFF_RST_VAL(rx_bytes_q, rx_bytes_d, clk, rst, 32'd0)
    `N2A_DFF_RST_VAL(requests_q, requests_d, clk, rst, 32'd0)

    `N2A_ASSERT_CLOCKED_FATAL_WHEN(clk, rst, in_pop, in_valid,
        "n2p_c2c_node popped an empty input port")
endmodule
/* verilator lint_on SYNCASYNCNET */
