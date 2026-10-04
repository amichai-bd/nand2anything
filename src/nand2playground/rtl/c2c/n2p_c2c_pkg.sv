// Frame and control-register constants of the c2c chip-to-chip experiment,
// owned by wiki/src/nand2playground/c2c/HAS.md.
package n2p_c2c_pkg;
    // Command byte: [7:6] hops, [5:2] reserved (zero), [1:0] operation.
    localparam logic [1:0] OP_CR_WRITE  = 2'd0;
    localparam logic [1:0] OP_CR_READ   = 2'd1;
    localparam logic [1:0] OP_MEM_WRITE = 2'd2;
    localparam logic [1:0] OP_MEM_READ  = 2'd3;

    // Response status byte, the first byte of every response.
    localparam logic [7:0] STATUS_OK       = 8'h4b;  // 'K'
    localparam logic [7:0] STATUS_BAD_CMD  = 8'h43;  // 'C'
    localparam logic [7:0] STATUS_RANGE    = 8'h52;  // 'R'
    localparam logic [7:0] STATUS_NO_ROUTE = 8'h4e;  // 'N'

    // Control-register word addresses.
    localparam int unsigned CR_WORDS = 16;
    localparam logic [15:0] CR_ID        = 16'd0;
    localparam logic [15:0] CR_SCRATCH0  = 16'd1;
    localparam logic [15:0] CR_SCRATCH1  = 16'd2;
    localparam logic [15:0] CR_LED       = 16'd3;
    localparam logic [15:0] CR_STATUS    = 16'd4;
    localparam logic [15:0] CR_TX_BYTES  = 16'd5;
    localparam logic [15:0] CR_RX_BYTES  = 16'd6;
    localparam logic [15:0] CR_REQUESTS  = 16'd7;
    localparam logic [15:0] CR_MEM_WORDS = 16'd8;

    localparam logic [15:0] ID_MAGIC = 16'hc2c0;
endpackage
