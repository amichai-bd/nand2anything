// Public-port composition fixture for the cached boot ROM: the production
// n2l_boot_rom (three request channels, data > fill > fetch priority,
// window filtering, two-cycle response) over the common ROM with a fixed
// image. The packed request structs are unpacked into plain ports so the
// cocotb oracle drives valid/line address per channel. PLUSARG_INIT is 0 and
// BOOT_ROM_HEX_NAME is a bare file name: the target's `runtime_inputs` entry
// stages the tracked 256 x 128 fixture image into the simulator directory.
module n2l_boot_rom_fixture (
    input  logic         clk,
    input  logic         rst,
    input  logic         fetch_valid,
    input  logic [27:0]  fetch_line_addr,
    input  logic         data_valid,
    input  logic [27:0]  data_line_addr,
    input  logic         fill_valid,
    input  logic [27:0]  fill_line_addr,
    output logic         fetch_hit,
    output logic         data_hit,
    output logic         fill_hit,
    output logic         fetch_late,
    output logic [127:0] fetch_late_line,
    output logic         data_late,
    output logic [127:0] data_late_line,
    output logic         fill_late,
    output logic [127:0] fill_late_line
);
    n2l_pkg::t_mem_line_req fetch_line_req;
    n2l_pkg::t_mem_line_req data_line_req;
    n2l_pkg::t_mem_line_req fill_line_req;

    always_comb begin
        fetch_line_req = '{valid: fetch_valid, line_addr: fetch_line_addr};
        data_line_req  = '{valid: data_valid,  line_addr: data_line_addr};
        fill_line_req  = '{valid: fill_valid,  line_addr: fill_line_addr};
    end

    n2l_boot_rom #(
        .PLUSARG_INIT      (1'b0),
        .BOOT_ROM_HEX_NAME ("n2l_boot_rom_fixture.hex")
    ) dut (
        .clk             (clk),
        .rst             (rst),
        .bench_record_valid(1'b0),
        .boot_record_valid(1'b0),
        .boot_record_generation('0),
        .boot_record_entry('0),
        .boot_record_dtb('0),
        .fetch_line_req  (fetch_line_req),
        .data_line_req   (data_line_req),
        .fill_line_req   (fill_line_req),
        .fetch_hit       (fetch_hit),
        .data_hit        (data_hit),
        .fill_hit        (fill_hit),
        .fetch_late      (fetch_late),
        .fetch_late_line (fetch_late_line),
        .data_late       (data_late),
        .data_late_line  (data_late_line),
        .fill_late       (fill_late),
        .fill_late_line  (fill_late_line)
    );
endmodule
