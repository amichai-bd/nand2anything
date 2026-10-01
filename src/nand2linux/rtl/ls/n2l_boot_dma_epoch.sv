`include "src/common/rtl/macros.vh"

// One manifest epoch and two independent ordered cursors: admission may run
// ahead of SDRAM commit by at most the two physical receive slots.
module n2l_boot_dma_epoch (
    input  logic         clk,
    input  logic         rst,
    input  logic         manifest_start,
    input  logic         manifest_attempt,
    input  logic [31:0]  manifest_firmware_addr,
    input  logic [31:0]  manifest_firmware_len,
    input  logic [31:0]  manifest_kernel_addr,
    input  logic [31:0]  manifest_kernel_len,
    input  logic [31:0]  manifest_dtb_addr,
    input  logic [31:0]  manifest_dtb_len,
    input  logic [31:0]  manifest_entry_addr,
    input  logic [31:0]  manifest_dtb_ptr,
    input  logic [127:0] manifest_firmware_crc,
    input  logic [127:0] manifest_kernel_crc,
    input  logic [127:0] manifest_dtb_crc,
    input  logic         writes_drained,
    input  logic         sdram_idle,
    input  logic         scan_busy,
    input  logic         link_fault,
    output logic         manifest_ready,
    output logic         manifest_accepted,
    output logic         manifest_rejected,
    output logic         manifest_valid,
    output logic [31:0]  manifest_allocated_generation,
    output logic [31:0]  generation,
    output logic [31:0]  firmware_len,
    output logic [31:0]  kernel_len,
    output logic [31:0]  dtb_len,
    output logic [127:0] firmware_crc,
    output logic [127:0] kernel_crc,
    output logic [127:0] dtb_crc,
    output logic [1:0]   expected_role,
    output logic [15:0]  expected_seq_num,
    output logic         expected_seq_exhausted,
    output logic [31:0]  expected_offset,
    output logic [31:0]  committed_next_sequence,
    output logic [1:0]   committed_next_role,
    output logic [31:0]  committed_next_offset,
    input  logic         accepted_valid,
    input  logic [1:0]   accepted_role,
    input  logic [15:0]  accepted_seq_num,
    input  logic [31:0]  accepted_generation,
    input  logic [31:0]  accepted_address,
    input  logic [15:0]  accepted_length,
    input  logic         commit_valid,
    input  logic [1:0]   commit_role,
    input  logic [15:0]  commit_seq_num,
    input  logic [31:0]  commit_generation,
    input  logic [31:0]  commit_address,
    input  logic [15:0]  commit_length,
    output logic [1:0]   outstanding,
    output logic         all_committed,
    output logic         fault
);
    typedef struct packed {
        logic         active;
        logic         fault;
        logic [31:0]  generation;
        logic [31:0]  firmware_len;
        logic [31:0]  kernel_len;
        logic [31:0]  dtb_len;
        logic [127:0] firmware_crc;
        logic [127:0] kernel_crc;
        logic [127:0] dtb_crc;
        logic [1:0]   admit_role;
        logic [31:0]  admit_offset;
        logic [16:0]  admit_seq;
        logic [1:0]   store_role;
        logic [31:0]  store_offset;
        logic [16:0]  store_seq;
    } t_state;

    t_state state_q, state_d;
    logic layout_valid;
    logic [31:0] admit_base, store_base;
    logic [31:0] admit_len, store_len;
    logic [31:0] admit_chunk, store_chunk;
    logic admit_ok, store_ok;

    n2l_boot_dma_manifest_check u_manifest_check (
        .firmware_addr(manifest_firmware_addr),
        .firmware_len(manifest_firmware_len),
        .kernel_addr(manifest_kernel_addr), .kernel_len(manifest_kernel_len),
        .dtb_addr(manifest_dtb_addr), .dtb_len(manifest_dtb_len),
        .entry_addr(manifest_entry_addr), .dtb_ptr(manifest_dtb_ptr),
        .valid(layout_valid)
    );

    always_comb begin
        admit_base = 32'b0;
        admit_len = 32'b0;
        store_base = 32'b0;
        store_len = 32'b0;
        case (state_q.admit_role)
            2'd0: begin
                admit_base = n2l_pkg::N2L_FIRMWARE_BASE_ADDR;
                admit_len = state_q.firmware_len;
            end
            2'd1: begin
                admit_base = n2l_pkg::N2L_KERNEL_BASE_ADDR;
                admit_len = state_q.kernel_len;
            end
            2'd2: begin
                admit_base = n2l_pkg::N2L_DTB_BASE_ADDR;
                admit_len = state_q.dtb_len;
            end
            default: begin end
        endcase
        case (state_q.store_role)
            2'd0: begin
                store_base = n2l_pkg::N2L_FIRMWARE_BASE_ADDR;
                store_len = state_q.firmware_len;
            end
            2'd1: begin
                store_base = n2l_pkg::N2L_KERNEL_BASE_ADDR;
                store_len = state_q.kernel_len;
            end
            2'd2: begin
                store_base = n2l_pkg::N2L_DTB_BASE_ADDR;
                store_len = state_q.dtb_len;
            end
            default: begin end
        endcase
    end

    assign admit_chunk = admit_len - state_q.admit_offset >= 32'd4096 ?
                         32'd4096 : admit_len - state_q.admit_offset;
    assign store_chunk = store_len - state_q.store_offset >= 32'd4096 ?
                         32'd4096 : store_len - state_q.store_offset;
    assign outstanding = 2'(state_q.admit_seq - state_q.store_seq);
    assign manifest_ready = !rst && !state_q.fault && writes_drained &&
                            sdram_idle &&
                            !scan_busy && outstanding == 2'b0 &&
                            state_q.generation != 32'hffffffff;
    assign manifest_accepted = manifest_start && manifest_ready && layout_valid;
    assign manifest_rejected = manifest_start && manifest_ready && !layout_valid;
    assign manifest_allocated_generation = manifest_accepted ?
                                           state_q.generation + 32'd1 : 32'b0;
    assign manifest_valid = state_q.active && !state_q.fault &&
                            !link_fault && !manifest_start &&
                            !manifest_attempt;
    assign generation = manifest_valid ? state_q.generation : 32'b0;
    assign firmware_len = state_q.firmware_len;
    assign kernel_len = state_q.kernel_len;
    assign dtb_len = state_q.dtb_len;
    assign firmware_crc = state_q.firmware_crc;
    assign kernel_crc = state_q.kernel_crc;
    assign dtb_crc = state_q.dtb_crc;
    assign expected_role = state_q.admit_role;
    assign expected_seq_num = state_q.admit_seq[15:0];
    assign expected_seq_exhausted = state_q.admit_seq[16];
    assign expected_offset = state_q.admit_offset;
    assign committed_next_sequence = {15'b0, state_q.store_seq};
    assign committed_next_role = state_q.store_role;
    assign committed_next_offset = state_q.store_offset;
    assign all_committed = manifest_valid && state_q.admit_role == 2'd3 &&
                           state_q.store_role == 2'd3 && outstanding == 2'b0 &&
                           writes_drained;
    assign fault = state_q.fault || link_fault;

    assign admit_ok = manifest_valid && state_q.admit_role != 2'd3 &&
                      state_q.admit_seq != 17'h10000 && outstanding < 2'd2 &&
                      accepted_generation == state_q.generation &&
                      accepted_seq_num == state_q.admit_seq[15:0] &&
                      accepted_role == state_q.admit_role &&
                      accepted_address == admit_base + state_q.admit_offset &&
                      {16'b0, accepted_length} == admit_chunk;
    assign store_ok = manifest_valid && state_q.store_role != 2'd3 &&
                      outstanding != 2'b0 &&
                      commit_generation == state_q.generation &&
                      commit_seq_num == state_q.store_seq[15:0] &&
                      commit_role == state_q.store_role &&
                      commit_address == store_base + state_q.store_offset &&
                      {16'b0, commit_length} == store_chunk;

    always_comb begin
        state_d = state_q;
        if (link_fault) state_d.fault = 1'b1;
        if (manifest_attempt) state_d.active = 1'b0;
        if (manifest_start && !manifest_ready) state_d.fault = 1'b1;
        if (manifest_rejected) state_d.active = 1'b0;
        if (manifest_accepted) begin
            if (accepted_valid || commit_valid) state_d.fault = 1'b1;
            else begin
                state_d.active = 1'b1;
                state_d.generation = state_q.generation + 32'd1;
                state_d.firmware_len = manifest_firmware_len;
                state_d.kernel_len = manifest_kernel_len;
                state_d.dtb_len = manifest_dtb_len;
                state_d.firmware_crc = manifest_firmware_crc;
                state_d.kernel_crc = manifest_kernel_crc;
                state_d.dtb_crc = manifest_dtb_crc;
                state_d.admit_role = 2'd0;
                state_d.admit_offset = 32'b0;
                state_d.admit_seq = 17'b0;
                state_d.store_role = 2'd0;
                state_d.store_offset = 32'b0;
                state_d.store_seq = 17'b0;
            end
        end else if (!state_q.fault && !link_fault) begin
            if (accepted_valid) begin
                if (!admit_ok) state_d.fault = 1'b1;
                else begin
                    state_d.admit_seq = state_q.admit_seq + 17'd1;
                    if (state_q.admit_offset + admit_chunk == admit_len) begin
                        state_d.admit_role = state_q.admit_role + 2'd1;
                        state_d.admit_offset = 32'b0;
                    end else state_d.admit_offset = state_q.admit_offset + admit_chunk;
                end
            end
            if (commit_valid) begin
                if (!store_ok) state_d.fault = 1'b1;
                else begin
                    state_d.store_seq = state_q.store_seq + 17'd1;
                    if (state_q.store_offset + store_chunk == store_len) begin
                        state_d.store_role = state_q.store_role + 2'd1;
                        state_d.store_offset = 32'b0;
                    end else state_d.store_offset = state_q.store_offset + store_chunk;
                end
            end
        end
    end

    `N2A_DFF_RST(state_q, state_d, clk, rst)
    `N2A_ASSERT_ERROR_NEVER(boot_epoch_credit_bound, clk, rst,
                            outstanding > 2'd2)
    `N2A_ASSERT_ERROR_NEVER(boot_epoch_store_ahead, clk, rst,
                            state_q.store_seq > state_q.admit_seq)
endmodule
