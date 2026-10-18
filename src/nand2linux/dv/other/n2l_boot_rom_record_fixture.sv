// Exercise the production boot ROM's read-only DMA handoff record through
// its public data-line port. The ordinary image remains the tracked fixture.
module n2l_boot_rom_record_fixture (
    input  logic         clk,
    input  logic         rst,
    input  logic         record_valid,
    input  logic [31:0]  record_generation,
    input  logic [31:0]  record_entry,
    input  logic [31:0]  record_dtb,
    input  logic         data_valid,
    input  logic [27:0]  data_line_addr,
    output logic         data_hit,
    output logic         data_late,
    output logic [127:0] data_late_line
);
    n2l_pkg::t_mem_line_req data_line_req;
    logic unused_fetch_hit, unused_fill_hit;
    logic unused_fetch_late, unused_fill_late;
    logic [127:0] unused_fetch_line, unused_fill_line;
    assign data_line_req = '{valid: data_valid, line_addr: data_line_addr};

    n2l_boot_rom #(
        .PLUSARG_INIT(1'b0),
        .BOOT_RECORD_ENABLE(1'b1),
        .BOOT_ROM_HEX_NAME("n2l_boot_rom_fixture.hex")
    ) dut (
        .clk(clk), .rst(rst),
        .bench_record_valid(1'b0),
        .boot_record_valid(record_valid),
        .boot_record_generation(record_generation),
        .boot_record_entry(record_entry),
        .boot_record_dtb(record_dtb),
        .fetch_line_req('0), .data_line_req(data_line_req),
        .fill_line_req('0),
        .fetch_hit(unused_fetch_hit), .data_hit(data_hit),
        .fill_hit(unused_fill_hit),
        .fetch_late(unused_fetch_late), .fetch_late_line(unused_fetch_line),
        .data_late(data_late), .data_late_line(data_late_line),
        .fill_late(unused_fill_late), .fill_late_line(unused_fill_line)
    );
endmodule
