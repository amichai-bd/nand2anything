// Canonical public MMU contract: retry is cancellation, not backend_wait.
module n2l_mmu_epoch_fixture (
    output n2l_pkg::t_pmon_events pmon_events,
    input logic clk, rst, data_slot, start_data, start_fetch,
    input logic flush, redirect, advance, retry,
    input logic [31:0] pte_data,
    output logic request_valid,
    output logic [31:0] request_address,
    output logic busy, result_valid, page_fault, access_fault,
    output logic fetch_ready, fetch_page_fault, fetch_access_fault,
    output logic [31:0] data_address, fetch_address
);
    n2l_pkg::t_mmu_ctrl ctrl;
    n2l_pkg::t_csr_mmu csr;
    n2l_pkg::t_mmu_status status;
    n2l_pkg::t_mmu_fetch fetch;
    n2l_pkg::t_core2mem_req req;
    assign ctrl = '{data_slot_Q102H:data_slot, data_write_Q102H:1'b0,
                    advance_Q102H:advance, flush_Q102H:flush};
    assign csr = '{enable:1'b1, fetch_enable:1'b1, fetch_user:1'b0,
                   ppn:22'h80004, sum:1'b0, mxr:1'b0, eff_priv:n2l_pkg::PRIV_SUPERVISOR};
    n2l_mmu u_mmu (
        .pmon_events (pmon_events),
        .clk(clk), .rst(rst), .mmu_ctrl(ctrl),
        .mmu_data_req_valid_Q102H(start_data), .mmu_fetch_req_valid_Q100H(start_fetch),
        .mmu_pte_retry_Q102H(retry), .vaddr_Q102H(32'hc0005000),
        .csr_mmu_Q102H(csr), .pte_access_fault_Q102H(1'b0),
        .mem_rd_data_Q105H(pte_data), .fetch_vaddr_Q100H(32'hc0005000),
        .fetch_advance_Q100H(advance), .fetch_redirect_Q100H(redirect),
        .fetch_Q100H(fetch), .mmu_Q102H(status),
        .mmu_mem_req_Q103H(req), .mmu_mem_req_valid_Q103H(request_valid)
    );
    assign request_address=req.address;
    assign busy=status.busy;
    assign result_valid=status.result_valid;
    assign page_fault=status.page_fault;
    assign access_fault=status.access_fault;
    assign data_address=status.paddr;
    assign fetch_ready=fetch.ready;
    assign fetch_page_fault=fetch.page_fault;
    assign fetch_access_fault=fetch.access_fault;
    assign fetch_address=fetch.paddr;
    logic unused_fields;
    assign unused_fields=^{req,status,fetch};
endmodule
