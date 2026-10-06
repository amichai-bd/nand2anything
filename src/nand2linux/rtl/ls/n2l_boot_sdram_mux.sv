// Boot-only owner of the existing 16-byte-line SDRAM controller.
// DMA runs while the CPU memory controller is reset. A verified-release pulse
// closes DMA admission, waits for controller idle, then grants CPU ownership
// until reset. The SoC may assert this reset on a cold start or after its
// warm-reset supervisor has drained CPU traffic and committed SDRAM safety.
// A protocol fault before release holds the CPU.
`include "src/common/rtl/macros.vh"

module n2l_boot_sdram_mux (
    input  logic                                      clk,
    input  logic                                      rst,
    input  logic                                      verified_release,
    output logic                                      cpu_run,
    output logic                                      dma_drained,
    output logic                                      protocol_fault,

    input  logic                                      dma_req_valid,
    input  logic                                      dma_req_write,
    input  logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0]    dma_req_address,
    input  logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    dma_req_data,
    input  logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0]    dma_req_mask,
    output logic                                      dma_req_ready,
    output logic                                      dma_resp_valid,
    output logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    dma_resp_data,

    input  logic                                      cpu_req_valid,
    input  logic                                      cpu_req_write,
    input  logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0]    cpu_req_address,
    input  logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    cpu_req_data,
    input  logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0]    cpu_req_mask,
    output logic                                      cpu_req_ready,
    output logic                                      cpu_resp_valid,
    output logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    cpu_resp_data,

    output logic                                      ctrl_req_valid,
    output logic                                      ctrl_req_write,
    output logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0]    ctrl_req_address,
    output logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    ctrl_req_data,
    output logic [n2l_sdram_pkg::SDRAM_MASK_W-1:0]    ctrl_req_mask,
    input  logic                                      ctrl_req_ready,
    input  logic                                      ctrl_resp_valid,
    input  logic [n2l_sdram_pkg::SDRAM_LINE_W-1:0]    ctrl_resp_data,
    input  logic                                      ctrl_idle,
    input  logic                                      ctrl_initialized
);
    typedef enum logic [1:0] {
        BOOT_DMA,
        BOOT_DRAIN,
        BOOT_CPU,
        BOOT_FAULT
    } t_boot_owner;

    t_boot_owner owner_Q1H, next_owner;
    logic pending_Q1H, next_pending;
    logic pending_read_Q1H, next_pending_read;
    logic post_release_fault_Q1H, next_post_release_fault;
    logic dma_bad_request;
    logic dma_admit;
    logic dma_accept;
    logic dma_read_complete;
    logic dma_write_complete;

    assign dma_bad_request = dma_req_valid &&
                             ((dma_req_address[3:0] != 4'b0) ||
                              (dma_req_write && (dma_req_mask == '0)));
    assign dma_admit = !rst && (owner_Q1H == BOOT_DMA) && !pending_Q1H &&
                       !verified_release && !dma_bad_request;
    assign dma_accept = dma_admit && dma_req_valid && ctrl_req_ready;
    assign dma_read_complete = pending_Q1H && pending_read_Q1H && ctrl_resp_valid;
    assign dma_write_complete = pending_Q1H && !pending_read_Q1H && ctrl_idle;

    assign cpu_run = !rst && (owner_Q1H == BOOT_CPU);
    assign dma_drained = !rst && (owner_Q1H == BOOT_DMA) && !pending_Q1H &&
                         !dma_req_valid && ctrl_idle && ctrl_initialized;
    assign protocol_fault = (owner_Q1H == BOOT_FAULT) || post_release_fault_Q1H;

    assign dma_req_ready = dma_admit && ctrl_req_ready;
    assign dma_resp_valid = !rst && (owner_Q1H == BOOT_DMA) && dma_read_complete;
    assign dma_resp_data = dma_resp_valid ? ctrl_resp_data : '0;
    assign cpu_req_ready = cpu_run && ctrl_req_ready;
    assign cpu_resp_valid = cpu_run && ctrl_resp_valid;
    assign cpu_resp_data = cpu_resp_valid ? ctrl_resp_data : '0;

    assign ctrl_req_valid = dma_admit ? dma_req_valid :
                            (cpu_run ? cpu_req_valid : 1'b0);
    assign ctrl_req_write = dma_admit ? dma_req_write :
                            (cpu_run ? cpu_req_write : 1'b0);
    assign ctrl_req_address = dma_admit ? dma_req_address :
                              (cpu_run ? cpu_req_address : '0);
    assign ctrl_req_data = dma_admit ? dma_req_data :
                           (cpu_run ? cpu_req_data : '0);
    assign ctrl_req_mask = dma_admit ? dma_req_mask :
                           (cpu_run ? cpu_req_mask : '0);

    always_comb begin
        next_owner = owner_Q1H;
        next_pending = pending_Q1H;
        next_pending_read = pending_read_Q1H;
        next_post_release_fault = post_release_fault_Q1H;

        if (dma_accept) begin
            next_pending = 1'b1;
            next_pending_read = !dma_req_write;
        end else if (dma_read_complete || dma_write_complete) begin
            next_pending = 1'b0;
        end

        case (owner_Q1H)
            BOOT_DMA: begin
                if (dma_bad_request ||
                    (ctrl_resp_valid && !dma_read_complete) ||
                    (verified_release && (pending_Q1H || dma_req_valid))) begin
                    next_owner = BOOT_FAULT;
                end else if (verified_release) begin
                    next_owner = BOOT_DRAIN;
                end
            end
            BOOT_DRAIN: begin
                if (dma_req_valid || ctrl_resp_valid || pending_Q1H) begin
                    next_owner = BOOT_FAULT;
                end else if (ctrl_idle && ctrl_initialized) begin
                    next_owner = BOOT_CPU;
                end
            end
            BOOT_CPU: begin
                if (dma_req_valid) next_post_release_fault = 1'b1;
            end
            default: next_owner = BOOT_FAULT;
        endcase
    end

    `N2A_DFF_RST_VAL(owner_Q1H, next_owner, clk, rst, BOOT_DMA)
    `N2A_DFF_RST(pending_Q1H, next_pending, clk, rst)
    `N2A_DFF_RST(pending_read_Q1H, next_pending_read, clk, rst)
    `N2A_DFF_RST(post_release_fault_Q1H, next_post_release_fault, clk, rst)

    `N2A_ASSERT_ERROR_NEVER(boot_mux_double_ready, clk, rst,
                            dma_req_ready && cpu_req_ready)
    `N2A_ASSERT_ERROR_NEVER(boot_mux_double_response, clk, rst,
                            dma_resp_valid && cpu_resp_valid)
    `N2A_ASSERT_ERROR_NEVER(boot_mux_cpu_before_release, clk, rst,
                            !cpu_run && (cpu_req_ready || cpu_resp_valid))
    `N2A_ASSERT_ERROR_NEVER(boot_mux_dma_after_release, clk, rst,
                            cpu_run && (dma_req_ready || dma_resp_valid))
    `N2A_ASSERT_ERROR(boot_mux_fault_holds_cpu, clk, rst,
                      (owner_Q1H == BOOT_FAULT) |-> !cpu_run)
    `N2A_ASSERT_ERROR(boot_mux_dma_address_aligned, clk, rst,
                      dma_accept |-> (dma_req_address[3:0] == 4'b0))
    // DMA never chains: it is admitted only with nothing pending, so every
    // DMA operation starts from an idle controller and a write completes on
    // ctrl_idle (the controller's other capture points serve the CPU side)
    `N2A_ASSERT_ERROR(boot_mux_dma_from_idle, clk, rst, dma_accept |-> ctrl_idle)
endmodule
