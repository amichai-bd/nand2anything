// Validate one received W header against the pinned manifest before any store.
// The framed receiver also checks the header/payload CRC before using valid.
module n2l_boot_dma_write_check (
    input  logic [1:0]  role,
    input  logic [15:0] seq_num,
    input  logic [31:0] generation,
    input  logic [31:0] offset,
    input  logic [15:0] length,
    input  logic [15:0] reserved,
    input  logic [31:0] firmware_len,
    input  logic [31:0] kernel_len,
    input  logic [31:0] dtb_len,
    input  logic [1:0]  expected_role,
    input  logic [15:0] expected_seq_num,
    input  logic        expected_seq_exhausted,
    input  logic [31:0] expected_generation,
    input  logic [31:0] expected_offset,
    output logic        valid,
    output logic [31:0] sdram_addr
);
    logic [31:0] role_base;
    logic [31:0] role_len;
    logic [31:0] role_max;
    logic        known_role;
    logic [32:0] absolute_end;

    always_comb begin
        role_base = 32'b0;
        role_len = 32'b0;
        role_max = 32'b0;
        known_role = 1'b1;
        case (role)
            2'd0: begin
                role_base = n2l_pkg::N2L_FIRMWARE_BASE_ADDR;
                role_len = firmware_len;
                role_max = 32'(n2l_pkg::N2L_FIRMWARE_SIZE_BYTES);
            end
            2'd1: begin
                role_base = n2l_pkg::N2L_KERNEL_BASE_ADDR;
                role_len = kernel_len;
                role_max = 32'(n2l_pkg::N2L_KERNEL_SIZE_BYTES);
            end
            2'd2: begin
                role_base = n2l_pkg::N2L_DTB_BASE_ADDR;
                role_len = dtb_len;
                role_max = 32'(n2l_pkg::N2L_DTB_SIZE_BYTES);
            end
            default: known_role = 1'b0;
        endcase
    end

    assign absolute_end = {1'b0, role_base} + {1'b0, offset} +
                          {{17{1'b0}}, length};
    assign valid = known_role &&
        (role_len != 32'b0) && (role_len <= role_max) &&
        (role == expected_role) && !expected_seq_exhausted &&
        (seq_num == expected_seq_num) &&
        (generation != 32'b0) && (generation == expected_generation) &&
        (reserved == 16'b0) && (offset == expected_offset) &&
        (offset[11:0] == 12'b0) &&
        (length != 16'b0) &&
        (length <= 16'(n2l_boot_dma_pkg::CHUNK_BYTES)) &&
        (offset <= role_len) &&
        ({16'b0, length} <= role_len - offset) &&
        ((length == 16'(n2l_boot_dma_pkg::CHUNK_BYTES)) ||
         ({16'b0, length} == role_len - offset)) &&
        ((role_base & 32'(n2l_boot_dma_pkg::LINE_BYTES - 1)) == 32'b0) &&
        (absolute_end <= {1'b0, n2l_pkg::N2L_RAM_BASE_ADDR} +
                         33'(n2l_boot_dma_pkg::SDRAM_BYTES));
    assign sdram_addr = valid ? role_base + offset : 32'b0;
endmodule
