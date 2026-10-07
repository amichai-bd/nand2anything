// Canonical public MMU contract: retry is cancellation, not backend_wait.
// Data side (VIPT): start_data requests the walk of a replayed D-TLB miss for
// the fixed address; the data answer is the D-TLB's Q103H lookup of that
// address while data_slot presents it (result_valid = a matching entry,
// page_fault = a denied one, data_address = its translation), and advance
// is the issue of that translated access (the PMON lookup event).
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
    logic dtlb_match, dtlb_permitted;
    logic [31:0] dtlb_paddr;
    logic unused_walk_end, unused_walk_page_fault, unused_walk_access_fault;
    logic unused_xs_answer;
    logic [31:0] unused_xs_check_addr;
    assign ctrl = '{data_slot_Q102H:1'b0, data_write_Q102H:1'b0, hold_Q102H:1'b0,
                    advance_Q102H:advance, inval_Q102H:flush,
                    inval_by_addr_Q102H:1'b0, inval_nonglobal_Q102H:1'b0};
    assign csr = '{enable:1'b1, fetch_enable:1'b1, fetch_user:1'b0,
                   ppn:22'h80004, sum:1'b0, mxr:1'b0, eff_priv:n2l_pkg::PRIV_SUPERVISOR};
    n2l_mmu u_mmu (
        .pmon_events (pmon_events),
        .clk(clk), .rst(rst), .mmu_ctrl(ctrl), .inval_vpn_Q102H(20'h0),
        .mmu_data_req_valid_Q102H(1'b0), .mmu_fetch_req_valid_Q100H(start_fetch),
        .mmu_pte_retry_Q102H(retry), .vaddr_Q102H(32'hc0005000),
        .vaddr_Q103H(32'hc0005000), .write_Q103H(1'b0), .lookup_event_Q103H(advance && data_slot),
        .replay_walk_req(start_data), .replay_walk_vaddr(32'hc0005000), .replay_walk_write(1'b0),
        .csr_mmu_Q102H(csr), .pte_access_fault_Q102H(1'b0),
        .mem_rd_data_Q105H(pte_data), .fetch_vaddr_Q100H(32'hc0005000),
        .fetch_advance_Q100H(advance), .fetch_redirect_Q100H(redirect),
        .fetch_Q100H(fetch), .mmu_Q102H(status),
        .dtlb_match_Q103H(dtlb_match), .dtlb_permitted_Q103H(dtlb_permitted),
        .dtlb_paddr_Q103H(dtlb_paddr), .replay_walk_end(unused_walk_end),
        .replay_walk_page_fault(unused_walk_page_fault),
        .replay_walk_access_fault(unused_walk_access_fault),
        .xs_answer(unused_xs_answer), .xs_check_addr(unused_xs_check_addr),
        .mmu_mem_req_Q103H(req), .mmu_mem_req_valid_Q103H(request_valid)
    );
    assign request_address=req.address;
    assign busy=status.busy;
    assign result_valid=data_slot && dtlb_match;
    assign page_fault=data_slot && dtlb_match && !dtlb_permitted;
    assign access_fault=1'b0;
    assign data_address=dtlb_paddr;
    assign fetch_ready=fetch.ready;
    assign fetch_page_fault=fetch.page_fault;
    assign fetch_access_fault=fetch.access_fault;
    assign fetch_address=fetch.paddr;
    logic unused_fields;
    assign unused_fields=^{req,status,fetch,unused_walk_end,unused_walk_page_fault,
                           unused_walk_access_fault,unused_xs_answer,unused_xs_check_addr};
endmodule
