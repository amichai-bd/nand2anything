`include "src/common/rtl/macros.vh"
// nand2linux boot ROM (MAS_n2l_soc.md "Boot ROM")
//----------------------------------------------------------
// 1. Hold the UART loader stub (src/sw/firmware/boot_loader.c, built by the
//    builder into n2l_boot_rom.hex) in FPGA block RAM at the reset vector:
//    the bootrom window of cfg/memory_map.yaml, the first
//    N2L_BOOTROM_SIZE_BYTES of the RAM window, reserved in the device tree
//    so Linux never allocates it.
// 2. Answer the three line-read channels of the caches (fetch, data, fill)
//    for lines inside the window on the n2l_ram contract: a one-cycle
//    request pulse, the response on late/late_line two cycles later; one
//    read port served in the order data > fill > fetch (one pending request
//    per channel, MAS_cache.md).
// 3. Writes to the window are not the ROM's business: they reach the RAM
//    backend unchanged (the SDRAM under the overlay holds garbage nobody
//    reads).
//----------------------------------------------------------
// The storage is the common synchronous ROM contract (n2a_rom): the image
// named by BOOT_ROM_HEX_NAME is the Verilog hex n2l_boot_rom.hex for
// simulation and inference (one line per 128-bit row, little endian: word w
// of the line is bits [32w +: 32]); the Quartus staging step selects the
// staged vendor image through this same parameter at the board top. With
// PLUSARG_INIT a simulation instead reads the image named by
// +BOOT_ROM_HEX=<path>, and a missing plusarg is fatal at time zero with the
// common ROM's diagnostic (owned by n2a_rom_portable.sv, generate label
// g_init_plusarg). No `string` type appears here: Quartus rejects string
// variables and string parameters as aggregates (synthesis finding).
//----------------------------------------------------------


module n2l_boot_rom #(
    parameter int    SIZE_BYTES   = n2l_pkg::N2L_BOOTROM_SIZE_BYTES,
    // 1: a simulation reads the image named by +BOOT_ROM_HEX=<path>;
    // 0: the fixed image BOOT_ROM_HEX_NAME is read
    parameter bit    PLUSARG_INIT = 1'b1,
    parameter bit    BOOT_RECORD_ENABLE = 1'b0,
    parameter bit    BENCH_RECORD_ENABLE = 1'b0,
    // Untyped image name (packed constant for Quartus Standard), forwarded
    // from the SoC and the board top; the default is the builder-generated hex
    parameter        BOOT_ROM_HEX_NAME = "n2l_boot_rom.hex"
)
(
    input  logic                            clk,
    input  logic                            rst,
    input  logic                            boot_record_valid,
    input  logic                            bench_record_valid,
    input  logic [31:0]                     boot_record_generation,
    input  logic [31:0]                     boot_record_entry,
    input  logic [31:0]                     boot_record_dtb,

    // The caches' line-read channels (every request, the ROM filters its own)
    input  n2l_pkg::t_mem_line_req           fetch_line_req,
    input  n2l_pkg::t_mem_line_req           data_line_req,
    input  n2l_pkg::t_mem_line_req           fill_line_req,

    // A request this cycle is inside the ROM window (the SoC keeps it off the RAM)
    output logic                            fetch_hit,
    output logic                            data_hit,
    output logic                            fill_hit,

    // Registered responses
    output logic                            fetch_late,
    output logic [n2l_pkg::CACHE_LINE_W-1:0] fetch_late_line,
    output logic                            data_late,
    output logic [n2l_pkg::CACHE_LINE_W-1:0] data_late_line,
    output logic                            fill_late,
    output logic [n2l_pkg::CACHE_LINE_W-1:0] fill_late_line
);

    localparam int DEPTH = SIZE_BYTES / n2l_pkg::CACHE_LINE_BYTES;
    localparam int IDX_W = $clog2(DEPTH);
    // The window's first line address (address >> 4)
    localparam logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] BASE_LINE =
        n2l_pkg::N2L_BOOTROM_BASE_ADDR[n2l_pkg::RV_ADDR_W-1:n2l_pkg::CACHE_LINE_OFFSET_W];

    // One captured request per channel
    logic             fetch_slot_valid_Q1H;
    logic             data_slot_valid_Q1H;
    logic             fill_slot_valid_Q1H;
    logic [IDX_W-1:0] fetch_slot_idx_Q1H;
    logic [IDX_W-1:0] data_slot_idx_Q1H;
    logic [IDX_W-1:0] fill_slot_idx_Q1H;
    logic             pick_data;
    logic             pick_fill;
    logic             pick_fetch;
    logic [IDX_W-1:0] pick_idx;
    logic [2:0]       owner_Q2H;
    logic [n2l_pkg::CACHE_LINE_W-1:0] line_Q2H;
    logic [n2l_pkg::CACHE_LINE_W-1:0] rom_line_Q2H;
    localparam logic [31:0] BOOT_RECORD_MAGIC = 32'h3244_324e;
    localparam logic [31:0] BOOT_RECORD_PENDING = 32'h3144_324e;

    //----------------------------------------------------------
    // Window decode
    //----------------------------------------------------------

    assign fetch_hit = fetch_line_req.valid && n2l_pkg::boot_rom_line_in_window(fetch_line_req.line_addr, BASE_LINE, n2l_pkg::CACHE_LINE_ADDR_W'(DEPTH));
    assign data_hit  = data_line_req.valid  && n2l_pkg::boot_rom_line_in_window(data_line_req.line_addr, BASE_LINE, n2l_pkg::CACHE_LINE_ADDR_W'(DEPTH));
    assign fill_hit  = fill_line_req.valid  && n2l_pkg::boot_rom_line_in_window(fill_line_req.line_addr, BASE_LINE, n2l_pkg::CACHE_LINE_ADDR_W'(DEPTH));

    //----------------------------------------------------------
    // Slots and the single read port: data > fill > fetch
    //----------------------------------------------------------

    assign pick_data  = data_slot_valid_Q1H;
    assign pick_fill  = fill_slot_valid_Q1H && !pick_data;
    assign pick_fetch = fetch_slot_valid_Q1H && !pick_data && !pick_fill;
    // Mux for the row read this cycle
    assign pick_idx   = pick_data ? data_slot_idx_Q1H :
                        pick_fill ? fill_slot_idx_Q1H :
                                    fetch_slot_idx_Q1H;
    generate
        if (BOOT_RECORD_ENABLE || BENCH_RECORD_ENABLE) begin : gen_record_line
            logic record_pick_Q2H;
            logic [n2l_pkg::CACHE_LINE_W-1:0] record_line_Q2H;
            logic stub_pick_Q2H;
            logic [1:0] stub_row_Q2H;
            logic [n2l_pkg::CACHE_LINE_W-1:0] stub_line;
            logic record_pick_Q2H_next;
            assign record_pick_Q2H_next = pick_idx == IDX_W'(DEPTH - 1);
            `N2A_DFF_RST(record_pick_Q2H, record_pick_Q2H_next, clk, rst)
            logic stub_pick_Q2H_next;
            assign stub_pick_Q2H_next = pick_idx < IDX_W'(4);
            `N2A_DFF_RST(stub_pick_Q2H, stub_pick_Q2H_next, clk, rst)
            logic [1:0] stub_row_Q2H_next;
            assign stub_row_Q2H_next = pick_idx[1:0];
            `N2A_DFF_RST(stub_row_Q2H, stub_row_Q2H_next, clk, rst)
            // Generated from sw/firmware/boot_dma_start.S at 0x80000000.
            // The four lines are a checked machine-mode jump stub; all other
            // ROM rows retain the base ROM image but are unreachable from it.
            always_comb begin
                case (stub_row_Q2H)
                    2'd0: stub_line = (BENCH_RECORD_ENABLE && bench_record_valid) ?
                        128'h314233b70002a303ff028293800012b7 :
                        128'h324433b70002a303ff028293800012b7;
                    2'd1: stub_line = 128'h00030e630042a3030273126324e38393;
                    2'd2: stub_line = 128'h0000100f0ff0000f00c2a5830082a303;
                    default: stub_line = 128'h000000000000006f00030067f1402573;
                endcase
            end
            logic [n2l_pkg::CACHE_LINE_W-1:0] record_line_Q2H_next;
            assign record_line_Q2H_next = (BENCH_RECORD_ENABLE && bench_record_valid) ?
                {32'h83ff_0000, 32'h8020_0000, 32'd1, 32'h3142_324e} :
                {boot_record_dtb, boot_record_entry,
                boot_record_generation,
                boot_record_valid ? BOOT_RECORD_MAGIC : BOOT_RECORD_PENDING};
            `N2A_DFF_RST(record_line_Q2H, record_line_Q2H_next, clk, rst)
            assign line_Q2H = !(BOOT_RECORD_ENABLE || bench_record_valid) ? rom_line_Q2H :
                             record_pick_Q2H ? record_line_Q2H :
                             stub_pick_Q2H ? stub_line : rom_line_Q2H;
        end else begin : gen_no_record_line
            logic unused_boot_record;
            assign unused_boot_record = ^{bench_record_valid, boot_record_valid, boot_record_generation,
                boot_record_entry, boot_record_dtb};
            assign line_Q2H = rom_line_Q2H;
        end
    endgenerate

    logic fetch_slot_valid_Q1H_next;
    assign fetch_slot_valid_Q1H_next = (fetch_slot_valid_Q1H && !pick_fetch) || fetch_hit;
    `N2A_DFF_RST(fetch_slot_valid_Q1H, fetch_slot_valid_Q1H_next, clk, rst)
    logic data_slot_valid_Q1H_next;
    assign data_slot_valid_Q1H_next = (data_slot_valid_Q1H  && !pick_data)  || data_hit;
    `N2A_DFF_RST(data_slot_valid_Q1H, data_slot_valid_Q1H_next, clk, rst)
    logic fill_slot_valid_Q1H_next;
    assign fill_slot_valid_Q1H_next = (fill_slot_valid_Q1H  && !pick_fill)  || fill_hit;
    `N2A_DFF_RST(fill_slot_valid_Q1H, fill_slot_valid_Q1H_next, clk, rst)
    logic [IDX_W-1:0] fetch_slot_idx_Q1H_next;
    assign fetch_slot_idx_Q1H_next = IDX_W'(fetch_line_req.line_addr - BASE_LINE);
    `N2A_DFF_RST_EN(fetch_slot_idx_Q1H, fetch_slot_idx_Q1H_next, clk, fetch_hit, rst, '0)
    logic [IDX_W-1:0] data_slot_idx_Q1H_next;
    assign data_slot_idx_Q1H_next = IDX_W'(data_line_req.line_addr  - BASE_LINE);
    `N2A_DFF_RST_EN(data_slot_idx_Q1H, data_slot_idx_Q1H_next, clk, data_hit, rst, '0)
    logic [IDX_W-1:0] fill_slot_idx_Q1H_next;
    assign fill_slot_idx_Q1H_next = IDX_W'(fill_line_req.line_addr  - BASE_LINE);
    `N2A_DFF_RST_EN(fill_slot_idx_Q1H, fill_slot_idx_Q1H_next, clk, fill_hit, rst, '0)

    // The channel served this cycle answers next cycle
    logic [2:0] owner_Q2H_next;
    assign owner_Q2H_next = {pick_fill, pick_data, pick_fetch};
    `N2A_DFF_RST(owner_Q2H, owner_Q2H_next, clk, rst)

    // Synchronous single-port ROM read on the common ROM contract: one edge
    // from the Q1H-registered pick index, so the served channel answers next
    // cycle alongside owner_Q2H. The image selector is either the fixed
    // BOOT_ROM_HEX_NAME or, under PLUSARG_INIT, the +BOOT_ROM_HEX plusarg;
    // the common ROM owns both loads and the missing-plusarg diagnostic.
    n2a_rom #(
        .DATA_WIDTH         (n2l_pkg::CACHE_LINE_W),
        .DEPTH              (DEPTH),
        .INIT_FILE          (BOOT_ROM_HEX_NAME),
        .INIT_PLUSARG_FORMAT(PLUSARG_INIT ? "BOOT_ROM_HEX=%s" : "")
    ) u_rom (
        .clk_i      (clk),
        .address_i  (pick_idx),
        .read_data_o(rom_line_Q2H)
    );

    assign fetch_late      = owner_Q2H[0];
    assign data_late       = owner_Q2H[1];
    assign fill_late       = owner_Q2H[2];
    assign fetch_late_line = line_Q2H;
    assign data_late_line  = line_Q2H;
    assign fill_late_line  = line_Q2H;

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    // A channel never re-requests while its slot is pending (MAS_cache.md)
    `N2A_ASSERT_ERROR_NEVER(boot_rom_fetch_req_while_pending, clk, rst, fetch_hit && fetch_slot_valid_Q1H)
    `N2A_ASSERT_ERROR_NEVER(boot_rom_data_req_while_pending,  clk, rst, data_hit  && data_slot_valid_Q1H)
    `N2A_ASSERT_ERROR_NEVER(boot_rom_fill_req_while_pending,  clk, rst, fill_hit  && fill_slot_valid_Q1H)
    `N2A_ASSERT_ERROR(boot_rom_one_owner, clk, rst, $onehot0(owner_Q2H))
    `N2A_ASSERT_ERROR_KNOWN(boot_rom_hits_known, clk, rst, {fetch_hit, data_hit, fill_hit})

endmodule
