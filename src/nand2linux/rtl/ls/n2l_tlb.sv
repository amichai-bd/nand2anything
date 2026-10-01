// Sv32 translation cache, one side (issue #91)
//----------------------------------------------------------
// 1. ENTRIES fully associative entries, each a leaf translation the walker
//    found: virtual page number, physical page number, leaf level (4 KiB
//    page or 4 MiB megapage), and the PTE bits D/A/G/U/X/W/R/V, so the owner
//    redoes the permission check against the current privilege state on
//    every hit instead of trusting a cached yes/no.
// 2. Lookup: combinational on the lookup VPN; VPN[1] always compares, VPN[0]
//    only against a 4 KiB entry; the answer is the entry's physical page
//    number with VPN[0] taken from the virtual address for a megapage.
// 3. Fill: the lowest entry whose mapping overlaps the new one is updated
//    in place and every other overlapping entry is dropped (so one virtual
//    page never has two valid entries, even when a megapage replaces 4 KiB
//    pages), else the first invalid entry, else the round-robin victim; the
//    pointer advances only on a round-robin fill. A flush in the fill cycle
//    wins.
// 4. Flush drops every entry (reset, sfence.vma, satp access: rv_mmu).
// 5. DV-visible counters: hits and misses (one per lookup event the owner
//    names), fills, and evictions (a fill over a valid entry). Nothing in
//    the core reads them.
//----------------------------------------------------------
// rv_mmu instantiates one for the fetch (I-TLB, looked up in Q100H) and one
// for the data slot (D-TLB, looked up in Q102H); the block itself has no
// pipeline stage, so its state uses the local _Q1H form of BKM-RTL.md.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_tlb
#(
    parameter int ENTRIES = n2l_pkg::TLB_ENTRIES
)
(
    input  logic                             clk,
    input  logic                             rst,
    // Drop every entry this cycle (beats a fill)
    input  logic                             flush,

    // Lookup: virtual page number of this side's access
    input  logic [n2l_pkg::SV32_VPN_W-1:0]    lookup_vpn,
    // One counted lookup this cycle: exactly one of hit or miss
    input  logic                             lookup_event,

    // Fill from the walker (this side was the requester)
    input  logic                             fill_valid,
    input  n2l_pkg::t_tlb_entry               fill_entry,

    output n2l_pkg::t_tlb_result              result
);

    //----------------------------------------------------------
    // Internal signals
    //----------------------------------------------------------

    localparam int INDEX_W = (ENTRIES > 1) ? $clog2(ENTRIES) : 1;

    logic [ENTRIES-1:0]                      valid_Q1H;
    logic [ENTRIES-1:0]                      next_valid_Q1H;
    n2l_pkg::t_tlb_entry                      entries_Q1H [0:ENTRIES-1];
    n2l_pkg::t_tlb_entry                      next_entries_Q1H [0:ENTRIES-1];
    logic [INDEX_W-1:0]                      rr_ptr_Q1H;
    logic [INDEX_W-1:0]                      next_rr_ptr_Q1H;

    logic [ENTRIES-1:0]                      match_vec;
    logic [ENTRIES-1:0]                      overlap_vec;
    logic                                    any_invalid;
    logic [INDEX_W-1:0]                      victim;
    logic                                    victim_is_rr;
    logic                                    fill_lands;
    logic                                    evict;
    n2l_pkg::t_tlb_entry                      selected;

    // DV-visible counters (MAS_tlb.md "DV Hooks")
    logic [n2l_pkg::RV_XLEN-1:0]              hit_count;
    logic [n2l_pkg::RV_XLEN-1:0]              miss_count;
    logic [n2l_pkg::RV_XLEN-1:0]              fill_count;
    logic [n2l_pkg::RV_XLEN-1:0]              evict_count;

    //----------------------------------------------------------
    // Lookup
    //----------------------------------------------------------

    // Per-entry compare: VPN[1] always, VPN[0] unless the entry is a megapage
    always_comb begin
        for (int i = 0; i < ENTRIES; i++) begin
            match_vec[i] =
                valid_Q1H[i] &&
                (entries_Q1H[i].vpn[n2l_pkg::SV32_VPN_W-1:n2l_pkg::SV32_VPN0_W] ==
                 lookup_vpn[n2l_pkg::SV32_VPN_W-1:n2l_pkg::SV32_VPN0_W]) &&
                (entries_Q1H[i].megapage ||
                 (entries_Q1H[i].vpn[n2l_pkg::SV32_VPN0_W-1:0] ==
                  lookup_vpn[n2l_pkg::SV32_VPN0_W-1:0]));
        end
    end

    // Mux for the matching entry (at most one matches, tlb_match_onehot0)
    always_comb begin
        selected = '0;
        for (int i = 0; i < ENTRIES; i++) begin
            if (match_vec[i]) selected = entries_Q1H[i];
        end
    end

    assign result.match     = |match_vec;
    // Step 10 of the walk for the cached leaf: a megapage takes VPN[0] from
    // the virtual address
    assign result.ppn       = {selected.ppn[n2l_pkg::SV32_VPN_W-1:n2l_pkg::SV32_VPN0_W],
                               selected.megapage ? lookup_vpn[n2l_pkg::SV32_VPN0_W-1:0]
                                                 : selected.ppn[n2l_pkg::SV32_VPN0_W-1:0]};
    assign result.megapage  = selected.megapage;
    assign result.pte_flags = selected.pte_flags;

    //----------------------------------------------------------
    // Fill
    //----------------------------------------------------------

    // Per-entry overlap with the fill: same VPN[1] and either side a
    // megapage, or the same 4 KiB page
    always_comb begin
        for (int i = 0; i < ENTRIES; i++) begin
            overlap_vec[i] =
                valid_Q1H[i] &&
                (entries_Q1H[i].vpn[n2l_pkg::SV32_VPN_W-1:n2l_pkg::SV32_VPN0_W] ==
                 fill_entry.vpn[n2l_pkg::SV32_VPN_W-1:n2l_pkg::SV32_VPN0_W]) &&
                (entries_Q1H[i].megapage || fill_entry.megapage ||
                 (entries_Q1H[i].vpn[n2l_pkg::SV32_VPN0_W-1:0] ==
                  fill_entry.vpn[n2l_pkg::SV32_VPN0_W-1:0]));
        end
    end

    assign any_invalid = !(&valid_Q1H);

    // Victim: overlapping entry, else lowest invalid entry, else round-robin
    always_comb begin
        victim       = rr_ptr_Q1H;
        victim_is_rr = 1'b1;
        for (int i = ENTRIES - 1; i >= 0; i--) begin
            if (!valid_Q1H[i]) begin
                victim       = INDEX_W'(i);
                victim_is_rr = 1'b0;
            end
        end
        for (int i = ENTRIES - 1; i >= 0; i--) begin
            if (overlap_vec[i]) begin
                victim       = INDEX_W'(i);
                victim_is_rr = 1'b0;
            end
        end
    end

    assign fill_lands = fill_valid && !flush;
    // One eviction per fill over a valid entry (an overlap fill replaces
    // the lowest overlapping entry in place); the other overlapping entries
    // a megapage fill drops are not counted
    assign evict      = fill_lands && valid_Q1H[victim];

    // Next state: a flush empties the array; a fill lands in the victim and
    // drops every other entry it overlaps
    always_comb begin
        for (int i = 0; i < ENTRIES; i++) begin
            next_valid_Q1H[i]   = flush                                     ? 1'b0 :
                                  (fill_lands && (victim == INDEX_W'(i)))   ? 1'b1 :
                                  (fill_lands && overlap_vec[i])            ? 1'b0 :
                                                                              valid_Q1H[i];
            next_entries_Q1H[i] = (victim == INDEX_W'(i)) ? fill_entry : entries_Q1H[i];
        end
    end
    // The pointer advances on a round-robin fill and wraps at ENTRIES
    assign next_rr_ptr_Q1H = (rr_ptr_Q1H == INDEX_W'(ENTRIES - 1)) ? '0 : rr_ptr_Q1H + 1'b1;

    //----------------------------------------------------------
    // Sequential state
    //----------------------------------------------------------

    `N2A_DFF_RST(valid_Q1H, next_valid_Q1H, clk, rst)
    `N2A_DFF_ARRAY_RST_EN(entries_Q1H, next_entries_Q1H, clk, fill_lands, rst)
    logic rr_advance;
    assign rr_advance = fill_lands && victim_is_rr;
    `N2A_DFF_RST_EN(rr_ptr_Q1H, next_rr_ptr_Q1H, clk, rr_advance, rst, '0)

    //----------------------------------------------------------
    // DV-visible counters
    //----------------------------------------------------------

    logic [n2l_pkg::RV_XLEN-1:0] next_hit_count;
    assign next_hit_count = hit_count + 1'b1;
    logic count_hit;
    assign count_hit = lookup_event && result.match;
    `N2A_DFF_RST_EN(hit_count, next_hit_count, clk, count_hit, rst, '0)
    logic [n2l_pkg::RV_XLEN-1:0] next_miss_count;
    assign next_miss_count = miss_count + 1'b1;
    logic count_miss;
    assign count_miss = lookup_event && !result.match;
    `N2A_DFF_RST_EN(miss_count, next_miss_count, clk, count_miss, rst, '0)
    logic [n2l_pkg::RV_XLEN-1:0] next_fill_count;
    assign next_fill_count = fill_count + 1'b1;
    `N2A_DFF_RST_EN(fill_count, next_fill_count, clk, fill_lands, rst, '0)
    logic [n2l_pkg::RV_XLEN-1:0] next_evict_count;
    assign next_evict_count = evict_count + 1'b1;
    `N2A_DFF_RST_EN(evict_count, next_evict_count, clk, evict, rst, '0)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(tlb_valid_known, clk, rst, valid_Q1H)
    `N2A_ASSERT_ERROR_KNOWN(tlb_control_known, clk, rst, {flush, fill_valid, lookup_event})
    `N2A_ASSERT_ERROR(tlb_result_known_when_match, clk, rst,
                 result.match |-> !$isunknown({result.ppn, result.megapage, result.pte_flags}))
    // One virtual page has at most one valid entry (the overlap rule of the
    // fill keeps it so, whatever software fenced), and a valid entry is
    // always a leaf with V set
    `N2A_ASSERT_ERROR(tlb_match_onehot0, clk, rst, $onehot0(match_vec))
    `N2A_ASSERT_ERROR(tlb_valid_entry_is_leaf, clk, rst,
                 result.match |->
                     (result.pte_flags[n2l_pkg::SV32_PTE_V_BIT] &&
                      (result.pte_flags[n2l_pkg::SV32_PTE_R_BIT] || result.pte_flags[n2l_pkg::SV32_PTE_X_BIT])))
    // A flush leaves no valid entry, even against a fill in the same cycle
    `N2A_ASSERT_ERROR(tlb_flush_empties, clk, rst, $past(flush) |-> (valid_Q1H == '0))
    // Replacement: an invalid entry is used before any eviction, the
    // round-robin victim is used only when every entry is valid, and the
    // filled entry answers its own page in the next cycle
    `N2A_ASSERT_ERROR(tlb_invalid_first, clk, rst,
                 (fill_valid && any_invalid && !(|overlap_vec)) |-> !valid_Q1H[victim])
    `N2A_ASSERT_ERROR(tlb_round_robin_only_when_full, clk, rst,
                 (fill_valid && victim_is_rr) |-> (&valid_Q1H))
    `N2A_ASSERT_ERROR(tlb_fill_hits_next, clk, rst,
                 ($past(!rst && fill_lands) && (lookup_vpn == $past(fill_entry.vpn))) |->
                     (result.match && (result.megapage == $past(fill_entry.megapage))))
    `N2A_ASSERT_ERROR(tlb_fill_lands_in_victim, clk, rst,
                 $past(!rst && fill_lands) |-> (valid_Q1H[$past(victim)] &&
                                        (entries_Q1H[$past(victim)] == $past(fill_entry))))
    `N2A_ASSERT_ERROR(tlb_victim_in_range, clk, rst, fill_valid |-> (32'(victim) < ENTRIES))

endmodule
