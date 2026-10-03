`include "src/common/rtl/macros.vh"

// Hack UART debug bridge: host peek/poke/block read of the data space over
// UART.
//
// Byte protocol (8-N-1, 16-bit fields big-endian):
//   'R' addr_hi addr_lo                   -> data_hi data_lo
//   'W' addr_hi addr_lo data_hi data_lo   -> 'K'
//   'B' addr_hi addr_lo count_hi count_lo -> count words, data_hi data_lo each
// The address field carries a 15-bit word address; its bit 15 is ignored.
// A block read advances the address by one word per response, wrapping at
// the end of the data space; a count of zero reads nothing and answers
// nothing. Any byte other than 'R', 'W' or 'B' while waiting for a command
// is ignored. A command whose next byte does not arrive within
// IDLE_LIMIT_BITS bit periods is dropped and the bridge waits for a new
// command, so a host resynchronises by pausing longer than that and sending
// a complete command.
//
// Each access requests a CPU stall (stall_o), lands on the data port in the
// first cycle the computer reports stalled_i, drops the stall and then sends
// its response through the shared transmitter valid/ready pair. The CPU
// loses exactly one phase-0 cycle per word accessed; a block read stalls it
// once per word, between the words' transmissions.
module hack_uart_bridge #(
    parameter int unsigned CLKS_PER_BIT = 217,
    parameter int unsigned IDLE_LIMIT_BITS = 32
) (
    input  logic        clk_i,
    input  logic        rst_i,
    input  logic        uart_rx_i,
    output logic        stall_o,
    input  logic        stalled_i,
    output logic        write_o,
    output logic [14:0] address_o,
    output logic [15:0] write_data_o,
    input  logic [15:0] read_data_i,
    output logic        tx_valid_o,
    output logic [7:0]  tx_byte_o,
    input  logic        tx_ready_i
);
    localparam logic [7:0] CMD_READ = 8'h52;   // 'R'
    localparam logic [7:0] CMD_WRITE = 8'h57;  // 'W'
    localparam logic [7:0] CMD_BLOCK = 8'h42;  // 'B'
    localparam logic [7:0] ACK_WRITE = 8'h4B;  // 'K'

    // Idle clocks allowed between the bytes of one command.
    localparam int unsigned IDLE_LIMIT_CLKS = IDLE_LIMIT_BITS * CLKS_PER_BIT;
    localparam int unsigned IDLE_WIDTH = $clog2(IDLE_LIMIT_CLKS);
    localparam logic [IDLE_WIDTH-1:0] IDLE_LAST = IDLE_WIDTH'(IDLE_LIMIT_CLKS - 1);

    `N2A_ASSERT_PARAM(g_idle_limit, IDLE_LIMIT_BITS >= 11 && CLKS_PER_BIT >= 2,
        "hack_uart_bridge idle limit must exceed one UART frame")

    typedef enum logic [3:0] {
        IDLE,     // waiting for 'R', 'W' or 'B'
        ADDR_HI,
        ADDR_LO,
        DATA_HI,  // 'W' data or 'B' count
        DATA_LO,  // 'W' data or 'B' count
        ACCESS,   // stall requested; the access lands once stalled
        CAPTURE,  // read only: the read word is on read_data_i
        SEND_HI,  // data_hi, or 'K' for a write
        SEND_LO   // data_lo; a block then returns to ACCESS for the next word
    } state_t;

    // Whole bridge state: one struct register, one owner.
    typedef struct packed {
        state_t                state;
        logic                  is_write;
        logic                  is_block;
        logic [14:0]           address;
        logic [15:0]           word;   // write data, then the read word
        logic [15:0]           count;  // block words still to send
        logic [IDLE_WIDTH-1:0] idle;   // clocks since the last command byte
    } bridge_t;

    localparam bridge_t BRIDGE_RESET = '{
        state: IDLE,
        is_write: 1'b0,
        is_block: 1'b0,
        address: '0,
        word: '0,
        count: '0,
        idle: '0
    };

    bridge_t    bridge_q;
    bridge_t    bridge_d;
    logic [7:0] rx_byte;
    logic       rx_valid;
    logic       collecting;
    logic       idle_expired;

    // The common receiver resets asynchronously; rst_i is a synchronous
    // system reset, so its release is already aligned to clk_i. Busy and
    // framing errors are not consumed: a corrupt byte is simply not a byte.
    /* verilator lint_off PINCONNECTEMPTY */
    n2a_uart_rx #(
        .CLKS_PER_BIT(CLKS_PER_BIT)
    ) u_uart_rx (
        .clk_i          (clk_i),
        .reset_i        (rst_i),
        .rx_i           (uart_rx_i),
        .byte_o         (rx_byte),
        .byte_valid_o   (rx_valid),
        .busy_o         (),
        .framing_error_o()
    );
    /* verilator lint_on PINCONNECTEMPTY */

    // While collecting a command's remaining bytes, count the clocks since
    // the last byte; reaching the limit abandons the command.
    assign collecting = bridge_q.state == ADDR_HI || bridge_q.state == ADDR_LO ||
                        bridge_q.state == DATA_HI || bridge_q.state == DATA_LO;
    assign idle_expired = collecting && bridge_q.idle == IDLE_LAST;

    always_comb begin
        bridge_d = bridge_q;
        bridge_d.idle = (collecting && !rx_valid) ? bridge_q.idle + 1'b1 : '0;
        unique case (bridge_q.state)
            IDLE: begin
                if (rx_valid && (rx_byte == CMD_READ || rx_byte == CMD_WRITE ||
                                 rx_byte == CMD_BLOCK)) begin
                    bridge_d.is_write = rx_byte == CMD_WRITE;
                    bridge_d.is_block = rx_byte == CMD_BLOCK;
                    bridge_d.state = ADDR_HI;
                end
            end
            ADDR_HI: begin
                if (rx_valid) begin
                    bridge_d.address[14:8] = rx_byte[6:0];
                    bridge_d.state = ADDR_LO;
                end
            end
            ADDR_LO: begin
                if (rx_valid) begin
                    bridge_d.address[7:0] = rx_byte;
                    bridge_d.state = (bridge_q.is_write || bridge_q.is_block) ? DATA_HI : ACCESS;
                end
            end
            // The two bytes after the address are the poke data or the block
            // count; a zero count completes without an access or a response.
            DATA_HI: begin
                if (rx_valid) begin
                    if (bridge_q.is_block) begin
                        bridge_d.count[15:8] = rx_byte;
                    end else begin
                        bridge_d.word[15:8] = rx_byte;
                    end
                    bridge_d.state = DATA_LO;
                end
            end
            DATA_LO: begin
                if (rx_valid) begin
                    if (bridge_q.is_block) begin
                        bridge_d.count[7:0] = rx_byte;
                        bridge_d.state = (bridge_q.count[15:8] == 8'h00 && rx_byte == 8'h00) ? IDLE : ACCESS;
                    end else begin
                        bridge_d.word[7:0] = rx_byte;
                        bridge_d.state = ACCESS;
                    end
                end
            end
            // A poke offers its 'K' in the cycle after the write lands, the
            // same cycle a poked UART_TX byte becomes pending, so the
            // acknowledge still goes first.
            ACCESS: begin
                if (stalled_i) begin
                    bridge_d.state = bridge_q.is_write ? SEND_HI : CAPTURE;
                end
            end
            CAPTURE: begin
                bridge_d.word = read_data_i;
                bridge_d.state = SEND_HI;
            end
            SEND_HI: begin
                if (tx_ready_i) begin
                    bridge_d.state = bridge_q.is_write ? IDLE : SEND_LO;
                end
            end
            // After a block word's low byte is accepted the next word is
            // fetched while that byte is still on the line, so the block's
            // bytes are consecutive and a pending CPU print waits for all of
            // them.
            SEND_LO: begin
                if (tx_ready_i) begin
                    if (bridge_q.is_block && bridge_q.count != 16'd1) begin
                        bridge_d.address = bridge_q.address + 1'b1;
                        bridge_d.count = bridge_q.count - 1'b1;
                        bridge_d.state = ACCESS;
                    end else begin
                        bridge_d.state = IDLE;
                    end
                end
            end
            default: begin
                bridge_d.state = IDLE;
            end
        endcase
        if (idle_expired) begin
            bridge_d.state = IDLE;
            bridge_d.idle = '0;
        end
    end

    `N2A_DFF_RST_VAL(bridge_q, bridge_d, clk_i, rst_i, BRIDGE_RESET)

    // The stall is held only until the access lands; the read word is valid
    // on the following cycle whichever requester then owns the data port.
    // Reset is synchronous, so the state still reads ACCESS during the reset
    // cycle itself: the write is gated so reset never lands a poke.
    assign stall_o = bridge_q.state == ACCESS;
    assign write_o = bridge_q.state == ACCESS && stalled_i && bridge_q.is_write && !rst_i;
    assign address_o = bridge_q.address;
    assign write_data_o = bridge_q.word;

    assign tx_valid_o = bridge_q.state == SEND_HI || bridge_q.state == SEND_LO;
    always_comb begin
        tx_byte_o = bridge_q.word[7:0];
        if (bridge_q.state == SEND_HI) begin
            tx_byte_o = bridge_q.is_write ? ACK_WRITE : bridge_q.word[15:8];
        end
    end

    `N2A_ASSERT_NEVER(write_without_stall, clk_i, rst_i, write_o && !stalled_i)
    `N2A_ASSERT_NO_RESET(write_in_reset, clk_i, !(rst_i && write_o))
    `N2A_ASSERT_KNOWN(stalled_known, clk_i, rst_i, stalled_i)
    `N2A_ASSERT_ERROR_STABLE_WHEN(tx_byte_held, clk_i, rst_i,
        tx_valid_o && !tx_ready_i, tx_byte_o)
endmodule
