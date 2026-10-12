// nand2linux memory bus (Q103H request, aligned Q105H response)
//----------------------------------------------------------
// 1. Route one core access to flat RAM or to the CLINT, PLIC, UART16550,
//    VGA text-console, or PS/2 device window.
// 2. Position write byte lanes and extract/sign-extend the read word.
// 3. Serve host MMIO with a one-cycle DONE/ERROR response; RAM is read-only
//    through the cache adapter. Unsupported host RAM writes answer ERROR.
// 4. Answer the core's fetch (Q101H) and data (Q102H) access checks so a
//    reserved-aperture access traps precisely before it is issued.
// 5. Decode the warm-reset supervisor window (N2L_N2L_WARM_RESET_BASE_ADDR,
//    256 B, wiki/src/nand2linux/reset/HAS.md) for data and host accesses,
//    refuse every host request with ERROR while `quiesce` is high, and
//    report `host_inflight` for the supervisor's producers_stopped term.
//----------------------------------------------------------
// The flat RAM is the N2L_RAM_BASE_ADDR window (0x8000_0000, Spike's
// DRAM_BASE, where OpenSBI and the kernel expect to live). The CLINT window
// (N2L_CLINT_BASE_ADDR, 64 KiB), the PLIC window (N2L_PLIC_BASE_ADDR,
// 4 MiB), the 16550 console window (N2L_UART16550_BASE_ADDR, 256 B), and
// the VGA text-console window (N2L_N2L_VGA_BASE_ADDR, 16 KiB) are
// decoded for data and host accesses and are not fetchable. The PS/2 window
// (N2L_N2L_PS2_BASE_ADDR, 256 B, input/HAS.md) is decoded for core data
// accesses only: the Q102H check admits exactly the legal aligned full-word
// accesses of n2l_pkg::ps2_access_is_legal and faults every other shape
// before it is issued (a rejected DATA read never pops), the bus presents
// one t_ps2_req per advancing legal Q103H access, and the host port answers
// ERROR for the whole window (deliberately unsupported: no host arbitration
// against the core's pop). Every other address, the rest of the MMIO
// aperture included, is unmapped: the core sees it as an access fault (causes
// 1/5/7) and the host port answers ERROR, the same physical-memory attributes
// the golden model applies (wiki/src/nand2linux/platform/HAS.md "Address map and devices").
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_bus
(
    input  logic                       clk,
    input  logic                       rst,

    // Access checks: combinational physical-memory-attribute decode of the
    // fetch word address and the load/store effective address
    input  logic [n2l_pkg::RV_ADDR_W-1:0] fetch_addr_Q100H,
    input  logic [n2l_pkg::RV_ADDR_W-1:0] data_addr_Q102H,
    // Q102H request metadata of the data access at data_addr_Q102H (the
    // PS/2 legality check): a store, a full-word width, the store word, an
    // lr/sc/amo slot, and the walker's PTE check owning the address
    input  logic                       data_write_Q102H,
    input  logic                       data_word_Q102H,
    input  logic [n2l_pkg::RV_XLEN-1:0] data_wr_data_Q102H,
    input  logic                       data_atomic_Q102H,
    input  logic                       data_pte_Q102H,
    output logic                       fetch_access_fault_Q101H,
    output logic                       data_access_fault_Q102H,
    // The Sv32 walker's own check of the PTE address it is about to read (a
    // word load): separate from the load/store check above, so the walker's
    // request never depends on that check's address mux
    input  logic [n2l_pkg::RV_ADDR_W-1:0] pte_addr_Q102H,
    output logic                       pte_access_fault_Q102H,

    input  logic                       ready_Q103H,  // response advance enable
    input  n2l_pkg::t_core2mem_req      mem_req_Q103H,
    input  logic                       mem_req_valid_Q103H,
    // Back-to-back admission (#304): this Q103H access is a device access
    // behind an unresolved older RAM access; it raises no device request
    // and no response (the core replays it)
    input  logic                       device_wait_Q103H,
    input  logic [n2l_pkg::RV_XLEN-1:0] ram_rd_word_Q105H,
    input  logic [n2l_pkg::RV_XLEN-1:0] clint_rd_word_Q104H,
    input  logic [n2l_pkg::RV_XLEN-1:0] plic_rd_word_Q104H,
    input  logic [n2l_pkg::RV_XLEN-1:0] uart_rd_word_Q104H,
    input  logic [n2l_pkg::RV_XLEN-1:0] vga_rd_word_Q104H,
    // PS/2 peripheral: its registered response word and error, valid
    // exactly while the Q104H slot is a PS/2 access, and the one-shot request
    input  logic [n2l_pkg::RV_XLEN-1:0] ps2_rd_word_Q104H,
    input  logic                       ps2_rd_error_Q104H,
    output n2l_pkg::t_ps2_req           ps2_req_Q103H,
    input  logic [n2l_pkg::RV_XLEN-1:0] warm_reset_rd_word_Q104H,
    // Shared host window and mailbox (n2l_hostwin): device windows
    // like the VGA RAM, read and written by the core and the host
    input  logic [n2l_pkg::RV_XLEN-1:0] hostwin_rd_word_Q104H,
    input  logic [n2l_pkg::RV_XLEN-1:0] mailbox_rd_word_Q104H,
    output n2l_pkg::t_mem_word_req      hostwin_req_Q103H,
    output n2l_pkg::t_mem_word_req      mailbox_req_Q103H,
    output n2l_pkg::t_mem_word_req      ram_req_Q103H,
    output logic [3:0]                 ram_read_byte_en_Q103H,
    output n2l_pkg::t_mem_word_req      clint_req_Q103H,
    output n2l_pkg::t_mem_word_req      plic_req_Q103H,
    output n2l_pkg::t_mem_word_req      uart_req_Q103H,
    output n2l_pkg::t_mem_word_req      vga_req_Q103H,
    output n2l_pkg::t_mem_word_req      warm_reset_req_Q103H,
    output n2l_pkg::t_core2mem_resp     mem_resp_Q105H,

    // Warm reset: host requests are refused (ERROR) while quiesced;
    // a host transaction is in flight (request presented or reply pending)
    input  logic                       quiesce,
    output logic                       host_inflight,

    input  n2l_pkg::t_host_mem_req      host_mem_req,
    // A host RAM read is answered by the data cache adapter when it
    // completes (coherent with dirty lines); the other windows next cycle
    input  logic [n2l_pkg::RV_XLEN-1:0] host_ram_rd_word,
    input  logic                       host_ram_rd_done,
    input  logic [n2l_pkg::RV_XLEN-1:0] host_clint_rd_word,
    input  logic [n2l_pkg::RV_XLEN-1:0] host_plic_rd_word,
    input  logic [n2l_pkg::RV_XLEN-1:0] host_uart_rd_word,
    input  logic [n2l_pkg::RV_XLEN-1:0] host_vga_rd_word,
    input  logic [n2l_pkg::RV_XLEN-1:0] host_warm_reset_rd_word,
    input  logic [n2l_pkg::RV_XLEN-1:0] host_hostwin_rd_word,
    input  logic [n2l_pkg::RV_XLEN-1:0] host_mailbox_rd_word,
    output n2l_pkg::t_mem_word_req      host_hostwin_req,
    output n2l_pkg::t_mem_word_req      host_mailbox_req,
    output n2l_pkg::t_mem_word_req      host_ram_req,
    output n2l_pkg::t_mem_word_req      host_clint_req,
    output n2l_pkg::t_mem_word_req      host_plic_req,
    output n2l_pkg::t_mem_word_req      host_uart_req,
    output n2l_pkg::t_mem_word_req      host_vga_req,
    output n2l_pkg::t_mem_word_req      host_warm_reset_req,
    output logic                       host_mem_req_ready,
    output n2l_pkg::t_host_mem_resp     host_mem_resp
);

    //----------------------------------------------------------
    // Address decode (window helpers live in n2l_pkg)
    //----------------------------------------------------------

    //----------------------------------------------------------
    // Access checks (fetch shares the Q100H/Q101H cycle with rv_if)
    //----------------------------------------------------------

    // A fetch outside RAM (the device windows included) is an instruction access
    // fault; a data access outside RAM and the device windows is a load/store
    // access fault, and so is a PS/2 window access of an illegal shape:
    // the core traps precisely and never issues it, so the peripheral sees
    // only legal requests and a rejected DATA read cannot pop
    logic                 data_ps2_Q102H;
    logic                 data_ps2_legal_Q102H;
    assign data_ps2_Q102H       = n2l_pkg::bus_addr_is_ps2(data_addr_Q102H);
    assign data_ps2_legal_Q102H = n2l_pkg::ps2_access_is_legal(data_addr_Q102H, data_write_Q102H,
                                                              data_word_Q102H, data_wr_data_Q102H,
                                                              data_atomic_Q102H, data_pte_Q102H);
    assign fetch_access_fault_Q101H = !n2l_pkg::bus_addr_is_ram(fetch_addr_Q100H);
    assign data_access_fault_Q102H =
        (n2l_pkg::bus_addr_is_unmapped(data_addr_Q102H) &&
         !n2l_pkg::mem_addr_in_region(data_addr_Q102H, n2l_pkg::N2L_N2L_WARM_RESET_BASE_ADDR,
                                    n2l_pkg::RV_ADDR_W'(n2l_pkg::N2L_N2L_WARM_RESET_SIZE_BYTES))) ||
        (data_ps2_Q102H && !data_ps2_legal_Q102H);
    // A PTE read is the data check of a word load with the PTE shape: the
    // PS/2 window rejects every PTE access (n2l_pkg::ps2_access_is_legal)
    assign pte_access_fault_Q102H =
        (n2l_pkg::bus_addr_is_unmapped(pte_addr_Q102H) &&
         !n2l_pkg::mem_addr_in_region(pte_addr_Q102H, n2l_pkg::N2L_N2L_WARM_RESET_BASE_ADDR,
                                    n2l_pkg::RV_ADDR_W'(n2l_pkg::N2L_N2L_WARM_RESET_SIZE_BYTES))) ||
        n2l_pkg::bus_addr_is_ps2(pte_addr_Q102H);

    //----------------------------------------------------------
    // Core access
    //----------------------------------------------------------

    logic                 core_ram_Q103H;
    logic                 core_clint_Q103H;
    logic                 core_plic_Q103H;
    logic                 core_uart_Q103H;
    logic                 core_vga_Q103H;
    logic                 core_ps2_Q103H;
    logic                 core_ps2_legal_Q103H;
    logic                 core_warm_reset_Q103H;
    logic                 core_read_Q103H;
    logic                 core_write_Q103H;
    logic                 core_rd_en_Q103H;
    logic                 core_wr_en_Q103H;
    n2l_pkg::t_mmio_access core_access_Q103H;
    n2l_pkg::t_mmio_access core_access_Q104H;
    logic [3:0]           core_byte_en_Q104H;
    logic                 core_is_signed_Q104H;
    logic                 core_ram_Q104H;
    logic                 core_clint_Q104H;
    logic                 core_plic_Q104H;
    logic                 core_uart_Q104H;
    logic                 core_vga_Q104H;
    logic                 core_ps2_Q104H;
    logic                 core_warm_reset_Q104H;
    logic                 core_hostwin_Q103H;
    logic                 core_mailbox_Q103H;
    logic                 core_hostwin_Q104H;
    logic                 core_mailbox_Q104H;
    logic                 core_mapped_Q103H;
    logic                 core_mapped_Q104H;
    logic [n2l_pkg::RV_XLEN-1:0] core_rd_word_Q104H;
    logic                 resp_valid_Q104H;
    logic                 resp_error_Q104H;

    // Window select for the valid core access (a device window only when
    // the access is not waiting behind an unresolved older RAM access)
    logic dev_req_valid_Q103H;
    assign dev_req_valid_Q103H = mem_req_valid_Q103H && !device_wait_Q103H;
    assign core_ram_Q103H   = mem_req_valid_Q103H && n2l_pkg::bus_addr_is_ram(mem_req_Q103H.address);
    assign core_clint_Q103H = dev_req_valid_Q103H && n2l_pkg::bus_addr_is_clint(mem_req_Q103H.address);
    assign core_plic_Q103H  = dev_req_valid_Q103H && n2l_pkg::bus_addr_is_plic(mem_req_Q103H.address);
    assign core_uart_Q103H  = dev_req_valid_Q103H && n2l_pkg::bus_addr_is_uart(mem_req_Q103H.address);
    assign core_vga_Q103H   = dev_req_valid_Q103H && n2l_pkg::bus_addr_is_vga(mem_req_Q103H.address);
    assign core_ps2_Q103H   = dev_req_valid_Q103H && n2l_pkg::bus_addr_is_ps2(mem_req_Q103H.address);
    assign core_warm_reset_Q103H = dev_req_valid_Q103H &&
                               n2l_pkg::mem_addr_in_region(mem_req_Q103H.address, n2l_pkg::N2L_N2L_WARM_RESET_BASE_ADDR,
                                                           n2l_pkg::RV_ADDR_W'(n2l_pkg::N2L_N2L_WARM_RESET_SIZE_BYTES));
    assign core_hostwin_Q103H = dev_req_valid_Q103H && n2l_pkg::bus_addr_is_hostwin(mem_req_Q103H.address);
    assign core_mailbox_Q103H = dev_req_valid_Q103H && n2l_pkg::bus_addr_is_mailbox(mem_req_Q103H.address);
    // The shared window is a device window the core reads and writes
    // like the VGA RAM; the mailbox likewise (its block ignores all but ACK)
    assign core_mapped_Q103H = core_ram_Q103H || core_clint_Q103H || core_plic_Q103H ||
                               core_uart_Q103H || core_vga_Q103H || core_ps2_Q103H || core_warm_reset_Q103H ||
                               core_hostwin_Q103H || core_mailbox_Q103H;
    assign core_mapped_Q104H = core_ram_Q104H || core_clint_Q104H || core_plic_Q104H ||
                               core_uart_Q104H || core_vga_Q104H || core_ps2_Q104H || core_warm_reset_Q104H ||
                               core_hostwin_Q104H || core_mailbox_Q104H;
    assign core_read_Q103H  = mem_req_Q103H.cmd == n2l_pkg::MEM_CMD_READ;
    assign core_write_Q103H = mem_req_Q103H.cmd == n2l_pkg::MEM_CMD_WRITE;
    assign core_rd_en_Q103H = core_ram_Q103H && core_read_Q103H;
    assign core_wr_en_Q103H = core_ram_Q103H && core_write_Q103H;

    // Lane positioning relative to base 0: the flat RAM is addressed by absolute word.
    assign core_access_Q103H = n2l_pkg::mmio_access_from_req(mem_req_Q103H.address,
                                                            mem_req_Q103H.wr_data,
                                                            mem_req_Q103H.byte_en, '0);

    assign ram_read_byte_en_Q103H  = core_rd_en_Q103H ? core_access_Q103H.byte_en : 4'b0;
    assign ram_req_Q103H.rd_en      = core_rd_en_Q103H;
    assign ram_req_Q103H.wr_en      = core_wr_en_Q103H;
    assign ram_req_Q103H.word_idx   = core_access_Q103H.local_addr >> 2;
    assign ram_req_Q103H.lane_wr_en = core_wr_en_Q103H ? core_access_Q103H.byte_en
                                                       : n2l_pkg::MEM_BYTE_EN_NONE;
    assign ram_req_Q103H.wr_word    = core_access_Q103H.wr_data;

    // The CLINT sees the same positioned lanes with a window-local word index
    assign clint_req_Q103H.rd_en      = core_clint_Q103H && core_read_Q103H;
    assign clint_req_Q103H.wr_en      = core_clint_Q103H && core_write_Q103H;
    assign clint_req_Q103H.word_idx   = n2l_pkg::mem_word_index(mem_req_Q103H.address,
                                                               n2l_pkg::N2L_CLINT_BASE_ADDR);
    assign clint_req_Q103H.lane_wr_en = clint_req_Q103H.wr_en ? core_access_Q103H.byte_en
                                                              : n2l_pkg::MEM_BYTE_EN_NONE;
    assign clint_req_Q103H.wr_word    = core_access_Q103H.wr_data;

    // The PLIC likewise; a read of its claim word is a claim, so rd_en is exact
    assign plic_req_Q103H.rd_en      = core_plic_Q103H && core_read_Q103H;
    assign plic_req_Q103H.wr_en      = core_plic_Q103H && core_write_Q103H;
    assign plic_req_Q103H.word_idx   = n2l_pkg::mem_word_index(mem_req_Q103H.address,
                                                              n2l_pkg::N2L_PLIC_BASE_ADDR);
    assign plic_req_Q103H.lane_wr_en = plic_req_Q103H.wr_en ? core_access_Q103H.byte_en
                                                            : n2l_pkg::MEM_BYTE_EN_NONE;
    assign plic_req_Q103H.wr_word    = core_access_Q103H.wr_data;

    // The UART's byte registers have read side effects (RBR pop, IIR and
    // LSR acknowledge), so its request carries the positioned lanes of a
    // read as well as of a write
    assign uart_req_Q103H.rd_en      = core_uart_Q103H && core_read_Q103H;
    assign uart_req_Q103H.wr_en      = core_uart_Q103H && core_write_Q103H;
    assign uart_req_Q103H.word_idx   = n2l_pkg::mem_word_index(mem_req_Q103H.address,
                                                              n2l_pkg::N2L_UART16550_BASE_ADDR);
    assign uart_req_Q103H.lane_wr_en = core_uart_Q103H ? core_access_Q103H.byte_en
                                                       : n2l_pkg::MEM_BYTE_EN_NONE;
    assign uart_req_Q103H.wr_word    = core_access_Q103H.wr_data;

    // The VGA window sees the positioned lanes with a window-local word
    // index (its registers and RAMs have no read side effects)
    assign vga_req_Q103H.rd_en      = core_vga_Q103H && core_read_Q103H;
    assign vga_req_Q103H.wr_en      = core_vga_Q103H && core_write_Q103H;
    assign vga_req_Q103H.word_idx   = n2l_pkg::mem_word_index(mem_req_Q103H.address,
                                                             n2l_pkg::N2L_N2L_VGA_BASE_ADDR);
    assign vga_req_Q103H.lane_wr_en = vga_req_Q103H.wr_en ? core_access_Q103H.byte_en
                                                          : n2l_pkg::MEM_BYTE_EN_NONE;
    assign vga_req_Q103H.wr_word    = core_access_Q103H.wr_data;

    // The PS/2 window (input/HAS.md "Outer adapter"): the request is
    // re-validated on the issued Q103H shape (the Q102H check already trapped
    // every illegal one) and presented as exactly one local request per
    // advancing access: `valid` carries ready_Q103H, so a core request held
    // through a response stall (ready_Q103H low) is accepted zero times and
    // two consecutive advancing requests are accepted twice. The peripheral's
    // ready is then always high (its single response slot drains under the
    // same ready_Q103H), so presentation is acceptance; DATA pops at that
    // edge and the registered response travels with the Q104H context.
    assign core_ps2_legal_Q103H = n2l_pkg::ps2_access_is_legal(mem_req_Q103H.address, core_write_Q103H,
                                                              mem_req_Q103H.byte_en == 4'hf,
                                                              mem_req_Q103H.wr_data, 1'b0, 1'b0);
    assign ps2_req_Q103H.valid        = core_ps2_Q103H && core_ps2_legal_Q103H && ready_Q103H && !rst;
    assign ps2_req_Q103H.write        = core_write_Q103H;
    assign ps2_req_Q103H.register_sel = n2l_pkg::ps2_register_select(mem_req_Q103H.address);
    assign ps2_req_Q103H.strobe       = mem_req_Q103H.byte_en;
    assign ps2_req_Q103H.wr_data      = mem_req_Q103H.wr_data;

    // The warm-reset supervisor window: positioned lanes, window-local
    // word index; its registers have no read side effects
    assign warm_reset_req_Q103H.rd_en      = core_warm_reset_Q103H && core_read_Q103H;
    assign warm_reset_req_Q103H.wr_en      = core_warm_reset_Q103H && core_write_Q103H;
    assign warm_reset_req_Q103H.word_idx   = n2l_pkg::mem_word_index(mem_req_Q103H.address,
                                                                n2l_pkg::N2L_N2L_WARM_RESET_BASE_ADDR);
    assign warm_reset_req_Q103H.lane_wr_en = warm_reset_req_Q103H.wr_en ? core_access_Q103H.byte_en
                                                                : n2l_pkg::MEM_BYTE_EN_NONE;
    assign warm_reset_req_Q103H.wr_word    = core_access_Q103H.wr_data;

    // The shared window and the mailbox see the positioned lanes with a
    // window-local word index (no read side effects)
    assign hostwin_req_Q103H.rd_en      = core_hostwin_Q103H && core_read_Q103H;
    assign hostwin_req_Q103H.wr_en      = core_hostwin_Q103H && core_write_Q103H;
    assign hostwin_req_Q103H.word_idx   = n2l_pkg::mem_word_index(mem_req_Q103H.address,
                                                                 n2l_pkg::N2L_N2L_HOSTWIN_BASE_ADDR);
    assign hostwin_req_Q103H.lane_wr_en = hostwin_req_Q103H.wr_en ? core_access_Q103H.byte_en
                                                                  : n2l_pkg::MEM_BYTE_EN_NONE;
    assign hostwin_req_Q103H.wr_word    = core_access_Q103H.wr_data;
    assign mailbox_req_Q103H.rd_en      = core_mailbox_Q103H && core_read_Q103H;
    assign mailbox_req_Q103H.wr_en      = core_mailbox_Q103H && core_write_Q103H;
    assign mailbox_req_Q103H.word_idx   = n2l_pkg::mem_word_index(mem_req_Q103H.address,
                                                                 n2l_pkg::N2L_N2L_MAILBOX_BASE_ADDR);
    assign mailbox_req_Q103H.lane_wr_en = mailbox_req_Q103H.wr_en ? core_access_Q103H.byte_en
                                                                  : n2l_pkg::MEM_BYTE_EN_NONE;
    assign mailbox_req_Q103H.wr_word    = core_access_Q103H.wr_data;

    // Word source for the staged access, then extraction and sign extension
    assign core_rd_word_Q104H = core_ram_Q104H    ? '0 :
                                core_clint_Q104H  ? clint_rd_word_Q104H :
                                core_plic_Q104H   ? plic_rd_word_Q104H :
                                core_uart_Q104H   ? uart_rd_word_Q104H :
                                core_vga_Q104H    ? vga_rd_word_Q104H :
                                core_ps2_Q104H ? ps2_rd_word_Q104H :
                                core_warm_reset_Q104H ? warm_reset_rd_word_Q104H :
                                core_hostwin_Q104H ? hostwin_rd_word_Q104H :
                                core_mailbox_Q104H ? mailbox_rd_word_Q104H : '0;
    n2l_pkg::t_mmio_access core_access_Q105H;
    logic [3:0] core_byte_en_Q105H;
    logic core_is_signed_Q105H, core_ram_Q105H, core_mapped_Q105H;
    logic [n2l_pkg::RV_XLEN-1:0] mmio_rd_word_Q105H;
    logic resp_valid_Q105H, resp_error_Q105H;
    logic [n2l_pkg::RV_XLEN-1:0] core_rd_word_Q105H;
    assign core_rd_word_Q105H = core_ram_Q105H ? ram_rd_word_Q105H : mmio_rd_word_Q105H;
    assign mem_resp_Q105H.rd_data = core_mapped_Q105H ?
        n2l_pkg::mmio_read_data_from_word(core_rd_word_Q105H, core_access_Q105H,
                                         core_byte_en_Q105H, core_is_signed_Q105H) : '0;
    assign mem_resp_Q105H.valid = resp_valid_Q105H;
    assign mem_resp_Q105H.error = resp_error_Q105H;
    `N2A_DFF_RST_EN(core_access_Q105H, core_access_Q104H, clk, ready_Q103H, rst, '0)
    `N2A_DFF_RST_EN(core_byte_en_Q105H, core_byte_en_Q104H, clk, ready_Q103H, rst, '0)
    `N2A_DFF_RST_EN(core_is_signed_Q105H, core_is_signed_Q104H, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(core_ram_Q105H, core_ram_Q104H, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(core_mapped_Q105H, core_mapped_Q104H, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(mmio_rd_word_Q105H, core_rd_word_Q104H, clk, ready_Q103H, rst, '0)
    `N2A_DFF_RST_EN(resp_valid_Q105H, resp_valid_Q104H, clk, ready_Q103H, rst, 1'b0)
    logic resp_error_Q105H_next;
    assign resp_error_Q105H_next = resp_error_Q104H || (core_ps2_Q104H && ps2_rd_error_Q104H);
    `N2A_DFF_RST_EN(resp_error_Q105H, resp_error_Q105H_next, clk, ready_Q103H, rst, 1'b0)

    // Q103H -> Q104H: the RAM/CLINT answer next cycle, the shaping context travels with them
    `N2A_DFF_RST_EN(core_access_Q104H, core_access_Q103H, clk, ready_Q103H, rst, '0)
    logic [3:0] core_byte_en_Q104H_next;
    assign core_byte_en_Q104H_next = mem_req_Q103H.byte_en;
    `N2A_DFF_RST_EN(core_byte_en_Q104H, core_byte_en_Q104H_next, clk, ready_Q103H, rst, '0)
    logic core_is_signed_Q104H_next;
    assign core_is_signed_Q104H_next = mem_req_Q103H.is_signed;
    `N2A_DFF_RST_EN(core_is_signed_Q104H, core_is_signed_Q104H_next, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(core_ram_Q104H, core_ram_Q103H, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(core_clint_Q104H, core_clint_Q103H, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(core_plic_Q104H, core_plic_Q103H, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(core_uart_Q104H, core_uart_Q103H, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(core_vga_Q104H, core_vga_Q103H, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(core_ps2_Q104H, core_ps2_Q103H, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(core_warm_reset_Q104H, core_warm_reset_Q103H, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(core_hostwin_Q104H, core_hostwin_Q103H, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(core_mailbox_Q104H, core_mailbox_Q103H, clk, ready_Q103H, rst, 1'b0)
    `N2A_DFF_RST_EN(resp_valid_Q104H, dev_req_valid_Q103H, clk, ready_Q103H, rst, 1'b0)
    // An access into unmapped space, or an illegal PS/2 shape that somehow
    // reached Q103H, is reported, not applied (no local request was raised)
    logic resp_error_Q104H_next;
    assign resp_error_Q104H_next = dev_req_valid_Q103H &&
                                      (!core_mapped_Q103H || (core_ps2_Q103H && !core_ps2_legal_Q103H));
    `N2A_DFF_RST_EN(resp_error_Q104H, resp_error_Q104H_next, clk, ready_Q103H, rst, 1'b0)

    //----------------------------------------------------------
    // Host / image-load access (VGA admission arbitrated, one-cycle MMIO response)
    //----------------------------------------------------------
    // The PS/2 window is deliberately NOT in host_mapped: the host arm
    // completes unconditionally in one cycle and could not arbitrate a DATA
    // pop against a core access in the same cycle, so every host command into
    // the window answers ERROR with no side effect (input/HAS.md).

    logic                 host_valid;
    logic                 host_admit;
    logic                 host_ram;
    logic                 host_clint;
    logic                 host_plic;
    logic                 host_uart;
    logic                 host_vga;
    logic                 host_warm_reset;
    logic                 host_hostwin;
    logic                 host_mailbox;
    logic                 host_mapped;
    n2l_pkg::t_mmio_access host_access;
    logic                 host_done_q;
    logic                 host_error_q;
    logic                 host_read_clint_q;
    logic                 host_read_plic_q;
    logic                 host_read_uart_q;
    logic                 host_read_vga_q;
    logic                 host_read_warm_reset_q;
    logic                 host_read_hostwin_q;
    logic                 host_read_mailbox_q;
    // An admitted request's ERROR reply (a refused, quiesced request also
    // answers ERROR through host_error_q but never counts as in flight)
    logic                 host_error_admitted_q;

    assign host_valid  = host_mem_req.cmd != n2l_pkg::MEM_CMD_NONE;
    // A quiesced host arm forwards nothing: the request is unmapped
    // for every window and answers ERROR
    // VGA has one held bus read latch. The core owns it both for a current
    // access and while its prior response is stalled. Do not ACK a host word
    // that the peripheral's core-priority selector would discard.
    assign host_admit  = host_valid && !quiesce && host_mem_req_ready;
    assign host_ram    = host_admit && n2l_pkg::bus_addr_is_ram(host_mem_req.address);
    assign host_clint  = host_admit && n2l_pkg::bus_addr_is_clint(host_mem_req.address);
    assign host_plic   = host_admit && n2l_pkg::bus_addr_is_plic(host_mem_req.address);
    assign host_uart   = host_admit && n2l_pkg::bus_addr_is_uart(host_mem_req.address);
    assign host_vga    = host_admit && n2l_pkg::bus_addr_is_vga(host_mem_req.address);
    assign host_warm_reset = host_admit && n2l_pkg::mem_addr_in_region(host_mem_req.address, n2l_pkg::N2L_N2L_WARM_RESET_BASE_ADDR,
                                                                   n2l_pkg::RV_ADDR_W'(n2l_pkg::N2L_N2L_WARM_RESET_SIZE_BYTES));
    assign host_hostwin = host_admit && n2l_pkg::bus_addr_is_hostwin(host_mem_req.address);
    assign host_mailbox = host_admit && n2l_pkg::bus_addr_is_mailbox(host_mem_req.address);
    // There is no host SDRAM writer. Never acknowledge a dropped write,
    // including a zero-byte mask; reset-time DV image loading is separate.
    // The shared window and the mailbox are device windows the host
    // reads and writes like the VGA RAM.
    assign host_mapped = (host_ram && (host_mem_req.cmd == n2l_pkg::MEM_CMD_READ)) ||
                         host_clint || host_plic || host_uart || host_vga || host_warm_reset ||
                         host_hostwin || host_mailbox;
    // Only admitted work counts: a STATUS/CAPABILITY poll refused while
    // quiesced must not hold the supervisor's drain term low
    assign host_inflight = host_admit || host_done_q || host_error_admitted_q || host_read_clint_q ||
                           host_read_plic_q || host_read_uart_q || host_read_vga_q || host_read_warm_reset_q ||
                           host_read_hostwin_q || host_read_mailbox_q;
    assign host_access = n2l_pkg::mmio_access_from_req(host_mem_req.address,
                                                      host_mem_req.wr_data,
                                                      host_mem_req.byte_en, '0);

    assign host_ram_req.rd_en      = host_ram && (host_mem_req.cmd == n2l_pkg::MEM_CMD_READ);
    assign host_ram_req.wr_en      = 1'b0;
    assign host_ram_req.word_idx   = host_access.local_addr >> 2;
    assign host_ram_req.lane_wr_en = n2l_pkg::MEM_BYTE_EN_NONE;
    assign host_ram_req.wr_word    = '0;

    // The host reaches the CLINT registers through the same window decode
    assign host_clint_req.rd_en      = host_clint && (host_mem_req.cmd == n2l_pkg::MEM_CMD_READ);
    assign host_clint_req.wr_en      = host_clint && (host_mem_req.cmd == n2l_pkg::MEM_CMD_WRITE);
    assign host_clint_req.word_idx   = n2l_pkg::mem_word_index(host_mem_req.address,
                                                              n2l_pkg::N2L_CLINT_BASE_ADDR);
    assign host_clint_req.lane_wr_en = host_clint_req.wr_en ? host_access.byte_en
                                                            : n2l_pkg::MEM_BYTE_EN_NONE;
    assign host_clint_req.wr_word    = host_access.wr_data;

    // And the PLIC registers (a host read of a claim word is a claim too)
    assign host_plic_req.rd_en      = host_plic && (host_mem_req.cmd == n2l_pkg::MEM_CMD_READ);
    assign host_plic_req.wr_en      = host_plic && (host_mem_req.cmd == n2l_pkg::MEM_CMD_WRITE);
    assign host_plic_req.word_idx   = n2l_pkg::mem_word_index(host_mem_req.address,
                                                             n2l_pkg::N2L_PLIC_BASE_ADDR);
    assign host_plic_req.lane_wr_en = host_plic_req.wr_en ? host_access.byte_en
                                                          : n2l_pkg::MEM_BYTE_EN_NONE;
    assign host_plic_req.wr_word    = host_access.wr_data;

    // And the UART registers, with the lanes of a read (a host read of RBR pops)
    assign host_uart_req.rd_en      = host_uart && (host_mem_req.cmd == n2l_pkg::MEM_CMD_READ);
    assign host_uart_req.wr_en      = host_uart && (host_mem_req.cmd == n2l_pkg::MEM_CMD_WRITE);
    assign host_uart_req.word_idx   = n2l_pkg::mem_word_index(host_mem_req.address,
                                                             n2l_pkg::N2L_UART16550_BASE_ADDR);
    assign host_uart_req.lane_wr_en = host_uart ? host_access.byte_en : n2l_pkg::MEM_BYTE_EN_NONE;
    assign host_uart_req.wr_word    = host_access.wr_data;

    // And the VGA window, answered the next cycle like the CLINT
    assign host_vga_req.rd_en      = host_vga && (host_mem_req.cmd == n2l_pkg::MEM_CMD_READ);
    assign host_vga_req.wr_en      = host_vga && (host_mem_req.cmd == n2l_pkg::MEM_CMD_WRITE);
    assign host_vga_req.word_idx   = n2l_pkg::mem_word_index(host_mem_req.address,
                                                            n2l_pkg::N2L_N2L_VGA_BASE_ADDR);
    assign host_vga_req.lane_wr_en = host_vga_req.wr_en ? host_access.byte_en
                                                        : n2l_pkg::MEM_BYTE_EN_NONE;
    assign host_vga_req.wr_word    = host_access.wr_data;

    // And the warm-reset supervisor window, answered the next cycle
    assign host_warm_reset_req.rd_en      = host_warm_reset && (host_mem_req.cmd == n2l_pkg::MEM_CMD_READ);
    assign host_warm_reset_req.wr_en      = host_warm_reset && (host_mem_req.cmd == n2l_pkg::MEM_CMD_WRITE);
    assign host_warm_reset_req.word_idx   = n2l_pkg::mem_word_index(host_mem_req.address,
                                                               n2l_pkg::N2L_N2L_WARM_RESET_BASE_ADDR);
    assign host_warm_reset_req.lane_wr_en = host_warm_reset_req.wr_en ? host_access.byte_en
                                                              : n2l_pkg::MEM_BYTE_EN_NONE;
    assign host_warm_reset_req.wr_word    = host_access.wr_data;
    assign host_mem_req_ready = quiesce || !n2l_pkg::bus_addr_is_vga(host_mem_req.address) ||
        !(core_vga_Q103H || (core_vga_Q104H && !ready_Q103H));

    assign host_hostwin_req.rd_en      = host_hostwin && (host_mem_req.cmd == n2l_pkg::MEM_CMD_READ);
    assign host_hostwin_req.wr_en      = host_hostwin && (host_mem_req.cmd == n2l_pkg::MEM_CMD_WRITE);
    assign host_hostwin_req.word_idx   = n2l_pkg::mem_word_index(host_mem_req.address,
                                                                n2l_pkg::N2L_N2L_HOSTWIN_BASE_ADDR);
    assign host_hostwin_req.lane_wr_en = host_hostwin_req.wr_en ? host_access.byte_en
                                                                : n2l_pkg::MEM_BYTE_EN_NONE;
    assign host_hostwin_req.wr_word    = host_access.wr_data;
    assign host_mailbox_req.rd_en      = host_mailbox && (host_mem_req.cmd == n2l_pkg::MEM_CMD_READ);
    assign host_mailbox_req.wr_en      = host_mailbox && (host_mem_req.cmd == n2l_pkg::MEM_CMD_WRITE);
    assign host_mailbox_req.word_idx   = n2l_pkg::mem_word_index(host_mem_req.address,
                                                                n2l_pkg::N2L_N2L_MAILBOX_BASE_ADDR);
    assign host_mailbox_req.lane_wr_en = host_mailbox_req.wr_en ? host_access.byte_en
                                                                : n2l_pkg::MEM_BYTE_EN_NONE;
    assign host_mailbox_req.wr_word    = host_access.wr_data;

    // Host reads return the raw word; the host protocol owns any extraction
    assign host_mem_resp.status  = (host_done_q || host_ram_rd_done) ? n2l_pkg::HOST_MEM_STATUS_DONE :
                                   host_error_q                     ? n2l_pkg::HOST_MEM_STATUS_ERROR :
                                                                      n2l_pkg::HOST_MEM_STATUS_IDLE;
    assign host_mem_resp.rd_data = host_ram_rd_done   ? host_ram_rd_word :
                                   host_read_clint_q ? host_clint_rd_word :
                                   host_read_plic_q  ? host_plic_rd_word :
                                   host_read_uart_q  ? host_uart_rd_word :
                                   host_read_vga_q   ? host_vga_rd_word :
                                   host_read_warm_reset_q ? host_warm_reset_rd_word :
                                   host_read_hostwin_q ? host_hostwin_rd_word :
                                   host_read_mailbox_q ? host_mailbox_rd_word : '0;

    // A RAM read completes through the cache adapter, everything else next cycle
    logic host_done_q_next;
    assign host_done_q_next = host_mapped && !host_ram_req.rd_en;
    `N2A_DFF_RST(host_done_q, host_done_q_next, clk, rst)
    logic host_error_q_next;
    assign host_error_q_next = host_valid && host_mem_req_ready && !host_mapped;
    `N2A_DFF_RST(host_error_q, host_error_q_next, clk, rst)
    logic host_read_clint_q_next;
    assign host_read_clint_q_next = host_clint_req.rd_en;
    `N2A_DFF_RST(host_read_clint_q, host_read_clint_q_next, clk, rst)
    logic host_read_plic_q_next;
    assign host_read_plic_q_next = host_plic_req.rd_en;
    `N2A_DFF_RST(host_read_plic_q, host_read_plic_q_next, clk, rst)
    logic host_read_uart_q_next;
    assign host_read_uart_q_next = host_uart_req.rd_en;
    `N2A_DFF_RST(host_read_uart_q, host_read_uart_q_next, clk, rst)
    logic host_read_vga_q_next;
    assign host_read_vga_q_next = host_vga_req.rd_en;
    `N2A_DFF_RST(host_read_vga_q, host_read_vga_q_next, clk, rst)
    logic host_read_hostwin_q_next;
    assign host_read_hostwin_q_next = host_hostwin_req.rd_en;
    `N2A_DFF_RST(host_read_hostwin_q, host_read_hostwin_q_next, clk, rst)
    logic host_read_mailbox_q_next;
    assign host_read_mailbox_q_next = host_mailbox_req.rd_en;
    `N2A_DFF_RST(host_read_mailbox_q, host_read_mailbox_q_next, clk, rst)
    logic host_read_warm_reset_q_next;
    assign host_read_warm_reset_q_next = host_warm_reset_req.rd_en;
    `N2A_DFF_RST(host_read_warm_reset_q, host_read_warm_reset_q_next, clk, rst)
    logic host_error_admitted_q_next;
    assign host_error_admitted_q_next = host_admit && !host_mapped;
    `N2A_DFF_RST(host_error_admitted_q, host_error_admitted_q_next, clk, rst)

    //----------------------------------------------------------
    // Assertions
    //----------------------------------------------------------

    `N2A_ASSERT_ERROR_KNOWN(n2l_bus_resp_valid_known, clk, rst, resp_valid_Q104H)
    // A device wait names a valid non-RAM access (#304)
    `N2A_ASSERT_ERROR(n2l_bus_device_wait_not_ram, clk, rst,
                 device_wait_Q103H |-> (mem_req_valid_Q103H && !n2l_pkg::bus_addr_is_ram(mem_req_Q103H.address)))

    `N2A_ASSERT_ERROR_NEVER(n2l_bus_no_dual_core_access, clk, rst,
                       core_rd_en_Q103H && core_wr_en_Q103H)
    // One access lands in exactly one window
    `N2A_ASSERT_ERROR_NEVER(n2l_bus_core_window_overlap, clk, rst,
                       (core_ram_Q103H && core_clint_Q103H) || (core_ram_Q103H && core_plic_Q103H) ||
                       (core_clint_Q103H && core_plic_Q103H) ||
                       (core_uart_Q103H && (core_ram_Q103H || core_clint_Q103H || core_plic_Q103H)) ||
                       (core_vga_Q103H && (core_ram_Q103H || core_clint_Q103H || core_plic_Q103H ||
                                           core_uart_Q103H)) ||
                       (core_ps2_Q103H && (core_ram_Q103H || core_clint_Q103H || core_plic_Q103H ||
                                           core_uart_Q103H || core_vga_Q103H)) ||
                       (core_warm_reset_Q103H && (core_ram_Q103H || core_clint_Q103H || core_plic_Q103H ||
                                                 core_uart_Q103H || core_vga_Q103H || core_ps2_Q103H)))

    // The Q102H check admits only legal PS/2 shapes, so every issued PS/2
    // request is legal and the peripheral never reports a local error
    `N2A_ASSERT_ERROR(n2l_bus_core_ps2_request_is_legal, clk, rst,
                 core_ps2_Q103H |-> core_ps2_legal_Q103H)
    `N2A_ASSERT_ERROR(n2l_bus_ps2_response_not_error, clk, rst,
                 core_ps2_Q104H |-> !ps2_rd_error_Q104H)
    // Exactly one local request per advancing legal access: never while the
    // response is held, never for another window, never a host request
    `N2A_ASSERT_ERROR(n2l_bus_ps2_request_is_advancing_core_access, clk, rst,
                 ps2_req_Q103H.valid |-> (core_ps2_Q103H && ready_Q103H && (ps2_req_Q103H.strobe == 4'hf)))
    // A quiesced host arm forwards nothing, and only admitted work is
    // ever in flight (a refused poll never delays the drain)
    `N2A_ASSERT_ERROR_NEVER(n2l_bus_host_forward_while_quiesced, clk, rst, quiesce && host_mapped)
    `N2A_ASSERT_ERROR(n2l_bus_host_inflight_is_admitted, clk, rst,
                 host_inflight |-> (host_admit || $past(host_admit)))

    `N2A_ASSERT_ERROR(n2l_bus_rd_data_known_when_valid, clk, rst,
                 (resp_valid_Q105H && !resp_error_Q105H) |->
                     !$isunknown(mem_resp_Q105H.rd_data))

    // The core checks every address in Q102H and traps instead of issuing, so
    // a core request into unmapped space (a bus error) must never arrive
    `N2A_ASSERT_ERROR(n2l_bus_core_request_is_mapped, clk, rst,
                 dev_req_valid_Q103H |-> core_mapped_Q103H)

endmodule
