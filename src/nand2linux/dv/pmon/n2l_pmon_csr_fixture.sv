// Public CSR inputs: direct requests and independently supplied retirement.
module n2l_pmon_csr_fixture (
    input logic clk, rst,
    input logic [34:0] events,
    input logic req_valid, req_write,
    input logic [11:0] addr,
    input logic [31:0] wdata,
    input logic [1:0] op,
    input logic retire_valid, retire_trap, retire_write,
    input logic [11:0] retire_addr,
    input logic [31:0] retire_wdata,
    input logic do_mret,
    output logic [31:0] rdata, legal_wdata,
    output logic illegal,
    output logic [1:0] priv
);
    n2l_pkg::t_csr_req request;
    n2l_pkg::t_csr_trap_req trap_req;
    n2l_pkg::t_retire retirement;
    n2l_pkg::t_csr_resp response;
    n2l_pkg::t_csr_irq unused_irq;
    n2l_pkg::t_csr_mmu unused_mmu;
    always_comb begin
        request = '0;
        request.addr = addr;
        request.write_en = req_write;
        request.wr_data = wdata;
        request.op = n2l_pkg::t_csr_op'(op);
        trap_req = '0;
        trap_req.mret = do_mret;
        retirement = '0;
        retirement.trap = retire_trap;
        retirement.csr_write = retire_write;
        retirement.csr_addr = retire_addr;
        retirement.csr_wdata = retire_wdata;
    end
    n2l_csr u_csr (
        .clk(clk), .rst(rst), .pmon_events(n2l_pkg::t_pmon_events'(events)),
        .csr_req_Q102H(request), .csr_req_valid_Q102H(req_valid),
        .csr_trap_req_Q102H(trap_req), .retire_Q105H(retirement),
        .retire_valid_Q105H(retire_valid), .irq_lines('0), .mtime(64'h123456789abcdef0),
        .irq_take_Q102H(1'b0), .csr_resp_Q102H(response),
        .csr_irq_Q102H(unused_irq), .csr_mmu_Q102H(unused_mmu)
    );
    assign rdata = response.rd_data;
    assign legal_wdata = response.wr_data;
    assign illegal = response.illegal;
    assign priv = response.priv;
    logic unused_response;
    assign unused_response = ^response;
endmodule
