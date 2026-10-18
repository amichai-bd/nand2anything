// Positive plusarg-selected image vector for the cached boot ROM (native,
// self-checking). The ROM is built with PLUSARG_INIT = 1, so the common ROM
// loads the image named by +BOOT_ROM_HEX=<path>, which the supervising runner
// passes on the simulator command line via the registry's native_plusargs.
// Missing-plusarg rejection is covered separately at common level.
// With the tracked fixture image
// src/nand2linux/dv/other/rom_images/n2l_boot_rom_fixture.hex the
// first and last rows must read back through the fetch channel; the expected
// row constants below are pinned to that image by a source test. Timing: a
// request driven before edge E1 is captured at E1 and answered after E2
// (fetch_late high for that one cycle). The data/fill channels stay idle;
// their hit/late outputs are checked low and their line outputs are only
// reported (a line output carries no defined value while its late is low).
module n2l_boot_rom_plusarg_fixture;
    localparam logic [27:0] BASE_LINE = 28'h800_0000;
    localparam int DEPTH = 256;
    localparam logic [127:0] ROW_FIRST = 128'h984860e51b7193b78d97a253e275b398;
    localparam logic [127:0] ROW_LAST  = 128'h7c7c980923bed23537c1deeff493bed1;

    logic clk;
    logic rst;
    n2l_pkg::t_mem_line_req fetch_line_req;
    n2l_pkg::t_mem_line_req idle_req;
    logic fetch_hit, data_hit, fill_hit;
    logic fetch_late, data_late, fill_late;
    logic [127:0] fetch_late_line, data_late_line, fill_late_line;
    logic [127:0] observed_first, observed_last;

    always_comb begin
        idle_req = '{valid: 1'b0, line_addr: '0};
    end

    n2l_boot_rom #(
        .PLUSARG_INIT (1'b1)
    ) dut (
        .clk(clk), .rst(rst),
        .bench_record_valid(1'b0),
        .boot_record_valid(1'b0), .boot_record_generation('0),
        .boot_record_entry('0), .boot_record_dtb('0),
        .fetch_line_req(fetch_line_req), .data_line_req(idle_req), .fill_line_req(idle_req),
        .fetch_hit(fetch_hit), .data_hit(data_hit), .fill_hit(fill_hit),
        .fetch_late(fetch_late), .fetch_late_line(fetch_late_line),
        .data_late(data_late), .data_late_line(data_late_line),
        .fill_late(fill_late), .fill_late_line(fill_late_line)
    );

    always #40ns clk <= ~clk;

    task automatic read_row(input logic [27:0] line, output logic [127:0] row);
        @(negedge clk);
        fetch_line_req = '{valid: 1'b1, line_addr: line};
        #1ns;
        if (!fetch_hit) $fatal(1, "plusarg image: in-window fetch request did not hit");
        @(posedge clk);  // E1: captured
        @(negedge clk);
        fetch_line_req = '{valid: 1'b0, line_addr: '0};
        #1ns;
        if (fetch_late) $fatal(1, "plusarg image: fetch answered already after E1");
        @(posedge clk);  // E2: served
        #1ns;
        if (!fetch_late) $fatal(1, "plusarg image: fetch did not answer after E2");
        row = fetch_late_line;
    endtask

    initial begin
        clk = 1'b0;
        rst = 1'b1;
        fetch_line_req = '{valid: 1'b0, line_addr: '0};
        repeat (2) @(negedge clk);
        rst = 1'b0;
        read_row(BASE_LINE, observed_first);
        read_row(BASE_LINE + 28'(DEPTH - 1), observed_last);
        if (observed_first !== ROW_FIRST)
            $fatal(1, "plusarg image: first row mismatch observed=%032h expected=%032h", observed_first, ROW_FIRST);
        if (observed_last !== ROW_LAST)
            $fatal(1, "plusarg image: last row mismatch observed=%032h expected=%032h", observed_last, ROW_LAST);
        if (data_hit || fill_hit || data_late || fill_late)
            $fatal(1, "plusarg image: idle channels answered");
        $display("PASS plusarg image rows first=%032h last=%032h", observed_first, observed_last);
        // Informational only: idle-channel line outputs have no defined value
        // while their late is low; they are reported, never compared.
        $display("INFO idle channel line outputs (unobserved contract) data=%032h fill=%032h",
                 data_late_line, fill_late_line);
        $finish;
    end
endmodule
