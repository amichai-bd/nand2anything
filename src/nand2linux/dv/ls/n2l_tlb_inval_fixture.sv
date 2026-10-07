// Public-port n2l_tlb contract for selective invalidation (platform/MAS.md
// "TLB invalidation"); the request, fill and lookup records are flattened to
// scalar ports, and no internal state is read or forced.
module n2l_tlb_inval_fixture (
    input  logic        clk, rst,
    input  logic        inval_valid, inval_by_addr, inval_nonglobal,
    input  logic [19:0] inval_vpn,
    input  logic [19:0] lookup_vpn,
    input  logic        lookup_event,
    input  logic        fill_valid, fill_megapage,
    input  logic [19:0] fill_vpn, fill_ppn,
    input  logic [7:0]  fill_flags,
    output logic        match, megapage,
    output logic [19:0] ppn,
    output logic [7:0]  flags
);
    n2l_pkg::t_tlb_inval  inval;
    n2l_pkg::t_tlb_entry  fill_entry;
    n2l_pkg::t_tlb_result result;
    assign inval      = '{valid:inval_valid, by_addr:inval_by_addr,
                          nonglobal_only:inval_nonglobal, vpn:inval_vpn};
    assign fill_entry = '{vpn:fill_vpn, ppn:fill_ppn, megapage:fill_megapage,
                          pte_flags:fill_flags};
    n2l_tlb #(.ENTRIES(n2l_pkg::TLB_ENTRIES)) u_tlb (
        .clk(clk), .rst(rst), .inval(inval),
        .lookup_vpn(lookup_vpn), .lookup_event(lookup_event),
        .fill_valid(fill_valid), .fill_entry(fill_entry), .result(result)
    );
    assign match    = result.match;
    assign ppn      = result.ppn;
    assign megapage = result.megapage;
    assign flags    = result.pte_flags;
endmodule
