// Type-only package of the boot path's SoC-side state: the boot SDRAM owner,
// the boot UART handoff and the boot DMA epoch records. It declares no
// constants, so closures that compile only these blocks gain no
// unused-parameter lint; the boot DMA engine's protocol constants, functions
// and records stay in n2l_boot_dma_pkg (RTL BKM "Types and shared constants
// live in packages").
package n2l_boot_types_pkg;
    // n2l_boot_dma_epoch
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
    } t_boot_dma_epoch_state;

    // n2l_boot_sdram_mux
    typedef enum logic [1:0] {
        BOOT_DMA,
        BOOT_DRAIN,
        BOOT_CPU,
        BOOT_FAULT
    } t_boot_sdram_owner;

    // n2l_boot_uart_handoff
    typedef enum logic [2:0] {
        WAIT_I, SEND_ID, WAIT_B, SEND_ACK, WAIT_DRAIN, FAST, FAILED
    } t_boot_uart_handoff_state;
endpackage
