`include "src/common/rtl/macros.vh"

// Route a single UART byte stream into complete M, W, Q, V, R, G or C frames. The child
// parsers own lengths and CRCs; no new opcode is admitted mid-frame.
module n2l_boot_dma_dispatch (
    input  logic        clk,
    input  logic        rst,
    input  logic        rx_valid,
    input  logic [7:0]  rx_byte,
    input  logic [15:0] rx_errors,
    input  logic        allow_manifest,
    input  logic        allow_write,
    input  logic        allow_status,
    input  logic        allow_verify,
    input  logic        allow_read,
    input  logic        allow_release,
    input  logic        allow_commit,
    input  logic        manifest_done,
    input  logic        write_done,
    input  logic        status_done,
    input  logic        verify_done,
    input  logic        read_done,
    input  logic        release_done,
    input  logic        manifest_fault,
    input  logic        write_fault,
    input  logic        status_fault,
    input  logic        verify_fault,
    input  logic        read_fault,
    input  logic        release_fault,
    output logic        manifest_attempt,
    output logic        write_attempt,
    output logic        status_attempt,
    output logic        verify_attempt,
    output logic        read_attempt,
    output logic        release_attempt,
    output logic        commit_attempt,
    output logic        manifest_rx_valid,
    output logic        write_rx_valid,
    output logic        status_rx_valid,
    output logic        verify_rx_valid,
    output logic        read_rx_valid,
    output logic        release_rx_valid,
    output logic        fault
);
    typedef enum logic [2:0] {
        ROUTE_IDLE, ROUTE_MANIFEST, ROUTE_WRITE, ROUTE_STATUS,
        ROUTE_VERIFY, ROUTE_READ, ROUTE_RELEASE, ROUTE_COMMIT
    } t_route;
    t_route route_q, route_d;
    logic fault_q, fault_d;

    assign manifest_attempt = !rst && !fault_q && route_q == ROUTE_IDLE &&
                              rx_valid && rx_byte == 8'h4d && allow_manifest;
    assign write_attempt = !rst && !fault_q && route_q == ROUTE_IDLE &&
                           rx_valid && rx_byte == 8'h57 && allow_write;
    assign status_attempt = !rst && !fault_q && route_q == ROUTE_IDLE &&
                            rx_valid && rx_byte == 8'h51 && allow_status;
    assign verify_attempt = !rst && !fault_q && route_q == ROUTE_IDLE &&
                            rx_valid && rx_byte == 8'h56 && allow_verify;
    assign read_attempt = !rst && !fault_q && route_q == ROUTE_IDLE &&
                          rx_valid && rx_byte == 8'h52 && allow_read;
    assign release_attempt = !rst && !fault_q && route_q == ROUTE_IDLE &&
                             rx_valid && rx_byte == 8'h47 && allow_release;
    assign commit_attempt = !rst && !fault_q && route_q == ROUTE_IDLE &&
                            rx_valid && rx_byte == 8'h43 && allow_commit;
    assign manifest_rx_valid = !rst && !fault_q &&
                               route_q == ROUTE_MANIFEST && rx_valid;
    assign write_rx_valid = !rst && !fault_q && rx_valid &&
                            (route_q == ROUTE_WRITE || write_attempt);
    assign status_rx_valid = !rst && !fault_q &&
                             route_q == ROUTE_STATUS && rx_valid;
    assign verify_rx_valid = !rst && !fault_q &&
                             route_q == ROUTE_VERIFY && rx_valid;
    assign read_rx_valid = !rst && !fault_q &&
                           route_q == ROUTE_READ && rx_valid;
    assign release_rx_valid = !rst && !fault_q &&
                              (route_q == ROUTE_RELEASE ||
                               route_q == ROUTE_COMMIT) && rx_valid;
    assign fault = fault_q || rx_errors != 16'b0 ||
                   manifest_fault || write_fault || status_fault ||
                   verify_fault || read_fault || release_fault;

    always_comb begin
        route_d = route_q;
        fault_d = fault_q;
        if (rx_errors != 16'b0 || manifest_fault || write_fault ||
            status_fault || verify_fault || read_fault || release_fault)
            fault_d = 1'b1;
        if (!fault_q) begin
            case (route_q)
                ROUTE_IDLE: if (rx_valid) begin
                    if (rx_byte == 8'h4d && allow_manifest)
                        route_d = ROUTE_MANIFEST;
                    else if (rx_byte == 8'h57 && allow_write)
                        route_d = ROUTE_WRITE;
                    else if (rx_byte == 8'h51 && allow_status)
                        route_d = ROUTE_STATUS;
                    else if (rx_byte == 8'h56 && allow_verify)
                        route_d = ROUTE_VERIFY;
                    else if (rx_byte == 8'h52 && allow_read)
                        route_d = ROUTE_READ;
                    else if (rx_byte == 8'h47 && allow_release)
                        route_d = ROUTE_RELEASE;
                    else if (rx_byte == 8'h43 && allow_commit)
                        route_d = ROUTE_COMMIT;
                    else fault_d = 1'b1;
                end
                ROUTE_MANIFEST: if (manifest_done) route_d = ROUTE_IDLE;
                ROUTE_WRITE: if (write_done) route_d = ROUTE_IDLE;
                ROUTE_STATUS: if (status_done) route_d = ROUTE_IDLE;
                ROUTE_VERIFY: if (verify_done) route_d = ROUTE_IDLE;
                ROUTE_READ: if (read_done) route_d = ROUTE_IDLE;
                ROUTE_RELEASE, ROUTE_COMMIT:
                    if (release_done) route_d = ROUTE_IDLE;
                default: fault_d = 1'b1;
            endcase
        end
    end

    `N2A_DFF_RST_VAL(route_q, route_d, clk, rst, ROUTE_IDLE)
    `N2A_DFF_RST(fault_q, fault_d, clk, rst)
endmodule
