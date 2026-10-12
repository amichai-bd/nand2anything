// Cached-profile RV CPU shared package.
// Owns early architectural constants, memory-map constants, enums, structs,
// and helper functions used by RTL, DV, SW-facing specs, and later FPGA flows.

package n2l_pkg;

    parameter int RV_XLEN = 32;
    parameter int RV_INSN_W = 32;
    parameter int RV_ADDR_W = 32;
    parameter int RV_REG_COUNT = 32;
    parameter int RV_REG_IDX_W = $clog2(RV_REG_COUNT);

    // Register x0 is hardwired to zero by the register-file baseline.
    parameter logic [RV_REG_IDX_W-1:0] RV_REG_ZERO = '0;
    parameter logic [RV_ADDR_W-1:0] RV_RESET_PC = 32'h0000_0000;

    // BEGIN GENERATED MEMORY MAP
    // Transferred upstream-generated values (originally generated from the map at sha256 690a80c0268db13ec95c3506f1f248dbffd2b1dc4131479994d8dca11bf49630), verified against cfg/memory_map.yaml (sha256 65f639731d2d79e282f80859a8179af3e481116163086bd28f621bce0b2cb01c) by src/nand2linux/tools/tests/test_memory_map_consumers.py (validation, not generation: no generator exists in this repository); do not edit by hand.
    parameter int N2L_IMEM_SIZE_BYTES = 32'h0001_0000; // cfg: regions.imem.size
    parameter int N2L_DMEM_SIZE_BYTES = 32'h0001_0000; // cfg: regions.dmem.size
    parameter int N2L_IMEM_SIZE_WORDS = N2L_IMEM_SIZE_BYTES / 4;
    parameter int N2L_DMEM_SIZE_WORDS = N2L_DMEM_SIZE_BYTES / 4;
    parameter int N2L_IMEM_WORD_IDX_W = $clog2(N2L_IMEM_SIZE_WORDS);
    parameter int N2L_DMEM_WORD_IDX_W = $clog2(N2L_DMEM_SIZE_WORDS);
    parameter logic [RV_ADDR_W-1:0] N2L_IMEM_BASE_ADDR = 32'h0000_0000; // cfg: regions.imem.base
    parameter logic [RV_ADDR_W-1:0] N2L_DMEM_BASE_ADDR = 32'h1000_0000; // cfg: regions.dmem.base
    parameter logic [RV_ADDR_W-1:0] N2L_MMIO_BASE_ADDR = 32'h2000_0000; // cfg: regions.mmio.base
    parameter int N2L_MMIO_SIZE_BYTES = 32'h0001_0000; // cfg: regions.mmio.size
    parameter logic [RV_ADDR_W-1:0] N2L_UART_CTRL_BASE_ADDR = 32'h2000_0000; // cfg: regions.uart_ctrl.base
    parameter int N2L_UART_CTRL_SIZE_BYTES = 32'h0000_0100; // cfg: regions.uart_ctrl.size
    parameter logic [RV_ADDR_W-1:0] N2L_VGA_TEXT_BASE_ADDR = 32'h2000_1000; // cfg: regions.vga_text.base
    parameter int N2L_VGA_TEXT_SIZE_BYTES = 32'h0000_1000; // cfg: regions.vga_text.size
    parameter logic [RV_ADDR_W-1:0] N2L_VGA_FONT_BASE_ADDR = 32'h2000_2000; // cfg: regions.vga_font.base
    parameter int N2L_VGA_FONT_SIZE_BYTES = 32'h0000_1000; // cfg: regions.vga_font.size
    parameter int N2L_VGA_TEXT_SIZE_WORDS = N2L_VGA_TEXT_SIZE_BYTES / 4;
    parameter int N2L_VGA_FONT_SIZE_WORDS = N2L_VGA_FONT_SIZE_BYTES / 4;
    parameter int N2L_VGA_BYTE_IDX_W = $clog2(N2L_VGA_TEXT_SIZE_BYTES);
    parameter int N2L_VGA_WORD_IDX_W = $clog2(N2L_VGA_TEXT_SIZE_WORDS);
    parameter int N2L_VGA_TEXT_COLS = 80; // cfg: registers.vga.text_columns
    parameter int N2L_VGA_TEXT_ROWS = 30; // cfg: registers.vga.text_rows
    parameter int N2L_VGA_GLYPH_WIDTH = 8; // cfg: registers.vga.glyph_width
    parameter int N2L_VGA_GLYPH_HEIGHT = 16; // cfg: registers.vga.glyph_height
    parameter int N2L_VGA_FONT_GLYPHS = 256; // cfg: registers.vga.glyph_count
    parameter int N2L_VGA_TEXT_VISIBLE_BYTES = N2L_VGA_TEXT_COLS * N2L_VGA_TEXT_ROWS;
    parameter int N2L_VGA_H_VISIBLE = 640; // cfg: registers.vga.timing.h_visible
    parameter int N2L_VGA_H_FRONT_PORCH = 16; // cfg: registers.vga.timing.h_front_porch
    parameter int N2L_VGA_H_SYNC = 96; // cfg: registers.vga.timing.h_sync
    parameter int N2L_VGA_H_BACK_PORCH = 48; // cfg: registers.vga.timing.h_back_porch
    parameter int N2L_VGA_H_TOTAL = N2L_VGA_H_VISIBLE + N2L_VGA_H_FRONT_PORCH +
                                     N2L_VGA_H_SYNC + N2L_VGA_H_BACK_PORCH;
    parameter int N2L_VGA_V_VISIBLE = 480; // cfg: registers.vga.timing.v_visible
    parameter int N2L_VGA_V_FRONT_PORCH = 10; // cfg: registers.vga.timing.v_front_porch
    parameter int N2L_VGA_V_SYNC = 2; // cfg: registers.vga.timing.v_sync
    parameter int N2L_VGA_V_BACK_PORCH = 33; // cfg: registers.vga.timing.v_back_porch
    parameter int N2L_VGA_V_TOTAL = N2L_VGA_V_VISIBLE + N2L_VGA_V_FRONT_PORCH +
                                     N2L_VGA_V_SYNC + N2L_VGA_V_BACK_PORCH;

    // Word-aligned device offsets within the MMIO aperture.
    parameter logic [31:0] MMIO_STATUS_OFFSET = 32'h0000_0000; // cfg: registers.uart_ctrl.offsets.status
    parameter logic [31:0] MMIO_CONTROL_OFFSET = 32'h0000_0004; // cfg: registers.uart_ctrl.offsets.control
    parameter logic [31:0] MMIO_RX_DATA_OFFSET = 32'h0000_0008; // cfg: registers.uart_ctrl.offsets.rx_data
    parameter logic [31:0] MMIO_TX_DATA_OFFSET = 32'h0000_000c; // cfg: registers.uart_ctrl.offsets.tx_data
    parameter logic [31:0] MMIO_DEBUG_ADDR_OFFSET = 32'h0000_0010; // cfg: registers.uart_ctrl.offsets.debug_addr
    parameter logic [31:0] MMIO_DEBUG_DATA_OFFSET = 32'h0000_0014; // cfg: registers.uart_ctrl.offsets.debug_data
    parameter logic [31:0] MMIO_HEX0_OFFSET = 32'h0000_0020; // cfg: registers.board.offsets.hex0
    parameter logic [31:0] MMIO_HEX1_OFFSET = 32'h0000_0024; // cfg: registers.board.offsets.hex1
    parameter logic [31:0] MMIO_HEX2_OFFSET = 32'h0000_0028; // cfg: registers.board.offsets.hex2
    parameter logic [31:0] MMIO_HEX3_OFFSET = 32'h0000_002c; // cfg: registers.board.offsets.hex3
    parameter logic [31:0] MMIO_HEX4_OFFSET = 32'h0000_0030; // cfg: registers.board.offsets.hex4
    parameter logic [31:0] MMIO_HEX5_OFFSET = 32'h0000_0034; // cfg: registers.board.offsets.hex5
    parameter logic [31:0] MMIO_LEDR_OFFSET = 32'h0000_0038; // cfg: registers.board.offsets.ledr
    parameter logic [31:0] MMIO_SW_OFFSET = 32'h0000_003c; // cfg: registers.board.offsets.switches
    parameter logic [31:0] MMIO_JOYSTICK_X_OFFSET = 32'h0000_0058; // cfg: registers.board.offsets.joystick_x
    parameter logic [31:0] MMIO_JOYSTICK_Y_OFFSET = 32'h0000_005c; // cfg: registers.board.offsets.joystick_y
    parameter logic [31:0] MMIO_JOYSTICK_STATUS_OFFSET = 32'h0000_0060; // cfg: registers.board.offsets.joystick_status
    parameter logic [31:0] MMIO_KEY_OFFSET = 32'h0000_0040; // cfg: registers.board.offsets.keys
    parameter logic [31:0] MMIO_VGA_TEXT_COLOR_OFFSET = 32'h0000_0044; // cfg: registers.board.offsets.vga_text_color
    parameter logic [31:0] MMIO_VGA_STATUS_OFFSET = 32'h0000_0048; // cfg: registers.board.offsets.vga_status
    parameter logic [31:0] MMIO_PS2_DATA_OFFSET = 32'h0000_004c; // cfg: registers.board.offsets.ps2_data
    parameter logic [31:0] MMIO_PS2_STATUS_OFFSET = 32'h0000_0050; // cfg: registers.board.offsets.ps2_status
    parameter logic [31:0] MMIO_PS2_CONTROL_OFFSET = 32'h0000_0054; // cfg: registers.board.offsets.ps2_control
    // Writable/readable masks force reserved register bits to zero.
    parameter int          UART_APPLICATION_INPUT_FIFO_DEPTH = 16; // cfg: registers.uart_ctrl.application_input.fifo_depth
    parameter int          UART_APPLICATION_INPUT_COUNT_W = $clog2(UART_APPLICATION_INPUT_FIFO_DEPTH + 1);
    parameter logic [31:0] MMIO_UART_STATUS_RD_MASK = 32'h0000_03f5; // cfg: registers.uart_ctrl.read_masks.status
    parameter int          MMIO_UART_STATUS_INPUT_READY_BIT = 0; // cfg: registers.uart_ctrl.application_input.status_fields.ready
    parameter int          MMIO_UART_STATUS_INPUT_FULL_BIT = 2; // cfg: registers.uart_ctrl.application_input.status_fields.full
    parameter int          MMIO_UART_STATUS_INPUT_COUNT_LSB = 4; // cfg: registers.uart_ctrl.application_input.status_fields.count
    parameter int          MMIO_UART_STATUS_INPUT_OVERFLOW_BIT = 9; // cfg: registers.uart_ctrl.application_input.status_fields.overflow_seen
    parameter logic [31:0] MMIO_UART_RX_DATA_RD_MASK = 32'h0000_00ff; // cfg: registers.uart_ctrl.read_masks.rx_data
    parameter logic [31:0] MMIO_UART_CONTROL_WR_MASK = 32'h0000_0003; // cfg: registers.uart_ctrl.write_masks.control
    parameter int          MMIO_UART_CONTROL_CLEAR_RX_BIT = 0; // cfg: registers.uart_ctrl.application_input.control_fields.clear_rx
    parameter int          MMIO_UART_CONTROL_CLEAR_ERRORS_BIT = 1; // cfg: registers.uart_ctrl.application_input.control_fields.clear_errors
    parameter logic [31:0] MMIO_JOYSTICK_X_RD_MASK = 32'h0000_0fff; // cfg: registers.board.read_masks.joystick_x
    parameter logic [31:0] MMIO_JOYSTICK_Y_RD_MASK = 32'h0000_0fff; // cfg: registers.board.read_masks.joystick_y
    parameter logic [31:0] MMIO_JOYSTICK_STATUS_RD_MASK = 32'h0000_0001; // cfg: registers.board.read_masks.joystick_status
    parameter logic [31:0] MMIO_HEX_WR_MASK = 32'h0000_00ff; // cfg: registers.board.write_masks.hex0_hex5
    parameter logic [31:0] MMIO_LEDR_WR_MASK = 32'h0000_03ff; // cfg: registers.board.write_masks.ledr
    parameter logic [31:0] MMIO_VGA_TEXT_COLOR_WR_MASK = 32'h0000_00ff; // cfg: registers.board.write_masks.vga_text_color
    parameter logic [31:0] MMIO_VGA_STATUS_RD_MASK = 32'h0000_0007; // cfg: registers.board.read_masks.vga_status
    parameter int MMIO_VGA_STATUS_VISIBLE_BIT = 0; // cfg: registers.vga.status_bits.visible
    parameter int MMIO_VGA_STATUS_HBLANK_BIT = 1; // cfg: registers.vga.status_bits.hblank
    parameter int MMIO_VGA_STATUS_VBLANK_BIT = 2; // cfg: registers.vga.status_bits.vblank
    parameter int          PS2_FIFO_DEPTH = 8; // cfg: registers.board.ps2.fifo_depth
    parameter logic [31:0] MMIO_PS2_DATA_RD_MASK = 32'h0000_03ff; // cfg: registers.board.read_masks.ps2_data
    parameter int          MMIO_PS2_DATA_PARITY_ERROR_BIT = 8; // cfg: registers.board.ps2.data_fields.parity_error
    parameter int          MMIO_PS2_DATA_FRAME_ERROR_BIT = 9; // cfg: registers.board.ps2.data_fields.frame_error
    parameter logic [31:0] MMIO_PS2_STATUS_RD_MASK = 32'h0000_0fff; // cfg: registers.board.read_masks.ps2_status
    parameter int          MMIO_PS2_STATUS_VALID_BIT = 0; // cfg: registers.board.ps2.status_fields.valid
    parameter int          MMIO_PS2_STATUS_EMPTY_BIT = 1; // cfg: registers.board.ps2.status_fields.empty
    parameter int          MMIO_PS2_STATUS_FULL_BIT = 2; // cfg: registers.board.ps2.status_fields.full
    parameter int          MMIO_PS2_STATUS_COUNT_LSB = 3; // cfg: registers.board.ps2.status_fields.fifo_count
    parameter int          MMIO_PS2_STATUS_OVERFLOW_BIT = 7; // cfg: registers.board.ps2.status_fields.overflow_seen
    parameter int          MMIO_PS2_STATUS_PARITY_ERROR_BIT = 8; // cfg: registers.board.ps2.status_fields.parity_error_seen
    parameter int          MMIO_PS2_STATUS_FRAME_ERROR_BIT = 9; // cfg: registers.board.ps2.status_fields.frame_error_seen
    parameter int          MMIO_PS2_STATUS_ERROR_BIT = 10; // cfg: registers.board.ps2.status_fields.error_seen
    parameter int          MMIO_PS2_STATUS_CLOCK_ACTIVITY_BIT = 11; // cfg: registers.board.ps2.status_fields.clock_activity_seen
    parameter logic [31:0] MMIO_PS2_CONTROL_RD_MASK = 32'h0000_0001; // cfg: registers.board.read_masks.ps2_control
    parameter logic [31:0] MMIO_PS2_CONTROL_WR_MASK = 32'h0000_0007; // cfg: registers.board.write_masks.ps2_control
    parameter int          MMIO_PS2_CONTROL_ENABLE_BIT = 0; // cfg: registers.board.ps2.control_fields.enable
    parameter int          MMIO_PS2_CONTROL_CLEAR_FIFO_BIT = 1; // cfg: registers.board.ps2.control_fields.clear_fifo
    parameter int          MMIO_PS2_CONTROL_CLEAR_ERRORS_BIT = 2; // cfg: registers.board.ps2.control_fields.clear_errors
    parameter logic [31:0] N2L_VGA_TEXT_COLOR_RESET = 32'h0000_00f4; // cfg: registers.board.reset_values.vga_text_color
    // CLINT device window (SiFive-compatible layout) and its register offsets.
    parameter logic [RV_ADDR_W-1:0] N2L_CLINT_BASE_ADDR = 32'h0200_0000; // cfg: regions.clint.base
    parameter int N2L_CLINT_SIZE_BYTES = 32'h0001_0000; // cfg: regions.clint.size
    parameter int N2L_CLINT_TIMEBASE_HZ = 12500000; // cfg: registers.clint.timebase_hz
    parameter logic [31:0] CLINT_MSIP_OFFSET = 32'h0000_0000; // cfg: registers.clint.offsets.msip
    parameter logic [31:0] CLINT_MTIMECMP_LO_OFFSET = 32'h0000_4000; // cfg: registers.clint.offsets.mtimecmp_lo
    parameter logic [31:0] CLINT_MTIMECMP_HI_OFFSET = 32'h0000_4004; // cfg: registers.clint.offsets.mtimecmp_hi
    parameter logic [31:0] CLINT_MTIME_LO_OFFSET = 32'h0000_bff8; // cfg: registers.clint.offsets.mtime_lo
    parameter logic [31:0] CLINT_MTIME_HI_OFFSET = 32'h0000_bffc; // cfg: registers.clint.offsets.mtime_hi
    parameter logic [31:0] CLINT_MSIP_WR_MASK = 32'h0000_0001; // cfg: registers.clint.write_masks.msip
    parameter logic [63:0] CLINT_MTIMECMP_RESET = 64'hffff_ffff_ffff_ffff; // cfg: registers.clint.reset_values.mtimecmp_hi/mtimecmp_lo
    parameter logic [63:0] CLINT_MTIME_RESET = 64'h0000_0000_0000_0000; // cfg: registers.clint.reset_values.mtime_hi/mtime_lo
    // PLIC device window (RISC-V PLIC 1.0 layout): sources 1..PLIC_SOURCE_COUNT, contexts 0 (hart 0 M) and 1 (hart 0 S).
    parameter logic [RV_ADDR_W-1:0] N2L_PLIC_BASE_ADDR = 32'h0c00_0000; // cfg: regions.plic.base
    parameter int N2L_PLIC_SIZE_BYTES = 32'h0040_0000; // cfg: regions.plic.size
    parameter int PLIC_SOURCE_COUNT = 7; // cfg: registers.plic.source_count
    parameter int PLIC_CONTEXT_COUNT = 2; // cfg: registers.plic.context_count
    parameter int PLIC_PRIORITY_MAX = 7; // cfg: registers.plic.priority_max
    parameter logic [31:0] PLIC_PRIORITY_BASE_OFFSET = 32'h0000_0000; // cfg: registers.plic.offsets.priority_base
    parameter logic [31:0] PLIC_PENDING_OFFSET = 32'h0000_1000; // cfg: registers.plic.offsets.pending
    parameter logic [31:0] PLIC_ENABLE_BASE_OFFSET = 32'h0000_2000; // cfg: registers.plic.offsets.enable_base
    parameter logic [31:0] PLIC_ENABLE_CONTEXT_STRIDE = 32'h0000_0080; // cfg: registers.plic.enable_context_stride
    parameter logic [31:0] PLIC_THRESHOLD_BASE_OFFSET = 32'h0020_0000; // cfg: registers.plic.offsets.threshold_base
    parameter logic [31:0] PLIC_CLAIM_COMPLETE_BASE_OFFSET = 32'h0020_0004; // cfg: registers.plic.offsets.claim_complete_base
    parameter logic [31:0] PLIC_CONTEXT_STRIDE = 32'h0000_1000; // cfg: registers.plic.context_stride
    // 16550 console UART device window (ns16550a, reg-shift 0): byte registers at base+0..7.
    parameter logic [RV_ADDR_W-1:0] N2L_UART16550_BASE_ADDR = 32'h1000_0000; // cfg: regions.uart16550.base
    parameter int N2L_UART16550_SIZE_BYTES = 32'h0000_0100; // cfg: regions.uart16550.size
    parameter int UART16550_FIFO_DEPTH = 16; // cfg: registers.uart16550.fifo_depth
    parameter int UART16550_CLOCK_HZ = 200000000; // cfg: registers.uart16550.clock_hz
    parameter logic [31:0] UART16550_RBR_THR_DLL_OFFSET = 32'h0000_0000; // cfg: registers.uart16550.offsets.rbr_thr_dll
    parameter logic [31:0] UART16550_IER_DLM_OFFSET = 32'h0000_0001; // cfg: registers.uart16550.offsets.ier_dlm
    parameter logic [31:0] UART16550_IIR_FCR_OFFSET = 32'h0000_0002; // cfg: registers.uart16550.offsets.iir_fcr
    parameter logic [31:0] UART16550_LCR_OFFSET = 32'h0000_0003; // cfg: registers.uart16550.offsets.lcr
    parameter logic [31:0] UART16550_MCR_OFFSET = 32'h0000_0004; // cfg: registers.uart16550.offsets.mcr
    parameter logic [31:0] UART16550_LSR_OFFSET = 32'h0000_0005; // cfg: registers.uart16550.offsets.lsr
    parameter logic [31:0] UART16550_MSR_OFFSET = 32'h0000_0006; // cfg: registers.uart16550.offsets.msr
    parameter logic [31:0] UART16550_SCR_OFFSET = 32'h0000_0007; // cfg: registers.uart16550.offsets.scr
    parameter logic [31:0] UART16550_RX_DIAG_OFFSET = 32'h0000_0008; // cfg: registers.uart16550.offsets.rx_diag
    parameter logic [31:0] UART16550_MUX_RX_DROPPED_OFFSET = 32'h0000_000c; // cfg: registers.uart16550.offsets.mux_rx_dropped
    // nand2linux flat RAM window (Spike DRAM_BASE) and the program windows inside it.
    // nand2linux VGA text-console device window (MAS_vga.md): control registers, character RAM, font RAM.
    parameter logic [RV_ADDR_W-1:0] N2L_N2L_VGA_BASE_ADDR = 32'h3000_0000; // cfg: regions.n2l_vga.base
    parameter int N2L_N2L_VGA_SIZE_BYTES = 32'h0000_4000; // cfg: regions.n2l_vga.size
    parameter logic [RV_ADDR_W-1:0] N2L_N2L_VGA_CTRL_BASE_ADDR = 32'h3000_0000; // cfg: regions.n2l_vga_ctrl.base
    parameter int N2L_N2L_VGA_CTRL_SIZE_BYTES = 32'h0000_1000; // cfg: regions.n2l_vga_ctrl.size
    parameter logic [RV_ADDR_W-1:0] N2L_N2L_VGA_TEXT_BASE_ADDR = 32'h3000_1000; // cfg: regions.n2l_vga_text.base
    parameter int N2L_N2L_VGA_TEXT_SIZE_BYTES = 32'h0000_1000; // cfg: regions.n2l_vga_text.size
    parameter logic [RV_ADDR_W-1:0] N2L_N2L_VGA_FONT_BASE_ADDR = 32'h3000_2000; // cfg: regions.n2l_vga_font.base
    parameter int N2L_N2L_VGA_FONT_SIZE_BYTES = 32'h0000_1000; // cfg: regions.n2l_vga_font.size
    parameter logic [31:0] N2L_VGA_CTRL_OFFSET = 32'h0000_0000; // cfg: registers.n2l_vga.offsets.n2l_vga_ctrl
    parameter logic [31:0] N2L_VGA_COLOR_OFFSET = 32'h0000_0004; // cfg: registers.n2l_vga.offsets.n2l_vga_color
    parameter logic [31:0] N2L_VGA_STATUS_OFFSET = 32'h0000_0008; // cfg: registers.n2l_vga.offsets.n2l_vga_status
    parameter logic [31:0] N2L_VGA_GEOMETRY_OFFSET = 32'h0000_000c; // cfg: registers.n2l_vga.offsets.n2l_vga_geometry
    parameter logic [31:0] N2L_VGA_CTRL_WR_MASK = 32'h0000_0001; // cfg: registers.n2l_vga.write_masks.n2l_vga_ctrl
    parameter logic [31:0] N2L_VGA_COLOR_WR_MASK = 32'h0000_00ff; // cfg: registers.n2l_vga.write_masks.n2l_vga_color
    parameter logic [31:0] N2L_VGA_STATUS_RD_MASK = 32'h0000_0007; // cfg: registers.n2l_vga.read_masks.n2l_vga_status
    parameter logic [31:0] N2L_VGA_CTRL_RESET = 32'h0000_0001; // cfg: registers.n2l_vga.reset_values.n2l_vga_ctrl
    parameter logic [31:0] N2L_VGA_COLOR_RESET = 32'h0000_0070; // cfg: registers.n2l_vga.reset_values.n2l_vga_color
    parameter int N2L_VGA_CTRL_ENABLE_BIT = 0; // cfg: registers.n2l_vga.ctrl_fields.enable
    parameter int N2L_VGA_GEOMETRY_COLUMNS_LSB = 0; // cfg: registers.n2l_vga.geometry_fields.columns
    parameter int N2L_VGA_GEOMETRY_ROWS_LSB = 8; // cfg: registers.n2l_vga.geometry_fields.rows
    parameter int N2L_VGA_GEOMETRY_GLYPH_WIDTH_LSB = 16; // cfg: registers.n2l_vga.geometry_fields.glyph_width
    parameter int N2L_VGA_GEOMETRY_GLYPH_HEIGHT_LSB = 24; // cfg: registers.n2l_vga.geometry_fields.glyph_height
    parameter logic [RV_ADDR_W-1:0] N2L_RAM_BASE_ADDR = 32'h8000_0000; // cfg: regions.ram.base
    parameter int N2L_RAM_SIZE_BYTES = 32'h0400_0000; // cfg: regions.ram.size
    parameter logic [RV_ADDR_W-1:0] N2L_N2L_TEXT_BASE_ADDR = 32'h8000_0000; // cfg: regions.n2l_text.base
    parameter int N2L_N2L_TEXT_SIZE_BYTES = 32'h0001_0000; // cfg: regions.n2l_text.size
    parameter logic [RV_ADDR_W-1:0] N2L_N2L_DATA_BASE_ADDR = 32'h8010_0000; // cfg: regions.n2l_data.base
    parameter int N2L_N2L_DATA_SIZE_BYTES = 32'h0001_0000; // cfg: regions.n2l_data.size
    // Device-tree blob window at the top of RAM: where the builder places nand2linux.dtb.
    parameter logic [RV_ADDR_W-1:0] N2L_DTB_BASE_ADDR = 32'h83ff_0000; // cfg: regions.dtb.base
    parameter int N2L_DTB_SIZE_BYTES = 32'h0001_0000; // cfg: regions.dtb.size
    // Firmware-image windows: OpenSBI fw_jump (FW_TEXT_START), the S-mode entry window it jumps to (FW_JUMP_ADDR: the kernel Image, or the payload's .text), and the payload data.
    parameter logic [RV_ADDR_W-1:0] N2L_FIRMWARE_BASE_ADDR = 32'h8020_0000; // cfg: regions.firmware.base
    parameter int N2L_FIRMWARE_SIZE_BYTES = 32'h0020_0000; // cfg: regions.firmware.size
    parameter logic [RV_ADDR_W-1:0] N2L_KERNEL_BASE_ADDR = 32'h8040_0000; // cfg: regions.kernel.base
    parameter int N2L_KERNEL_SIZE_BYTES = 32'h0200_0000; // cfg: regions.kernel.size
    parameter logic [RV_ADDR_W-1:0] N2L_PAYLOAD_DATA_BASE_ADDR = 32'h8240_0000; // cfg: regions.payload_data.base
    parameter int N2L_PAYLOAD_DATA_SIZE_BYTES = 32'h0001_0000; // cfg: regions.payload_data.size
    // Boot ROM overlay at the reset vector: the UART loader stub on the board, reserved in the device tree.
    parameter logic [RV_ADDR_W-1:0] N2L_BOOTROM_BASE_ADDR = 32'h8000_0000; // cfg: regions.bootrom.base
    parameter int N2L_BOOTROM_SIZE_BYTES = 32'h0000_1000; // cfg: regions.bootrom.size
    // nand2linux receive-only PS/2 keyboard device window (wiki/src/nand2linux/input/HAS.md): DATA/STATUS/CONTROL at the registers.board ps2 offsets above, level interrupt on the PLIC source below.
    parameter logic [RV_ADDR_W-1:0] N2L_N2L_PS2_BASE_ADDR = 32'h2000_0000; // cfg: regions.n2l_ps2.base
    parameter int N2L_N2L_PS2_SIZE_BYTES = 32'h0000_0100; // cfg: regions.n2l_ps2.size
    parameter int N2L_PS2_PLIC_SOURCE = 2; // cfg: registers.n2l_ps2.plic_source
    // Shared host window and its mailbox (wiki/src/nand2linux/hostbridge/HAS.md): 64 KiB of on-chip RAM the host and the core both read and write (a device window, never cached), the mailbox raises PLIC source 3.
    parameter logic [RV_ADDR_W-1:0] N2L_N2L_HOSTWIN_BASE_ADDR = 32'h2001_0000; // cfg: regions.n2l_hostwin.base
    parameter int N2L_N2L_HOSTWIN_SIZE_BYTES = 32'h0001_0000; // cfg: regions.n2l_hostwin.size
    parameter logic [RV_ADDR_W-1:0] N2L_N2L_MAILBOX_BASE_ADDR = 32'h2000_0200; // cfg: regions.n2l_mailbox.base
    parameter int N2L_N2L_MAILBOX_SIZE_BYTES = 32'h0000_0100; // cfg: regions.n2l_mailbox.size
    parameter int N2L_MAILBOX_PLIC_SOURCE = 3; // cfg: registers.n2l_mailbox.plic_source
    parameter logic [31:0] N2L_MAILBOX_CAPABILITY_OFFSET = 32'h0000_0000; // cfg: registers.n2l_mailbox.offsets.capability
    parameter logic [31:0] N2L_MAILBOX_STATUS_OFFSET = 32'h0000_0004; // cfg: registers.n2l_mailbox.offsets.status
    parameter logic [31:0] N2L_MAILBOX_SEQ_OFFSET = 32'h0000_0008; // cfg: registers.n2l_mailbox.offsets.seq
    parameter logic [31:0] N2L_MAILBOX_ACK_OFFSET = 32'h0000_000c; // cfg: registers.n2l_mailbox.offsets.ack
    parameter logic [31:0] N2L_MAILBOX_SIZE_OFFSET = 32'h0000_0010; // cfg: registers.n2l_mailbox.offsets.size
    parameter logic [31:0] N2L_MAILBOX_OFFSET_OFFSET = 32'h0000_0014; // cfg: registers.n2l_mailbox.offsets.offset
    parameter logic [31:0] N2L_MAILBOX_NAME_OFFSET = 32'h0000_0020; // cfg: registers.n2l_mailbox.offsets.name
    parameter logic [31:0] N2L_MAILBOX_SHA256_OFFSET = 32'h0000_0040; // cfg: registers.n2l_mailbox.offsets.sha256
    parameter logic [31:0] N2L_MAILBOX_CAPABILITY_VALUE = 32'h4d42_0100; // cfg: registers.n2l_mailbox.capability_value
    // Warm-reset supervisor window (wiki/src/nand2linux/reset/HAS.md), decoded by n2l_bus for the integrated candidate.
    parameter logic [RV_ADDR_W-1:0] N2L_N2L_WARM_RESET_BASE_ADDR = 32'h2000_0100; // cfg: regions.n2l_warm_reset.base
    parameter int N2L_N2L_WARM_RESET_SIZE_BYTES = 32'h0000_0100; // cfg: regions.n2l_warm_reset.size
    parameter logic [31:0] N2L_WARM_RESET_CAPABILITY_OFFSET = 32'h0000_0000; // cfg: registers.n2l_warm_reset.offsets.capability
    parameter logic [31:0] N2L_WARM_RESET_STATUS_OFFSET = 32'h0000_0004; // cfg: registers.n2l_warm_reset.offsets.status
    parameter logic [31:0] N2L_WARM_RESET_REQUEST_OFFSET = 32'h0000_0008; // cfg: registers.n2l_warm_reset.offsets.request
    parameter logic [31:0] N2L_WARM_RESET_REQUEST_KEY = 32'h5741_524d; // cfg: registers.n2l_warm_reset.request_key
    // END GENERATED MEMORY MAP

    // nand2linux platform reset PC: the flat RAM base (Spike DRAM_BASE, OpenSBI
    // FW_TEXT_START). `n2l_soc` passes it to `rv_cpu.RESET_PC`; the core-level
    // parameter default is `RV_RESET_PC`.
    parameter logic [RV_ADDR_W-1:0] N2L_RESET_PC = N2L_RAM_BASE_ADDR;

    // CLINT mtime source (`rv_clint.MTIME_SOURCE`): one tick per SoC clock, or
    // Spike's retire-indexed clock for golden-model compare runs (riscv-isa-sim
    // v1.1.0: INTERLEAVE / INSNS_PER_RTC_TICK = 5000 / 100 = 50 ticks per 5000
    // retired steps, wiki/src/nand2linux/platform/DV.md). Simulation-only.
    parameter int CLINT_MTIME_SOURCE_CLOCK = 0;
    parameter int CLINT_MTIME_SOURCE_RETIRE = 1;
    parameter int CLINT_RETIRE_TICK_STEPS = 5000;
    parameter logic [63:0] CLINT_RETIRE_TICK_INCREMENT = 64'd50;
    // Spike's interleave counts its five boot-ROM steps at 0x1000 (auipc, addi,
    // csrr mhartid, lw, jr) before the first DUT-visible retire (riscv/sim.cc
    // sim_t::step), so the retire-indexed counter starts at 5 and both sides
    // tick at the same DUT retire.
    parameter int CLINT_SPIKE_BOOT_ROM_STEPS = 5;

    // CSR addresses (RISC-V Privileged Architecture, ch. 3 machine level and
    // ch. 4 supervisor level). Address bits [11:10] == 2'b11 mark a read-only
    // CSR; bits [9:8] name the lowest privilege level that may access it
    // (00 U, 01 S, 11 M; "CSR Address Mapping Conventions").
    parameter logic [11:0] CSR_SSTATUS = 12'h100;
    parameter logic [11:0] CSR_SIE = 12'h104;
    parameter logic [11:0] CSR_STVEC = 12'h105;
    parameter logic [11:0] CSR_SCOUNTEREN = 12'h106;
    parameter logic [11:0] CSR_SENVCFG = 12'h10a;
    parameter logic [11:0] CSR_SSCRATCH = 12'h140;
    parameter logic [11:0] CSR_SEPC = 12'h141;
    parameter logic [11:0] CSR_SCAUSE = 12'h142;
    parameter logic [11:0] CSR_STVAL = 12'h143;
    parameter logic [11:0] CSR_SIP = 12'h144;
    parameter logic [11:0] CSR_SATP = 12'h180;
    parameter logic [11:0] CSR_MSTATUS = 12'h300;
    parameter logic [11:0] CSR_MISA = 12'h301;
    parameter logic [11:0] CSR_MEDELEG = 12'h302;
    parameter logic [11:0] CSR_MIDELEG = 12'h303;
    parameter logic [11:0] CSR_MIE = 12'h304;
    parameter logic [11:0] CSR_MTVEC = 12'h305;
    parameter logic [11:0] CSR_MCOUNTEREN = 12'h306;
    parameter logic [11:0] CSR_MENVCFG = 12'h30a;
    parameter logic [11:0] CSR_MSTATUSH = 12'h310;
    parameter logic [11:0] CSR_MENVCFGH = 12'h31a;
    parameter logic [11:0] CSR_MCOUNTINHIBIT = 12'h320;
    parameter logic [11:0] CSR_MSCRATCH = 12'h340;
    parameter logic [11:0] CSR_MEPC = 12'h341;
    parameter logic [11:0] CSR_MCAUSE = 12'h342;
    parameter logic [11:0] CSR_MTVAL = 12'h343;
    parameter logic [11:0] CSR_MIP = 12'h344;
    parameter logic [11:0] CSR_CYCLE = 12'hc00;
    parameter logic [11:0] CSR_TIME = 12'hc01;
    parameter logic [11:0] CSR_INSTRET = 12'hc02;
    parameter logic [11:0] CSR_CYCLEH = 12'hc80;
    parameter logic [11:0] CSR_TIMEH = 12'hc81;
    parameter logic [11:0] CSR_INSTRETH = 12'hc82;
    parameter logic [11:0] CSR_MCYCLE = 12'hb00;
    parameter logic [11:0] CSR_MINSTRET = 12'hb02;
    parameter logic [11:0] CSR_MCYCLEH = 12'hb80;
    parameter logic [11:0] CSR_MINSTRETH = 12'hb82;
    parameter logic [11:0] CSR_N2L_LFSR = 12'h7c0;
    parameter logic [11:0] CSR_MVENDORID = 12'hf11;
    parameter logic [11:0] CSR_MARCHID = 12'hf12;
    parameter logic [11:0] CSR_MIMPID = 12'hf13;
    parameter logic [11:0] CSR_MHARTID = 12'hf14;
    parameter logic [11:0] CSR_MCONFIGPTR = 12'hf15;
    // Identity: no JEDEC vendor id, no allocated architecture id (0 = not
    // implemented), implementation revision 1, single hart, no config structure.
    parameter logic [31:0] CSR_MVENDORID_VALUE = 32'h0000_0000;
    parameter logic [31:0] CSR_MARCHID_VALUE = 32'h0000_0000;
    parameter logic [31:0] CSR_MIMPID_VALUE = 32'h0000_0001;
    parameter logic [31:0] CSR_MHARTID_VALUE = 32'h0000_0000;
    parameter logic [31:0] CSR_MCONFIGPTR_VALUE = 32'h0000_0000;
    parameter int CSR_ADDR_READ_ONLY_MSB = 11;
    parameter int CSR_ADDR_READ_ONLY_LSB = 10;
    parameter logic [1:0] CSR_ADDR_READ_ONLY = 2'b11;
    // Bits [9:8]: the lowest privilege level that may access the CSR
    parameter int CSR_ADDR_PRIV_MSB = 9;
    parameter int CSR_ADDR_PRIV_LSB = 8;
    // MXL=1 (RV32) with the A, I, and M extension bits set (rv32ima).
    // MXL = 1 (RV32), extensions A, I, M, S (bit 18), U (bit 20)
    parameter logic [31:0] CSR_MISA_VALUE = 32'h4014_1101;
    parameter logic [31:0] CSR_MCOUNTINHIBIT_RESET = 32'h0000_0000;
    parameter logic [31:0] CSR_MCOUNTINHIBIT_WR_MASK = 32'h0000_007d;
    parameter int CSR_MCOUNTINHIBIT_CY_BIT = 0;
    parameter int CSR_MCOUNTINHIBIT_IR_BIT = 2;
    parameter logic [31:0] CSR_N2L_LFSR_RESET = 32'h0000_0001;
    parameter int CSR_N2L_LFSR_TAP_31 = 31;
    parameter int CSR_N2L_LFSR_TAP_21 = 21;
    parameter int CSR_N2L_LFSR_TAP_1 = 1;
    parameter int CSR_N2L_LFSR_TAP_0 = 0;
    // mstatus (M/S/U privilege levels); field rules follow the pinned
    // mstatus fields ("Machine Status (mstatus and mstatush) Registers").
    // Writable: SIE, MIE, SPIE, MPIE, SPP, MPP, FS, MPRV, SUM, MXR, TVM, TW,
    // TSR; SD is the read-only summary FS == 3. SUM, MXR, and TVM became
    // writable with the Sv32 satp.MODE (privileged spec: "SUM is read-only 0 if S-mode
    // is not supported or if satp.MODE is read-only 0; otherwise, it must be
    // writable", likewise MXR and TVM); UBE/VS/XS/SPELP/SDT read zero.
    parameter int CSR_MSTATUS_SIE_BIT = 1;
    parameter int CSR_MSTATUS_MIE_BIT = 3;
    parameter int CSR_MSTATUS_SPIE_BIT = 5;
    parameter int CSR_MSTATUS_MPIE_BIT = 7;
    parameter int CSR_MSTATUS_SPP_BIT = 8;
    parameter int CSR_MSTATUS_MPP_LSB = 11;
    parameter int CSR_MSTATUS_MPP_MSB = 12;
    parameter int CSR_MSTATUS_FS_LSB = 13;
    parameter int CSR_MSTATUS_FS_MSB = 14;
    parameter int CSR_MSTATUS_MPRV_BIT = 17;
    parameter int CSR_MSTATUS_SUM_BIT = 18;
    parameter int CSR_MSTATUS_MXR_BIT = 19;
    parameter int CSR_MSTATUS_TVM_BIT = 20;
    parameter int CSR_MSTATUS_TW_BIT = 21;
    parameter int CSR_MSTATUS_TSR_BIT = 22;
    parameter int CSR_MSTATUS_SD_BIT = 31;
    parameter logic [1:0]  CSR_MSTATUS_MPP_USER = 2'b00;
    parameter logic [1:0]  CSR_MSTATUS_MPP_SUPERVISOR = 2'b01;
    parameter logic [1:0]  CSR_MSTATUS_MPP_RESERVED = 2'b10;
    parameter logic [1:0]  CSR_MSTATUS_MPP_MACHINE = 2'b11;
    parameter logic [1:0]  CSR_MSTATUS_FS_DIRTY = 2'b11;
    parameter logic [31:0] CSR_MSTATUS_WR_MASK = 32'h007e_79aa;
    parameter logic [31:0] CSR_MSTATUS_MPP_MASK = 32'h0000_1800;
    parameter logic [31:0] CSR_MSTATUS_FS_MASK = 32'h0000_6000;
    parameter logic [31:0] CSR_MSTATUS_SD_MASK = 32'h8000_0000;
    // Reset: MIE = MPRV = 0 as required ("Reset"); MPP resets to U, the
    // least-privileged supported mode that mret also leaves (Spike resets
    // mstatus to zero as well)
    parameter logic [31:0] CSR_MSTATUS_RESET = 32'h0000_0000;
    parameter logic [31:0] CSR_MSTATUSH_VALUE = 32'h0000_0000;
    // sstatus is the supervisor view of mstatus ("Supervisor Status
    // (sstatus) Register"): SIE, SPIE, SPP, FS, SUM, MXR writable; SD on read
    parameter logic [31:0] CSR_SSTATUS_WR_MASK = 32'h000c_6122;
    parameter logic [31:0] CSR_SSTATUS_RD_MASK = 32'h800c_6122;
    // mie/mip: supervisor (1, 5, 9) and machine (3, 7, 11) software, timer,
    // and external bits; a supervisor bit set in mideleg is routed to S.
    parameter int CSR_MIP_SSIP_BIT = 1;
    parameter int CSR_MIP_MSIP_BIT = 3;
    parameter int CSR_MIP_STIP_BIT = 5;
    parameter int CSR_MIP_MTIP_BIT = 7;
    parameter int CSR_MIP_SEIP_BIT = 9;
    parameter int CSR_MIP_MEIP_BIT = 11;
    // mie: MSIE/MTIE/MEIE and SSIE/STIE/SEIE writable; mip: the machine bits
    // mirror the platform lines, the supervisor bits SSIP/STIP/SEIP are
    // software-writable state ("Machine Interrupt (mip and mie) Registers")
    parameter logic [31:0] CSR_MIE_WR_MASK = 32'h0000_0aaa;
    parameter logic [31:0] CSR_MIE_RESET = 32'h0000_0000;
    parameter logic [31:0] CSR_MIP_WR_MASK = 32'h0000_0222;
    parameter logic [31:0] CSR_MIP_RESET = 32'h0000_0000;
    // mideleg: the three supervisor interrupts; medeleg: the synchronous
    // causes that can occur in S/U (0-9) plus the page faults 12/13/15 stored
    // for M5 ("Machine Trap Delegation (medeleg and mideleg) Registers")
    parameter logic [31:0] CSR_MIDELEG_WR_MASK = 32'h0000_0222;
    parameter logic [31:0] CSR_MEDELEG_WR_MASK = 32'h0000_b3ff;
    parameter logic [31:0] CSR_MIDELEG_RESET = 32'h0000_0000;
    parameter logic [31:0] CSR_MEDELEG_RESET = 32'h0000_0000;
    // mcounteren/scounteren: CY, TM, IR and HPM3..6 read permission;
    // unavailable counters have read-only-zero permission bits.
    parameter logic [31:0] CSR_MCOUNTEREN_WR_MASK = 32'h0000_007f;
    parameter logic [31:0] CSR_SCOUNTEREN_WR_MASK = 32'h0000_007f;
    parameter logic [31:0] CSR_MCOUNTEREN_RESET = 32'h0000_0000;
    parameter logic [31:0] CSR_SCOUNTEREN_RESET = 32'h0000_0000;
    parameter int CSR_COUNTEREN_INDEX_W = 5;
    // menvcfg/menvcfgh/senvcfg exist as read-only-zero WARL registers (no
    // FIOM/CBIE/... feature)
    parameter logic [31:0] CSR_MENVCFG_VALUE = 32'h0000_0000;
    parameter logic [31:0] CSR_SENVCFG_VALUE = 32'h0000_0000;
    // satp ("Supervisor Address Translation and Protection (satp) Register"):
    // MODE (bit 31: 0 Bare, 1 Sv32) and PPN[21:0] are stored; ASID
    // (bits 30:22) is read-only zero, the WARL choice of a single address
    // space that Spike v1.1.0 also makes (SATP32_MODE | SATP32_PPN in
    // riscv/csrs.cc compute_new_satp). Reset Bare.
    parameter logic [31:0] CSR_SATP_RESET = 32'h0000_0000;
    parameter logic [31:0] CSR_SATP_WR_MASK = 32'h803f_ffff;
    parameter int CSR_SATP_MODE_BIT = 31;
    parameter int CSR_SATP_PPN_MSB = 21;
    parameter int CSR_SATP_PPN_LSB = 0;
    // Sv32 ("Sv32: Page-Based 32-bit Virtual-Memory Systems"): 4 KiB pages,
    // two-level tables of 1024 four-byte PTEs, VPN[1] = va[31:22], VPN[0] =
    // va[21:12], PPN = pte[31:10] (22 bits, 34-bit physical addresses). The
    // PTE flag bits are V, R, W, X, U, G, A, D in that order; RSW (9:8) is
    // ignored by hardware.
    parameter int SV32_PAGE_SHIFT = 12;
    parameter int SV32_VPN1_MSB = 31;
    parameter int SV32_VPN1_LSB = 22;
    parameter int SV32_VPN0_MSB = 21;
    parameter int SV32_VPN0_LSB = 12;
    parameter int SV32_PTE_PPN_MSB = 31;
    parameter int SV32_PTE_PPN_LSB = 10;
    parameter int SV32_PTE_PPN_W = SV32_PTE_PPN_MSB - SV32_PTE_PPN_LSB + 1;
    parameter int SV32_PTE_V_BIT = 0;
    parameter int SV32_PTE_R_BIT = 1;
    parameter int SV32_PTE_W_BIT = 2;
    parameter int SV32_PTE_X_BIT = 3;
    parameter int SV32_PTE_U_BIT = 4;
    parameter int SV32_PTE_G_BIT = 5;
    parameter int SV32_PTE_A_BIT = 6;
    parameter int SV32_PTE_D_BIT = 7;
    // Physical address bits above the 32-bit bus ([33:32]) cannot be reached:
    // a PTE or leaf whose PPN[21:20] is non-zero is a physical-memory-attribute
    // violation (access fault), the same answer Spike gives for a physical
    // address outside its memory (riscv/mmu.cc walk: !ppte).
    parameter int SV32_PPN_UNREACHABLE_LSB = 20;
    // Virtual page number width (VPN[1] . VPN[0]) and the VPN[0] width, the
    // geometry of an rv_tlb entry
    parameter int SV32_VPN_W = RV_ADDR_W - SV32_PAGE_SHIFT;
    parameter int SV32_VPN0_W = SV32_VPN0_MSB - SV32_VPN0_LSB + 1;
    // Entries of each translation cache (I-TLB and D-TLB): fully
    // associative, round-robin replacement (MAS.md "TLB invalidation")
    parameter int TLB_ENTRIES = 16;

    // Geometry of the physically tagged instruction and data caches
    // (MAS_cache.md): 16-byte lines, 4-way, 4 KiB each by default; the
    // tag is the physical address above the index, so it covers all 32 bits
    parameter int CACHE_LINE_BYTES    = 16;
    parameter int CACHE_LINE_WORDS    = CACHE_LINE_BYTES / 4;
    parameter int CACHE_LINE_W        = CACHE_LINE_BYTES * 8;
    parameter int CACHE_LINE_OFFSET_W = $clog2(CACHE_LINE_BYTES);
    parameter int CACHE_LINE_ADDR_W   = RV_ADDR_W - CACHE_LINE_OFFSET_W;
    parameter int ICACHE_SIZE_BYTES   = 4096;
    parameter int DCACHE_SIZE_BYTES   = 4096;

    // Steps 6, 8, and 9 of "Virtual Address Translation Process" on a leaf
    // PTE's flag byte (bits 7:0: D A G U X W R V), shared by the walker and
    // by every TLB hit so a cached translation is permitted exactly when a
    // fresh walk of the same PTE would be. `user` is the privilege the
    // access is made in (fetch: the current level; data: MPP under MPRV),
    // `sum` and `mxr` the mstatus fields, never applied to a fetch
    // ("Memory Privilege in mstatus Register"); A must be set, and D for a
    // write (the Svade behaviour of step 9)
    function automatic logic sv32_leaf_permitted(
        input logic [7:0] pte_flags,
        input logic       fetch,
        input logic       write,
        input logic       user,
        input logic       sum,
        input logic       mxr
    );
        logic priv_ok;
        logic access_ok;
        priv_ok   = user ? pte_flags[SV32_PTE_U_BIT]
                         : (!pte_flags[SV32_PTE_U_BIT] || (sum && !fetch));
        access_ok = fetch ? pte_flags[SV32_PTE_X_BIT] :
                    write ? pte_flags[SV32_PTE_W_BIT]
                          : (pte_flags[SV32_PTE_R_BIT] || (pte_flags[SV32_PTE_X_BIT] && mxr));
        return priv_ok && access_ok && pte_flags[SV32_PTE_A_BIT] &&
               (!write || pte_flags[SV32_PTE_D_BIT]);
    endfunction
    // mtvec: MODE bit 1 is read-only zero (reserved modes 2/3 map to 0/1, as
    // Spike does); bit 0 selects vectored; BASE is 4-byte aligned.
    parameter logic [31:0] CSR_MTVEC_RESET = 32'h0000_0000;
    parameter logic [31:0] CSR_MTVEC_WR_MASK = 32'hffff_fffd;
    parameter int CSR_MTVEC_MODE_VECTORED_BIT = 0;
    parameter logic [31:0] CSR_MSCRATCH_RESET = 32'h0000_0000;
    parameter logic [31:0] CSR_MSCRATCH_WR_MASK = 32'hffff_ffff;
    // mepc[1:0] read zero because IALIGN is 32.
    parameter logic [31:0] CSR_MEPC_WR_MASK = 32'hffff_fffc;
    parameter logic [31:0] CSR_MCAUSE_WR_MASK = 32'hffff_ffff;
    parameter logic [31:0] CSR_MTVAL_WR_MASK = 32'hffff_ffff;
    // Supervisor trap registers follow the machine rules: stvec MODE bit 1
    // read-only zero, sepc[1:0] zero (IALIGN = 32), scause/stval/sscratch full
    parameter logic [31:0] CSR_STVEC_RESET = 32'h0000_0000;
    parameter logic [31:0] CSR_STVEC_WR_MASK = 32'hffff_fffd;
    parameter logic [31:0] CSR_SSCRATCH_RESET = 32'h0000_0000;
    parameter logic [31:0] CSR_SSCRATCH_WR_MASK = 32'hffff_ffff;
    parameter logic [31:0] CSR_SEPC_WR_MASK = 32'hffff_fffc;
    parameter logic [31:0] CSR_SCAUSE_WR_MASK = 32'hffff_ffff;
    parameter logic [31:0] CSR_STVAL_WR_MASK = 32'hffff_ffff;
    // Synchronous exception codes (privileged spec "Machine Cause Register").
    parameter int CSR_MCAUSE_INTERRUPT_BIT = 31;
    parameter logic [31:0] CSR_MCAUSE_INSTRUCTION_ADDR_MISALIGNED = 32'h0000_0000;
    parameter logic [31:0] CSR_MCAUSE_INSTRUCTION_ACCESS_FAULT    = 32'h0000_0001;
    parameter logic [31:0] CSR_MCAUSE_ILLEGAL_INSTRUCTION          = 32'h0000_0002;
    parameter logic [31:0] CSR_MCAUSE_BREAKPOINT                   = 32'h0000_0003;
    parameter logic [31:0] CSR_MCAUSE_LOAD_ADDR_MISALIGNED        = 32'h0000_0004;
    parameter logic [31:0] CSR_MCAUSE_LOAD_ACCESS_FAULT           = 32'h0000_0005;
    parameter logic [31:0] CSR_MCAUSE_STORE_ADDR_MISALIGNED       = 32'h0000_0006;
    parameter logic [31:0] CSR_MCAUSE_STORE_ACCESS_FAULT          = 32'h0000_0007;
    parameter logic [31:0] CSR_MCAUSE_USER_ECALL                  = 32'h0000_0008;
    parameter logic [31:0] CSR_MCAUSE_SUPERVISOR_ECALL            = 32'h0000_0009;
    parameter logic [31:0] CSR_MCAUSE_MACHINE_ECALL               = 32'h0000_000b;
    parameter logic [31:0] CSR_MCAUSE_INSTRUCTION_PAGE_FAULT      = 32'h0000_000c;
    parameter logic [31:0] CSR_MCAUSE_LOAD_PAGE_FAULT             = 32'h0000_000d;
    parameter logic [31:0] CSR_MCAUSE_STORE_PAGE_FAULT            = 32'h0000_000f;
    parameter logic [31:0] CSR_MCAUSE_SUPERVISOR_SOFTWARE_INTERRUPT = 32'h8000_0001;
    parameter logic [31:0] CSR_MCAUSE_MACHINE_SOFTWARE_INTERRUPT  = 32'h8000_0003;
    parameter logic [31:0] CSR_MCAUSE_SUPERVISOR_TIMER_INTERRUPT  = 32'h8000_0005;
    parameter logic [31:0] CSR_MCAUSE_MACHINE_TIMER_INTERRUPT     = 32'h8000_0007;
    parameter logic [31:0] CSR_MCAUSE_SUPERVISOR_EXTERNAL_INTERRUPT = 32'h8000_0009;
    parameter logic [31:0] CSR_MCAUSE_MACHINE_EXTERNAL_INTERRUPT  = 32'h8000_000b;
    parameter logic [2:0]  RV_FUNCT3_FENCE   = 3'b000;
    parameter logic [2:0]  RV_FUNCT3_FENCE_I = 3'b001;
    parameter logic [31:0] RV_INSN_FENCE_I   = 32'h0000_100f;

    // SYSTEM/CSR instruction encodings used by the bounded machine-mode path.
    parameter logic [2:0] RV_FUNCT3_SYSTEM_PRIV = 3'b000;
    parameter logic [2:0] RV_FUNCT3_CSRRW       = 3'b001;
    parameter logic [2:0] RV_FUNCT3_CSRRS       = 3'b010;
    parameter logic [2:0] RV_FUNCT3_CSRRC       = 3'b011;
    parameter logic [2:0] RV_FUNCT3_CSRRWI      = 3'b101;
    parameter logic [2:0] RV_FUNCT3_CSRRSI      = 3'b110;
    parameter logic [2:0] RV_FUNCT3_CSRRCI      = 3'b111;
    // PRIV minor opcode: exact 32-bit encodings (funct12 | rs1=0 | funct3=0 | rd=0).
    parameter logic [31:0] RV_INSN_ECALL         = 32'h0000_0073;
    parameter logic [31:0] RV_INSN_EBREAK        = 32'h0010_0073;
    parameter logic [31:0] RV_INSN_MRET          = 32'h3020_0073;
    parameter logic [31:0] RV_INSN_SRET          = 32'h1020_0073;
    parameter logic [31:0] RV_INSN_WFI           = 32'h1050_0073;
    // sfence.vma (Volume II "Supervisor Memory-Management Fence
    // Instruction"): SYSTEM, funct3 = 000, funct7 = 0001001, rd = 0; rs1
    // (address) and rs2 (ASID) are operands, so only the other fields are
    // compared. The fence invalidates both TLBs (selectively, by the
    // register indices) and refetches its successor (see `is_sfence_vma`)
    parameter logic [31:0] RV_INSN_SFENCE_VMA_MASK  = 32'hfe00_707f;
    parameter logic [31:0] RV_INSN_SFENCE_VMA_MATCH = 32'h1200_0073;

    // Baseline decode funct fields shared by the control decoder.
    parameter logic [2:0] RV_FUNCT3_ADD_SUB = 3'b000;
    parameter logic [2:0] RV_FUNCT3_SLL     = 3'b001;
    parameter logic [2:0] RV_FUNCT3_SLT     = 3'b010;
    parameter logic [2:0] RV_FUNCT3_SLTU    = 3'b011;
    parameter logic [2:0] RV_FUNCT3_XOR     = 3'b100;
    parameter logic [2:0] RV_FUNCT3_SRL_SRA = 3'b101;
    parameter logic [2:0] RV_FUNCT3_OR      = 3'b110;
    parameter logic [2:0] RV_FUNCT3_AND     = 3'b111;
    parameter logic       RV_FUNCT7_ALT_BIT = 1'b1;

    // RV32M shares the R-type opcode; funct7 selects the multiply/divide unit
    // and funct3 then names the operation (same field positions as the ALU).
    parameter logic [6:0] RV_FUNCT7_MULDIV      = 7'b0000001;
    parameter logic [2:0] RV_FUNCT3_MUL         = 3'b000;
    parameter logic [2:0] RV_FUNCT3_MULH        = 3'b001;
    parameter logic [2:0] RV_FUNCT3_MULHSU      = 3'b010;
    parameter logic [2:0] RV_FUNCT3_MULHU       = 3'b011;
    parameter logic [2:0] RV_FUNCT3_DIV         = 3'b100;
    parameter logic [2:0] RV_FUNCT3_DIVU        = 3'b101;
    parameter logic [2:0] RV_FUNCT3_REM         = 3'b110;
    parameter logic [2:0] RV_FUNCT3_REMU        = 3'b111;
    // The iterative unit retires one operand bit per cycle.
    parameter int         RV_MULDIV_ITERATIONS  = RV_XLEN;
    parameter int         RV_MULDIV_COUNT_W     = $clog2(RV_MULDIV_ITERATIONS);

    // RV32A shares one opcode; funct3 names the width (only W exists on RV32),
    // funct5 (instruction[31:27]) names the operation, and bits [26:25] are
    // the aq/rl ordering hints (Volume I "A" Standard Extension for Atomic
    // Instructions). The hints are ordering no-ops on this in-order core.
    parameter logic [2:0] RV_FUNCT3_AMO_WORD    = 3'b010;
    parameter logic [4:0] RV_FUNCT5_LR          = 5'b00010;
    parameter logic [4:0] RV_FUNCT5_SC          = 5'b00011;
    parameter logic [4:0] RV_FUNCT5_AMOSWAP     = 5'b00001;
    parameter logic [4:0] RV_FUNCT5_AMOADD      = 5'b00000;
    parameter logic [4:0] RV_FUNCT5_AMOXOR      = 5'b00100;
    parameter logic [4:0] RV_FUNCT5_AMOAND      = 5'b01100;
    parameter logic [4:0] RV_FUNCT5_AMOOR       = 5'b01000;
    parameter logic [4:0] RV_FUNCT5_AMOMIN      = 5'b10000;
    parameter logic [4:0] RV_FUNCT5_AMOMAX      = 5'b10100;
    parameter logic [4:0] RV_FUNCT5_AMOMINU     = 5'b11000;
    parameter logic [4:0] RV_FUNCT5_AMOMAXU     = 5'b11100;
    // sc.w writes 0 on success and this nonzero code on failure ("Portable
    // software should only assume the failure code will be non-zero").
    parameter logic [RV_XLEN-1:0] RV_SC_FAILURE_CODE = 32'h0000_0001;

    // Load/store width funct3 fields; only loads use the unsigned variants.
    parameter logic [2:0] RV_FUNCT3_MEM_BYTE   = 3'b000;
    parameter logic [2:0] RV_FUNCT3_MEM_HALF   = 3'b001;
    parameter logic [2:0] RV_FUNCT3_MEM_WORD   = 3'b010;
    parameter logic [2:0] RV_FUNCT3_MEM_BYTE_U = 3'b100;
    parameter logic [2:0] RV_FUNCT3_MEM_HALF_U = 3'b101;

    // Branch funct3 fields (not the same mapping as ALU funct3).
    typedef enum logic [2:0] {
        RV_FUNCT3_BEQ  = 3'b000,
        RV_FUNCT3_BNE  = 3'b001,
        RV_FUNCT3_BLT  = 3'b100,
        RV_FUNCT3_BGE  = 3'b101,
        RV_FUNCT3_BLTU = 3'b110,
        RV_FUNCT3_BGEU = 3'b111
    } t_branch_funct3;

    // Request byte enables are width-relative. The memory side shifts them by
    // the access offset, so control never needs the address to build them.
    parameter logic [3:0] MEM_BYTE_EN_NONE = 4'b0000;
    parameter logic [3:0] MEM_BYTE_EN_BYTE = 4'b0001;
    parameter logic [3:0] MEM_BYTE_EN_HALF = 4'b0011;
    parameter logic [3:0] MEM_BYTE_EN_WORD = 4'b1111;

    typedef enum logic [6:0] {
        OPCODE_LOAD     = 7'b0000011,
        OPCODE_MISC_MEM = 7'b0001111,
        OPCODE_I_OP     = 7'b0010011,
        OPCODE_AUIPC    = 7'b0010111,
        OPCODE_STORE    = 7'b0100011,
        OPCODE_AMO      = 7'b0101111,
        OPCODE_R_OP     = 7'b0110011,
        OPCODE_LUI      = 7'b0110111,
        OPCODE_BRANCH   = 7'b1100011,
        OPCODE_JALR     = 7'b1100111,
        OPCODE_JAL      = 7'b1101111,
        OPCODE_SYSTEM   = 7'b1110011
    } t_opcode;

    typedef enum logic [2:0] {
        IMM_I_TYPE,
        IMM_S_TYPE,
        IMM_B_TYPE,
        IMM_U_TYPE,
        IMM_J_TYPE,
        IMM_ZERO
    } t_imm_sel;

    typedef enum logic [3:0] {
        ALU_ADD,
        ALU_SUB,
        ALU_SLL,
        ALU_SLT,
        ALU_SLTU,
        ALU_XOR,
        ALU_SRL,
        ALU_SRA,
        ALU_OR,
        ALU_AND,
        ALU_PASS_A,
        ALU_PASS_B
    } t_alu_op;

    typedef enum logic [3:0] {
        MULDIV_NONE,
        MULDIV_MUL,
        MULDIV_MULH,
        MULDIV_MULHSU,
        MULDIV_MULHU,
        MULDIV_DIV,
        MULDIV_DIVU,
        MULDIV_REM,
        MULDIV_REMU
    } t_muldiv_op;

    // Multi-cycle unit sequencing: DONE holds the result until control accepts it.
    typedef enum logic [1:0] {
        MULDIV_IDLE,
        MULDIV_RUN,
        MULDIV_DONE,
        MULDIV_DIV_SETUP
    } t_muldiv_state;

    // RV32A operation of a held Q102H slot: lr.w, sc.w, and the nine amo*.w.
    typedef enum logic [3:0] {
        ATOMIC_NONE,
        ATOMIC_LR,
        ATOMIC_SC,
        ATOMIC_SWAP,
        ATOMIC_ADD,
        ATOMIC_XOR,
        ATOMIC_AND,
        ATOMIC_OR,
        ATOMIC_MIN,
        ATOMIC_MAX,
        ATOMIC_MINU,
        ATOMIC_MAXU
    } t_atomic_op;

    // Atomic read-modify-write sequencing on the single-master bus: READ
    // issues the load, MODIFY consumes it and issues the conditional store,
    // DONE holds the rd value until control accepts it.
    typedef enum logic [2:0] {
        ATOMIC_IDLE,
        ATOMIC_READ,
        ATOMIC_WAIT,
        ATOMIC_MODIFY,
        ATOMIC_DONE
    } t_atomic_state;

    // Sv32 page-table walk (rv_mmu) on the single-master bus, shared
    // by the held Q102H data slot and the Q100H fetch: PTE1_READ issues the
    // level-1 PTE load, PTE1_CHECK registers the returned word, PTE1_EVAL
    // decodes it and issues the level-0 load for a pointer PTE, PTE0_CHECK
    // and PTE0_EVAL do the same for that one; a walk ends straight into IDLE.
    typedef enum logic [2:0] {
        MMU_IDLE,
        MMU_PTE1_READ,
        MMU_PTE1_WAIT,
        MMU_PTE1_CHECK,
        MMU_PTE0_WAIT,
        MMU_PTE0_CHECK,
        MMU_PTE1_EVAL,
        MMU_PTE0_EVAL
    } t_mmu_state;

    typedef enum logic [2:0] {
        ALU_SEL_RS1,
        ALU_SEL_RS2,
        ALU_SEL_IMM,
        ALU_SEL_PC,
        ALU_SEL_ZERO
    } t_alu_sel;

    typedef enum logic [2:0] {
        BRANCH_NONE,
        BRANCH_BEQ,
        BRANCH_BNE,
        BRANCH_BLT,
        BRANCH_BGE,
        BRANCH_BLTU,
        BRANCH_BGEU,
        BRANCH_ALWAYS
    } t_branch_kind;

    typedef enum logic [2:0] {
        MEM_ACCESS_NONE,
        MEM_ACCESS_BYTE,
        MEM_ACCESS_HALF,
        MEM_ACCESS_WORD,
        MEM_ACCESS_BYTE_U,
        MEM_ACCESS_HALF_U
    } t_mem_access_width;

    typedef enum logic [1:0] {
        MEM_CMD_NONE,
        MEM_CMD_READ,
        MEM_CMD_WRITE
    } t_mem_cmd;

    typedef t_mem_cmd t_mem_opcode;

    // Address windows the load/store path decodes.
    typedef enum logic [2:0] {
        MEM_REGION_NONE,
        MEM_REGION_IMEM,
        MEM_REGION_DMEM,
        MEM_REGION_MMIO,
        MEM_REGION_VGA_TEXT,
        MEM_REGION_VGA_FONT
    } t_mem_region;

    typedef enum logic [2:0] {
        WB_SEL_NONE,
        WB_SEL_ALU,
        WB_SEL_MEM,
        WB_SEL_PC_PLUS4,
        WB_SEL_CSR,
        WB_SEL_MULDIV,
        WB_SEL_ATOMIC
    } t_wb_sel;

    typedef enum logic [2:0] {
        PC_SEL_PLUS4,
        PC_SEL_BRANCH,
        PC_SEL_JUMP,
        PC_SEL_TRAP,
        PC_SEL_MRET,
        PC_SEL_SRET,
        PC_SEL_DEBUG_RESET
    } t_pc_sel;

    // Privilege levels ("Privilege Levels", Volume II): U = 0, S = 1, M = 3.
    // Encoding 2 is reserved; a write of it to mstatus.MPP legalizes to U.
    typedef enum logic [1:0] {
        PRIV_USER       = 2'b00,
        PRIV_SUPERVISOR = 2'b01,
        PRIV_RESERVED   = 2'b10,
        PRIV_MACHINE    = 2'b11
    } t_priv;

    typedef enum logic [3:0] {
        CTRL_CLASS_ILLEGAL,
        CTRL_CLASS_ALU,
        CTRL_CLASS_LOAD,
        CTRL_CLASS_STORE,
        CTRL_CLASS_BRANCH,
        CTRL_CLASS_JUMP,
        CTRL_CLASS_SYSTEM,
        CTRL_CLASS_MULDIV,
        CTRL_CLASS_ATOMIC
    } t_decode_class;

    typedef enum logic [1:0] {
        CSR_OP_NONE,
        CSR_OP_WRITE,
        CSR_OP_SET,
        CSR_OP_CLEAR
    } t_csr_op;

    typedef struct packed {
        logic [RV_REG_IDX_W-1:0] rd;
        logic [RV_REG_IDX_W-1:0] rs1;
        logic [RV_REG_IDX_W-1:0] rs2;
        logic [RV_XLEN-1:0]      imm;
        t_imm_sel                imm_sel;
        t_decode_class           decode_class;
        t_opcode                 opcode;
        logic [RV_INSN_W-1:0]    instruction;
    } t_decode_record;

    typedef struct packed {
        logic [RV_ADDR_W-1:0] pc_Q100H;
        logic                 valid_Q100H;
    } t_fetch_record;

    typedef struct packed {
        logic valid;
        logic stall;
        logic flush;
        logic kill;
    } t_pipeline_flow;

    // Branch prediction (platform MAS "Branch prediction"; the RAS and BTB
    // are adapted from nand2doom #264). Its sizes and constants are used
    // only by n2l_if and live there: the BTB_ENTRIES (64) and RAS_DEPTH (8)
    // parameters (0 removes either), the 14-bit partial tag, and the
    // canonical return (jalr x0, 0(ra)), the only return the RAS predicts.
    // As package constants they would be unused, and so Verilator
    // UNUSEDPARAM warnings, in every closure that compiles this package
    // without n2l_if (the memory and peripheral targets). The types below
    // are shared by n2l_if and n2l_ctrl.
    //

    // The prediction a Q101H slot carries into Q102H: fetch already follows
    // target (word address) when taken is set. call/ret classify the word
    // for the RAS (a jal/jalr linking through ra; the canonical return)
    typedef struct packed {
        logic                 taken;
        logic [RV_ADDR_W-3:0] target;
        logic                 call;
        logic                 ret;
    } t_bp_pred;

    // The training record of a Q104H slot (n2l_ctrl, after the replay point):
    // valid on the edge the slot advances to Q105H; cti is a branch, jal or
    // jalr and taken its resolved direction; target is its resolved target
    typedef struct packed {
        logic                 valid;
        logic [RV_ADDR_W-3:0] pc;
        logic [RV_ADDR_W-3:0] target;
        logic                 cti;
        logic                 taken;
        logic                 call;
        logic                 ret;
    } t_bp_train;

    // The branch target is computed by a dedicated execute-stage adder, not by the
    // ALU, so the select names the value it actually steers into the fetch PC.
    typedef struct packed {
        logic ready_Q100H;
        logic ready_Q101H;
        logic sel_next_pc_branch_target_Q102H;
        logic trap_redirect_Q102H;
        logic [RV_ADDR_W-1:0] redirect_pc_Q102H;
        // Predictor training (Q104H) and the RAS clear of a trap
        t_bp_train bp_train;
        logic ras_clear;
    } t_if_ctrl;

    typedef struct packed {
        logic [RV_ADDR_W-1:0] pc_Q101H;
        logic [RV_INSN_W-1:0] instruction_Q101H;
        logic                 valid_Q101H;
    } t_instruction_record;

    typedef struct packed {
        logic [RV_REG_IDX_W-1:0] rd;
        logic [RV_REG_IDX_W-1:0] rs1;
        logic [RV_REG_IDX_W-1:0] rs2;
        logic                    uses_rs1;
        logic                    uses_rs2;
        t_imm_sel                imm_sel;

        // These fields let decode, execute, and DV observe the instruction class
        // without duplicating opcode/funct interpretation outside the decoder.
        t_decode_class           decode_class;
        t_opcode                 opcode;
        t_alu_sel                sel_alu_in1;
        t_alu_sel                sel_alu_in2;
        t_alu_op                 alu_op;
        t_muldiv_op              muldiv_op;
        // RV32A slot: mem_cmd stays MEM_CMD_NONE (the rv_atomic sequencer
        // owns the bus accesses) and mem_width is WORD for the alignment check
        t_atomic_op              atomic_op;
        t_branch_kind            branch_kind;
        t_mem_cmd                mem_cmd;
        t_mem_access_width       mem_width;
        t_wb_sel                 wb_sel;
        t_pc_sel                 pc_sel;
        logic                    reg_write_en;
        logic                    csr_en;
        t_csr_op                 csr_op;
        logic [11:0]             csr_addr;
        logic                    csr_imm_en;
        logic [4:0]              csr_imm;
        logic                    illegal_instruction;
        // Fetch reported an access fault (1) or, under Sv32, a page fault (12)
        // for this word: decode is inert and the trap wins over every
        // instruction-derived cause
        logic                    instruction_access_fault;
        logic                    instruction_page_fault;
        logic                    is_mret;
        // sret pops the supervisor stack; legal in S (TSR = 0) and M
        logic                    is_sret;
        logic                    is_ecall;
        logic                    is_ebreak;
        logic                    is_fence_i;
        // wfi waits in Q102H for an enabled pending interrupt and is never
        // the interrupted instruction itself (the trap lands on its successor)
        logic                    is_wfi;
        // sfence.vma invalidates both TLBs and refetches its successor;
        // rv_csr checks its privilege
        logic                    is_sfence_vma;
    } t_dec_ctrl;

    typedef struct packed {
        t_dec_ctrl               dec_ctrl_Q102H;
        logic [RV_ADDR_W-1:0]    pc_Q102H;
        logic [RV_INSN_W-1:0]    instruction_Q102H;
        logic [RV_XLEN-1:0]      rs1_data_Q102H;
        logic [RV_XLEN-1:0]      rs2_data_Q102H;
        logic [RV_XLEN-1:0]      imm_Q102H;
        logic                    valid_Q102H;
    } t_exe_payload;

    typedef struct packed {
        logic                    ready_Q102H;
        logic                    valid_Q102H;
        // Q102H is being replayed (load-use or counter-file CSR hazard); no side effects
        logic                    replay_stall_Q102H;
        logic [RV_REG_IDX_W-1:0] rs1_Q102H;
        logic [RV_REG_IDX_W-1:0] rs2_Q102H;
        logic [RV_REG_IDX_W-1:0] rd_Q103H;
        logic [RV_REG_IDX_W-1:0] rd_Q104H;
        logic [RV_REG_IDX_W-1:0] rd_Q105H;
        logic                    reg_write_en_Q103H;
        logic                    reg_write_en_Q104H;
        logic                    reg_write_en_Q105H;
        t_alu_sel                sel_alu_in1_Q102H;
        t_alu_sel                sel_alu_in2_Q102H;
        t_alu_op                 alu_op_Q102H;
        t_muldiv_op              muldiv_op_Q102H;
        logic                    muldiv_req_valid_Q102H;
        // lr/sc/amo class of the slot for cause selection (4/5 for lr, 6/7
        // for sc and amo) and the alignment check of its word address
        t_atomic_op              atomic_op_Q102H;
        t_branch_kind            branch_kind_Q102H;
        t_mem_cmd                mem_cmd_Q102H;
        t_mem_access_width       mem_width_Q102H;
        logic                    is_jalr_Q102H;
        logic                    csr_en_Q102H;
        t_csr_op                 csr_op_Q102H;
        logic [11:0]             csr_addr_Q102H;
        logic                    csr_imm_en_Q102H;
        logic [4:0]              csr_imm_Q102H;
        logic                    illegal_instruction_Q102H;
        logic                    instruction_access_fault_Q102H;
        logic                    instruction_page_fault_Q102H;
        logic                    is_mret_Q102H;
        logic                    is_sret_Q102H;
        logic                    is_ecall_Q102H;
        logic                    is_ebreak_Q102H;
        // The slot refetches its successor (fence.i, sfence.vma, a satp
        // access): rv_exe steers pc + 4 onto the branch target
        logic                    refetch_Q102H;
        // rv_csr decides whether this wfi is legal in the current privilege
        logic                    is_wfi_Q102H;
        logic                    is_sfence_vma_Q102H;
        // Control takes a machine interrupt on this slot: its CSR effect is
        // suppressed and it retires as the interrupt trap event
        logic                    irq_take_Q102H;
        // The slot is translated by rv_mmu's registered held-slot answer (an
        // lr/sc/amo, or a load/store replayed after its Q103H D-TLB miss)
        logic                    xs_slot_Q102H;
        // Its answer is ready for the slot (registered translation, and for
        // an lr/sc/amo the registered platform check of that address) and
        // whether the platform check found an access fault
        logic                    xs_ready_Q102H;
        logic                    xs_pma_fault_Q102H;
        // The slot is the re-execution of an instruction whose Q103H access
        // (or carried misalignment) faulted: it traps with the recorded cause
        // and mtval (registers in rv_ctrl)
        logic                    hint_fault_Q102H;
        logic [RV_XLEN-1:0]      hint_cause_Q102H;
        logic [RV_XLEN-1:0]      hint_value_Q102H;
        // The slot is killed by an older instruction's replay: a multi-cycle
        // multiply/divide it started is abandoned
        logic                    kill_Q102H;
        // Fetch followed a predicted-taken target for this slot: when it
        // resolves not taken, the branch target is its successor (pc + 4)
        logic                    predicted_taken_Q102H;
    } t_exe_ctrl;

    typedef struct packed {
        logic [RV_XLEN-1:0]      alu_out_Q103H;
        logic [RV_XLEN-1:0]      dmem_wr_data_Q103H;
        logic [RV_ADDR_W-1:0]    branch_target_Q102H;
        logic                    branch_taken_Q102H;
        logic                    trap_Q102H;
        logic [RV_ADDR_W-1:0]    trap_pc_Q102H;
    } t_execute_result;

    // Memory-stage control. The rv_atomic sequencer inside rv_ma serves the
    // slot that rv_ctrl holds in Q102H, so the record also carries the Q102H
    // acceptance terms of that sequence and the Q102H trap/mret redirect that
    // invalidates the lr reservation.
    typedef struct packed {
        logic                    ready_Q103H;
        t_wb_sel                 sel_wb_Q103H;
        logic                    dmem_wr_en_Q103H;
        logic                    dmem_rd_en_Q103H;
        logic [3:0]              dmem_byte_en_Q103H;
        logic                    dmem_sign_ext_Q103H;
        // A valid, non-trapped lr/sc/amo occupies Q103H: publish its effect
        logic                    atomic_Q103H;
        // A valid, non-trapped Q103H slot carries a data-dependent exception
        // (misaligned address or jump target): it is replayed, never issued
        logic                    exc_Q103H;
    } t_ma_ctrl;

    // The Q102H-level memory-stage controls travel in their own record
    // (rv_ctrl -> rv_ma): `trap_redirect_Q102H` and `atomic_req_valid_Q102H`
    // depend on the same-cycle CSR response, and a packed record is one
    // signal to Verilator, so sharing a record with the Q103H bus command
    // (which reaches the PLIC claim register, whose pending level feeds mip
    // and the trap decision) read as a combinational loop.
    typedef struct packed {
        logic                    ready_Q102H;
        logic                    atomic_req_valid_Q102H;
        t_atomic_op              atomic_op_Q102H;
        logic                    trap_redirect_Q102H;
    } t_ma_ctrl_q102h;

    // Translation control (rv_ctrl -> rv_mmu). Data side: a
    // translated data-access slot occupies Q102H and its operands are final
    // (`data_slot_Q102H`: the D-TLB may answer it; no redirect term, so the
    // hit path cannot feed back into the trap decision), the walker may start
    // for it (`data_req_valid_Q102H`: also not held or redirected), whether
    // that access writes (store/sc/amo need W and D, a load needs R or X with
    // MXR), and the cycle the slot leaves Q102H (the walker returns to idle
    // with it). Fetch side: the Q100H fetch missed the I-TLB and the walker
    // may serve it (no data access in Q102H/Q103H, so the Q103H bus slot
    // stays free), and the sfence.vma/satp-write invalidation of both TLBs
    // (`inval_Q102H`, with its form: `inval_by_addr_Q102H` for rs1 != x0,
    // `inval_nonglobal_Q102H` for rs2 != x0 or a satp write; MAS.md "TLB
    // invalidation").
    // The three walker controls that depend on the data cache's same-cycle
    // handshake (`data_req_valid_Q102H`, `fetch_req_valid_Q100H` on
    // `dmem_busy_Q102H`; `pte_retry_Q102H` on `dmem_ready_Q102H`) travel as
    // separate scalar ports (rv_ctrl -> rv_mmu), not in this record: a packed
    // record is one signal to Verilator, and a record field depending on
    // `dmem_ready` while `dmem_ready` depends on the walker's outputs would
    // read as a combinational loop. Bit-level there is none.
    typedef struct packed {
        logic                    data_slot_Q102H;
        logic                    data_write_Q102H;
        // The pipeline is held this cycle (debug hold or a Q105H read held
        // by the data cache): the slot's operands may not be final, so the
        // held-slot translation neither captures nor steps
        logic                    hold_Q102H;
        logic                    advance_Q102H;
        logic                    inval_Q102H;
        logic                    inval_by_addr_Q102H;
        logic                    inval_nonglobal_Q102H;
    } t_mmu_ctrl;

    // Fetch translation (rv_mmu -> rv_if), combinational on the Q100H
    // PC: `ready` when the physical address or a fault is known this cycle
    // (always under Bare/M), `miss` when a walk is needed first; `paddr` is
    // the fetch address for the platform, `page_fault` (12) and
    // `access_fault` (1, a PTE or frame outside the fetchable window) name
    // the fault of this PC.
    typedef struct packed {
        logic                    ready;
        logic                    miss;
        logic [RV_ADDR_W-1:0]    paddr;
        logic                    page_fault;
        logic                    access_fault;
    } t_mmu_fetch;

    // One rv_tlb entry: the leaf a walk found for a virtual page. `vpn`
    // is VPN[1].VPN[0] of the virtual address, `ppn` the reachable physical
    // page number of the PTE (its low SV32_VPN0_W bits are ignored for a
    // megapage), `megapage` the level-1 leaf, `pte_flags` the PTE bits 7:0
    // (D A G U X W R V) re-checked on every hit.
    typedef struct packed {
        logic [SV32_VPN_W-1:0]   vpn;
        logic [SV32_VPN_W-1:0]   ppn;
        logic                    megapage;
        logic [7:0]              pte_flags;
    } t_tlb_entry;

    // Selective invalidation of one rv_tlb (MAS.md "TLB invalidation"),
    // registered by rv_mmu at the edge of the sfence.vma / satp write and
    // applied at the next edge. ASIDLEN = 0, so no ASID is compared: `valid`
    // drops entries this cycle, `by_addr` only those covering `vpn` (the
    // lookup predicate), `nonglobal_only` only those with G = 0.
    typedef struct packed {
        logic                    valid;
        logic                    by_addr;
        logic                    nonglobal_only;
        logic [SV32_VPN_W-1:0]   vpn;
    } t_tlb_inval;

    // rv_tlb lookup answer, combinational on the lookup VPN: `match` names a
    // valid entry for the page, `ppn` is the physical page number of the
    // looked-up virtual page (VPN[0] taken from the virtual address for a
    // megapage), `pte_flags` the entry's flag byte for the permission check.
    typedef struct packed {
        logic                    match;
        logic [SV32_VPN_W-1:0]   ppn;
        logic                    megapage;
        logic [7:0]              pte_flags;
    } t_tlb_result;

    typedef struct packed {
        t_mem_cmd                cmd;
        logic [RV_ADDR_W-1:0]    address;
        logic [RV_XLEN-1:0]      wr_data;
        logic [3:0]              byte_en;
        logic                    is_signed;
    } t_core2mem_req;

    // Line-refill channel of n2l_ram (MAS_cache.md): a cache asks for
    // one CACHE_LINE_BYTES line by its line address (address >> 4) and the
    // memory answers the whole line after its programmed latency (in the
    // request cycle at latency 0)
    typedef struct packed {
        logic                          valid;
        logic [CACHE_LINE_ADDR_W-1:0]  line_addr;
    } t_mem_line_req;

    // The response: in the request cycle at latency 0 (request-addressed);
    // the registered response of a latency > 0 read travels on separate
    // ports (`late`, `late_line`) so a hold may use it without a path
    // through the request (MAS_cache.md "loop rule")
    typedef struct packed {
        logic                          valid;
        logic [CACHE_LINE_W-1:0]       line;
    } t_mem_line_resp;

    // Posted line write of the data cache's dirty eviction
    typedef struct packed {
        logic                          valid;
        logic [CACHE_LINE_ADDR_W-1:0]  line_addr;
        logic [CACHE_LINE_W-1:0]       line;
    } t_mem_line_wr;

    typedef struct packed {
        logic [RV_XLEN-1:0]      rd_data;
        logic                    valid;
        logic                    error;
    } t_core2mem_resp;

    typedef struct packed {
        logic [RV_ADDR_W-1:0]    local_addr;
        logic [RV_ADDR_W-1:0]    word_offset;
        logic [3:0]              byte_en;
        logic [RV_XLEN-1:0]      wr_data;
    } t_mmio_access;

    // A region-local access after `rv_ls` has positioned the byte lanes. Every
    // memory or register block behind the load/store unit consumes this shape.
    typedef struct packed {
        logic                    rd_en;
        logic                    wr_en;
        logic [RV_ADDR_W-1:0]    word_idx;
        logic [3:0]              lane_wr_en;
        logic [RV_XLEN-1:0]      wr_word;
    } t_mem_word_req;

    // One validated core request for the PS/2 peripheral (input/HAS.md):
    // n2l_bus raises `valid` for exactly one cycle per advancing legal Q103H
    // access (it already includes ready_Q103H), `register` is the local
    // selector 0 DATA / 1 STATUS / 2 CONTROL, `strobe` the full-word lanes
    // (always 4'hf once legal) and `wr_data` the CONTROL word.
    typedef struct packed {
        logic                    valid;
        logic                    write;
        logic [1:0]              register_sel;
        logic [3:0]              strobe;
        logic [RV_XLEN-1:0]      wr_data;
    } t_ps2_req;

    typedef struct packed {
        t_mem_cmd                cmd;
        logic [RV_ADDR_W-1:0]    address;
        logic [RV_XLEN-1:0]      wr_data;
        logic [3:0]              byte_en;
    } t_mmio_req;

    typedef struct packed {
        logic [RV_XLEN-1:0]      rd_data;
        logic                    valid;
        logic                    error;
    } t_mmio_resp;

    typedef struct packed {
        logic [RV_REG_IDX_W-1:0] rd;
        logic [RV_XLEN-1:0]      data;
        logic                    valid;
    } t_reg_writeback;

    typedef struct packed {
        logic                    reg_write_en_Q105H;
        logic [RV_REG_IDX_W-1:0] rd_Q105H;
        logic [RV_XLEN-1:0]      wb_data_Q105H;
    } t_wb2rf_req;

    typedef struct packed {
        t_mem_cmd                cmd;
        logic [RV_ADDR_W-1:0]    address;
        logic [RV_XLEN-1:0]      wr_data;
        logic [3:0]              byte_en;
    } t_host_mem_req;

    typedef struct packed {
        logic [7:0]              status;
        logic [RV_XLEN-1:0]      rd_data;
    } t_host_mem_resp;

    parameter logic [7:0] HOST_MEM_STATUS_IDLE  = 8'h00;
    parameter logic [7:0] HOST_MEM_STATUS_DONE  = 8'h01;
    parameter logic [7:0] HOST_MEM_STATUS_ERROR = 8'h02;

    typedef struct packed {
        logic [11:0] joystick_x;
        logic [11:0] joystick_y;
        logic joystick_pressed;
        logic [9:0] sw;
        logic [1:0] key;
        logic       ps2_clk;
        logic       ps2_data;
    } t_fpga_inputs;

    typedef struct packed {
        logic [7:0] hex0;
        logic [7:0] hex1;
        logic [7:0] hex2;
        logic [7:0] hex3;
        logic [7:0] hex4;
        logic [7:0] hex5;
        logic [9:0] ledr;
    } t_fpga_outputs;

    typedef struct packed {
        logic [3:0] r;
        logic [3:0] g;
        logic [3:0] b;
    } t_vga_color;

    typedef struct packed {
        logic [3:0] b;
        logic [3:0] g;
        logic       hs;
        logic [3:0] r;
        logic       vs;
    } t_vga_outputs;

    typedef struct packed {
        logic visible;
        logic hblank;
        logic vblank;
    } t_vga_status;

    typedef struct packed {
        logic [5:0][31:0] hex;
        logic [31:0]      ledr;
        logic [31:0]      vga_text_color;
        logic             ps2_enable;
    } t_mmio_regs;

    typedef struct packed {
        logic       frame_error;
        logic       parity_error;
        logic [7:0] scan_code;
    } t_ps2_fifo_entry;

    typedef struct packed {
        logic clear_fifo;
        logic clear_errors;
    } t_mmio_ps2_pulses;

    typedef struct packed {
        logic [7:0] data;
        logic       ready;
        logic       full;
        logic [UART_APPLICATION_INPUT_COUNT_W-1:0] count;
        logic       overflow_seen;
    } t_uart_application_input_status;

    typedef struct packed {
        logic pop;
        logic clear;
        logic clear_errors;
    } t_uart_application_input_req;

    typedef struct packed {
        t_ps2_fifo_entry rd_entry;
        logic       rd_valid;
        logic       fifo_empty;
        logic       fifo_full;
        logic [3:0] fifo_count;
        logic       overflow_seen;
        logic       parity_error_seen;
        logic       frame_error_seen;
        logic       error_seen;
        logic       clock_activity_seen;
    } t_mmio_ps2_status;

    // Control owns commit qualification; `rv_wb` consumes `retire_valid_Q104H`
    // rather than re-deriving whether the writeback payload is architectural.
    typedef struct packed {
        logic                    ready_Q105H;
        t_wb_sel                 sel_wb_Q105H;
        logic                    reg_write_en_Q105H;
        logic [RV_REG_IDX_W-1:0] rd_Q105H;
        logic                    retire_valid_Q105H;
        logic                    trap_Q105H;
        logic [RV_XLEN-1:0]      trap_cause_Q105H;
    } t_wb_ctrl;

    typedef struct packed {
        t_csr_op                 op;
        logic [11:0]             addr;
        logic [RV_XLEN-1:0]      wr_data;
        logic                    write_en;
    } t_csr_req;

    // Architectural CSR effect staged beside the instruction for retire-time
    // checking. `valid` also covers an illegal CSR address so diagnostics can
    // name the attempted address; `write` is set only for an accepted write.
    // `priv` is the privilege level the instruction executed in, carried for
    // every instruction (not only CSR accesses) into the retire record.
    typedef struct packed {
        logic                    valid;
        logic                    write;
        logic [11:0]             addr;
        logic [RV_XLEN-1:0]      rd_data;
        logic [RV_XLEN-1:0]      wr_data;
        t_priv                   priv;
    } t_csr_trace;

    // Architectural CSR state. `mstatus` holds only its writable bits (SD is
    // derived on read); `mip` holds only the software-writable supervisor
    // pending bits (the machine bits come from the platform lines).
    typedef struct packed {
        t_priv                   priv;
        logic [RV_XLEN-1:0]      mstatus;
        logic [RV_XLEN-1:0]      mie;
        logic [RV_XLEN-1:0]      mip;
        logic [RV_XLEN-1:0]      medeleg;
        logic [RV_XLEN-1:0]      mideleg;
        logic [RV_XLEN-1:0]      mcounteren;
        logic [RV_XLEN-1:0]      scounteren;
        logic [RV_XLEN-1:0]      stvec;
        logic [RV_XLEN-1:0]      sscratch;
        logic [RV_XLEN-1:0]      sepc;
        logic [RV_XLEN-1:0]      scause;
        logic [RV_XLEN-1:0]      stval;
        logic [RV_XLEN-1:0]      satp;
        logic [RV_XLEN-1:0]      mcycle;
        logic [RV_XLEN-1:0]      mcycleh;
        logic [RV_XLEN-1:0]      minstret;
        logic [RV_XLEN-1:0]      minstreth;
        logic [RV_XLEN-1:0]      mcountinhibit;
        logic [RV_XLEN-1:0]      n2l_lfsr;
        logic [RV_XLEN-1:0]      mtvec;
        logic [RV_XLEN-1:0]      mscratch;
        logic [RV_XLEN-1:0]      mepc;
        logic [RV_XLEN-1:0]      mcause;
        logic [RV_XLEN-1:0]      mtval;
    } t_csr_state;

    // Level-sensitive interrupt lines into the CPU: `rv_clint` drives
    // `timer_irq` (mtime >= mtimecmp) and `sw_irq` (msip) on `n2l_soc`;
    // `rv_plic` drives `ext_irq` (context 0, mip.MEIP) and `s_ext_irq`
    // (context 1, the external half of mip.SEIP); a platform without
    // these sources ties all four to zero.
    typedef struct packed {
        logic                    s_ext_irq;
        logic                    ext_irq;
        logic                    timer_irq;
        logic                    sw_irq;
    } t_irq_lines;

    // Highest-priority interrupt that is pending, enabled, and deliverable
    // to the current privilege level: a non-delegated one for M (below M, or
    // in M with mstatus.MIE) before a mideleg-delegated one for S (in U, or in
    // S with mstatus.SIE), ranked MEI > MSI > MTI > SEI > SSI > STI within a
    // level ("Machine Interrupt (mip and mie) Registers", "Supervisor
    // Interrupt (sip and sie) Registers"). Control takes it as the interrupt
    // trap of the Q102H slot; rv_csr routes it to mtvec or stvec by mideleg.
    // `cause` carries bit 31 set. `wfi_wakeup` is the wfi completion term:
    // some interrupt is pending and enabled in mie regardless of mstatus.MIE/
    // SIE and mideleg, or mie is zero so no interrupt could ever end the wait.
    typedef struct packed {
        logic                    pending;
        logic [RV_XLEN-1:0]      cause;
        logic                    wfi_wakeup;
    } t_csr_irq;

    // Qualified Q102H trap request from rv_exe. `exception` carries every
    // cause that is not a plain illegal instruction (fetch/load/store access
    // fault, misalignment, page fault, ecall, ebreak) with its mtval value
    // already selected; rv_exe never asserts it together with
    // `illegal_instruction` except for a fetch fault, which has the higher
    // priority. `mret`, `sret`, `wfi`, and `sfence_vma` name the slot's PRIV
    // or fence instruction; rv_csr decides whether it is legal in the current
    // privilege level.
    typedef struct packed {
        logic                    illegal_instruction;
        logic                    exception;
        logic [RV_XLEN-1:0]      exception_cause;
        logic [RV_XLEN-1:0]      exception_value;
        logic                    mret;
        logic                    sret;
        logic                    wfi;
        // sfence.vma: legal in M, and in S with TVM = 0 (rv_csr decides)
        logic                    sfence_vma;
        logic [RV_ADDR_W-1:0]    pc;
        logic [RV_INSN_W-1:0]    instruction;
    } t_csr_trap_req;

    // `priv` is the current privilege level (before this slot's effect), used
    // by rv_exe for the ecall cause and by the retire record.
    typedef struct packed {
        logic [RV_XLEN-1:0]      rd_data;
        logic [RV_XLEN-1:0]      wr_data;
        logic                    illegal;
        logic                    trap;
        logic [RV_XLEN-1:0]      trap_cause;
        logic                    redirect;
        logic [RV_ADDR_W-1:0]    redirect_pc;
        t_priv                   priv;
    } t_csr_resp;

    // Address-translation context rv_csr publishes ("Supervisor Address
    // Translation and Protection (satp) Register", "Memory Privilege in
    // mstatus Register"). Data side: `eff_priv` is the privilege the access
    // is made in (mstatus.MPP when MPRV is set, the current level otherwise)
    // and `enable` is satp.MODE = Sv32 with eff_priv below M. Fetch side:
    // MPRV never applies, so `fetch_enable` is satp.MODE = Sv32 with
    // the current level below M and `fetch_user` names a U-mode fetch.
    // Translation is bypassed in M and in Bare mode. Combinational from the
    // CSR state, so the fetch uses it in Q100H.
    typedef struct packed {
        logic                    enable;
        logic                    fetch_enable;
        logic                    fetch_user;
        logic [SV32_PTE_PPN_W-1:0] ppn;
        logic                    sum;
        logic                    mxr;
        t_priv                   eff_priv;
    } t_csr_mmu;

    // Walker status (rv_mmu -> rv_exe/rv_ctrl). `busy` is any walk in
    // progress, `fetch_walk` one that serves the fetch (the data slot then
    // waits for the walker); `result_valid` is the registered answer of the
    // held-slot translation (an lr/sc/amo slot, or a load/store replayed
    // after its Q103H D-TLB miss): the D-TLB entry looked up on the captured
    // virtual address, or the walk's outcome, held until the slot leaves. `check_valid`/`check_addr` ask the platform's Q102H
    // access check about the PTE the walker is about to read (a PTE outside
    // every window is an access fault of the original access type, not a bus
    // error); `paddr`, `page_fault`, and `access_fault` are valid with
    // `result_valid`.
    typedef struct packed {
        logic                    busy;
        logic                    fetch_walk;
        logic                    result_valid;
        logic                    page_fault;
        logic                    access_fault;
        logic [RV_ADDR_W-1:0]    paddr;
        logic                    check_valid;
        logic [RV_ADDR_W-1:0]    check_addr;
    } t_mmu_status;

    typedef struct packed {
        logic [RV_ADDR_W-1:0]    pc;
        logic [RV_INSN_W-1:0]    instruction;
        logic                    rf_write_en;
        logic [RV_REG_IDX_W-1:0] rf_rd;
        logic [RV_XLEN-1:0]      rf_data;
        logic                    mem_valid;
        logic                    mem_write;
        logic [RV_ADDR_W-1:0]    mem_addr;
        logic [RV_XLEN-1:0]      mem_wdata;
        logic [RV_XLEN-1:0]      mem_rdata;
        logic [3:0]              mem_byte_en;
        logic                    csr_valid;
        logic                    csr_write;
        logic [11:0]             csr_addr;
        logic [RV_XLEN-1:0]      csr_rdata;
        logic [RV_XLEN-1:0]      csr_wdata;
        logic                    trap;
        logic [RV_XLEN-1:0]      trap_cause;
        // Privilege level the instruction executed in (M = 3, S = 1, U = 0)
        t_priv                   priv;
    } t_retire;

    localparam t_mmio_regs MMIO_REGS_RESET_VALUE = '{
        vga_text_color: N2L_VGA_TEXT_COLOR_RESET,
        default:        '0
    };

    localparam t_csr_state CSR_STATE_RESET_VALUE = '{
        priv:          PRIV_MACHINE,
        mstatus:       CSR_MSTATUS_RESET,
        mie:           CSR_MIE_RESET,
        mip:           CSR_MIP_RESET,
        medeleg:       CSR_MEDELEG_RESET,
        mideleg:       CSR_MIDELEG_RESET,
        mcounteren:    CSR_MCOUNTEREN_RESET,
        scounteren:    CSR_SCOUNTEREN_RESET,
        stvec:         CSR_STVEC_RESET,
        sscratch:      CSR_SSCRATCH_RESET,
        satp:          CSR_SATP_RESET,
        mcountinhibit: CSR_MCOUNTINHIBIT_RESET,
        n2l_lfsr:     CSR_N2L_LFSR_RESET,
        mtvec:         CSR_MTVEC_RESET,
        mscratch:      CSR_MSCRATCH_RESET,
        default:       '0
    };

    // Trap vector (mtvec or stvec, both share the layout): synchronous
    // exceptions always enter BASE; an interrupt enters BASE + 4 * code when
    // MODE is vectored ("Machine Trap-Vector Base-Address Register (mtvec)",
    // "Supervisor Trap Vector Base Address (stvec) Register").
    function automatic logic [RV_ADDR_W-1:0] csr_trap_target(
        input logic [RV_XLEN-1:0] mtvec,
        input logic [RV_XLEN-1:0] cause
    );
        logic [RV_ADDR_W-1:0] base;
        base = {mtvec[RV_ADDR_W-1:2], 2'b00};
        if (mtvec[CSR_MTVEC_MODE_VECTORED_BIT] && cause[CSR_MCAUSE_INTERRUPT_BIT])
            return base + {cause[RV_XLEN-3:0], 2'b00};
        return base;
    endfunction

    // The synchronous exception codes this core raises in hardware
    // (privileged spec "Machine Cause Register" table); software may still
    // write any mcause value.
    function automatic logic csr_cause_is_raised_exception(
        input logic [RV_XLEN-1:0] cause
    );
        unique case (cause)
            CSR_MCAUSE_INSTRUCTION_ADDR_MISALIGNED,
            CSR_MCAUSE_INSTRUCTION_ACCESS_FAULT,
            CSR_MCAUSE_ILLEGAL_INSTRUCTION,
            CSR_MCAUSE_BREAKPOINT,
            CSR_MCAUSE_LOAD_ADDR_MISALIGNED,
            CSR_MCAUSE_LOAD_ACCESS_FAULT,
            CSR_MCAUSE_STORE_ADDR_MISALIGNED,
            CSR_MCAUSE_STORE_ACCESS_FAULT,
            CSR_MCAUSE_USER_ECALL,
            CSR_MCAUSE_SUPERVISOR_ECALL,
            CSR_MCAUSE_MACHINE_ECALL,
            CSR_MCAUSE_INSTRUCTION_PAGE_FAULT,
            CSR_MCAUSE_LOAD_PAGE_FAULT,
            CSR_MCAUSE_STORE_PAGE_FAULT: return 1'b1;
            default: return 1'b0;
        endcase
    endfunction

    // The interrupt codes this core takes (privileged spec "Machine Cause
    // Register" table, interrupt = 1): supervisor software 1, machine
    // software 3, supervisor timer 5, machine timer 7, supervisor external 9,
    // machine external 11. A supervisor code enters S when mideleg delegates
    // it and M otherwise; the machine codes always enter M.
    function automatic logic csr_cause_is_taken_interrupt(
        input logic [RV_XLEN-1:0] cause
    );
        unique case (cause)
            CSR_MCAUSE_SUPERVISOR_SOFTWARE_INTERRUPT,
            CSR_MCAUSE_MACHINE_SOFTWARE_INTERRUPT,
            CSR_MCAUSE_SUPERVISOR_TIMER_INTERRUPT,
            CSR_MCAUSE_MACHINE_TIMER_INTERRUPT,
            CSR_MCAUSE_SUPERVISOR_EXTERNAL_INTERRUPT,
            CSR_MCAUSE_MACHINE_EXTERNAL_INTERRUPT: return 1'b1;
            default: return 1'b0;
        endcase
    endfunction

    // Highest-priority interrupt code of a pending-and-enabled bit vector in
    // the fixed order MEI > MSI > MTI > SEI > SSI > STI ("Machine Interrupt
    // (mip and mie) Registers": "Multiple simultaneous interrupts destined
    // for M-mode are handled in the following decreasing priority order:
    // MEI, MSI, MTI, SEI, SSI, STI"; the same order restricted to the
    // supervisor bits is the S-mode order SEI, SSI, STI of "Supervisor
    // Interrupt (sip and sie) Registers"). Zero when nothing is set.
    function automatic logic [RV_XLEN-1:0] csr_irq_rank(
        input logic [RV_XLEN-1:0] pending
    );
        if (pending[CSR_MIP_MEIP_BIT]) return CSR_MCAUSE_MACHINE_EXTERNAL_INTERRUPT;
        if (pending[CSR_MIP_MSIP_BIT]) return CSR_MCAUSE_MACHINE_SOFTWARE_INTERRUPT;
        if (pending[CSR_MIP_MTIP_BIT]) return CSR_MCAUSE_MACHINE_TIMER_INTERRUPT;
        if (pending[CSR_MIP_SEIP_BIT]) return CSR_MCAUSE_SUPERVISOR_EXTERNAL_INTERRUPT;
        if (pending[CSR_MIP_SSIP_BIT]) return CSR_MCAUSE_SUPERVISOR_SOFTWARE_INTERRUPT;
        if (pending[CSR_MIP_STIP_BIT]) return CSR_MCAUSE_SUPERVISOR_TIMER_INTERRUPT;
        return '0;
    endfunction

    // ecall cause by the privilege level it executes in ("Environment Call
    // and Breakpoint"): 8 from U, 9 from S, 11 from M.
    function automatic logic [RV_XLEN-1:0] csr_ecall_cause(input t_priv priv);
        unique case (priv)
            PRIV_MACHINE:    return CSR_MCAUSE_MACHINE_ECALL;
            PRIV_SUPERVISOR: return CSR_MCAUSE_SUPERVISOR_ECALL;
            default:         return CSR_MCAUSE_USER_ECALL;
        endcase
    endfunction

    // mstatus.MPP is WARL over the supported modes {U, S, M}; the reserved
    // encoding 2 legalizes to U (the value Spike chooses as well).
    function automatic logic [1:0] csr_legalize_mpp(input logic [1:0] mpp);
        return (mpp == CSR_MSTATUS_MPP_RESERVED) ? CSR_MSTATUS_MPP_USER : mpp;
    endfunction

    // The architectural mstatus read value: the stored writable bits plus
    // the SD summary bit, set when FS reads Dirty ("Extension Context Status
    // in mstatus Register")
    function automatic logic [RV_XLEN-1:0] csr_mstatus_read(
        input logic [RV_XLEN-1:0] mstatus
    );
        logic [RV_XLEN-1:0] value;
        value = mstatus;
        value[CSR_MSTATUS_SD_BIT] =
            mstatus[CSR_MSTATUS_FS_MSB:CSR_MSTATUS_FS_LSB] == CSR_MSTATUS_FS_DIRTY;
        return value;
    endfunction

    // PMON event IDs are the firmware raw-event ABI; see pmon/HAS.md.
    typedef enum logic [5:0] {
        PMON_NONE = 6'd0,
        PMON_CYCLES = 6'd1,
        PMON_INSTRET = 6'd2,
        PMON_IFETCH_WAIT = 6'd3,
        PMON_DATA_HOLD = 6'd4,
        PMON_LOAD_USE_HOLD = 6'd5,
        PMON_MULDIV_HOLD = 6'd6,
        PMON_ATOMIC_HOLD = 6'd7,
        PMON_DATA_ADMISSION_HOLD = 6'd8,
        PMON_BRANCH_REDIRECT = 6'd9,
        PMON_TRAP_ENTRY = 6'd10,
        PMON_INTERRUPT_ENTRY = 6'd11,
        PMON_ICACHE_DEMAND_ACCESS = 6'd12,
        PMON_ICACHE_DEMAND_MISS = 6'd13,
        PMON_ICACHE_REFILL = 6'd14,
        PMON_DCACHE_READ_ACCESS = 6'd15,
        PMON_DCACHE_READ_MISS = 6'd16,
        PMON_DCACHE_WRITE_MISS = 6'd17,
        PMON_DCACHE_REFILL = 6'd18,
        PMON_DCACHE_WRITEBACK = 6'd19,
        PMON_ITLB_ACCESS = 6'd20,
        PMON_ITLB_MISS = 6'd21,
        PMON_DTLB_ACCESS = 6'd22,
        PMON_DTLB_MISS = 6'd23,
        PMON_WALK_ATTEMPT = 6'd24,
        PMON_WALK_ACTIVE = 6'd25,
        PMON_PTE_RETRY = 6'd26,
        PMON_ICACHE_QUEUE_BLOCKED = 6'd27,
        PMON_DCACHE_FILL_BLOCKED = 6'd28,
        PMON_MEM_FETCH_READ = 6'd29,
        PMON_MEM_DATA_READ = 6'd30,
        PMON_MEM_FILL_READ = 6'd31,
        PMON_MEM_WRITE = 6'd32,
        PMON_MEM_BACKPRESSURE = 6'd33,
        PMON_MEM_READ_SERVICE = 6'd34,
        PMON_MEM_WRITE_PENDING = 6'd35
    } t_pmon_event;

    typedef struct packed {
        logic cycles;
        logic instret;
        logic ifetch_wait;
        logic data_hold;
        logic load_use_hold;
        logic muldiv_hold;
        logic atomic_hold;
        logic data_admission_hold;
        logic branch_redirect;
        logic trap_entry;
        logic interrupt_entry;
        logic icache_demand_access;
        logic icache_demand_miss;
        logic icache_refill;
        logic dcache_read_access;
        logic dcache_read_miss;
        logic dcache_write_miss;
        logic dcache_refill;
        logic dcache_writeback;
        logic itlb_access;
        logic itlb_miss;
        logic dtlb_access;
        logic dtlb_miss;
        logic walk_attempt;
        logic walk_active;
        logic pte_retry;
        logic icache_queue_blocked;
        logic dcache_fill_blocked;
        logic mem_fetch_read;
        logic mem_data_read;
        logic mem_fill_read;
        logic mem_write;
        logic mem_backpressure;
        logic mem_read_service;
        logic mem_write_pending;
    } t_pmon_events;

    typedef struct packed {
        t_pmon_event event_sel;
    } t_pmon_cfg;

    function automatic t_pmon_event pmon_legal_event(input logic [31:0] value);
        return value <= 32'd35 ? t_pmon_event'(value[5:0]) : PMON_NONE;
    endfunction

    function automatic logic pmon_selected(input t_pmon_events events, input t_pmon_event event_sel);
        case (event_sel)
            PMON_CYCLES: return events.cycles;
            PMON_INSTRET: return events.instret;
            PMON_IFETCH_WAIT: return events.ifetch_wait;
            PMON_DATA_HOLD: return events.data_hold;
            PMON_LOAD_USE_HOLD: return events.load_use_hold;
            PMON_MULDIV_HOLD: return events.muldiv_hold;
            PMON_ATOMIC_HOLD: return events.atomic_hold;
            PMON_DATA_ADMISSION_HOLD: return events.data_admission_hold;
            PMON_BRANCH_REDIRECT: return events.branch_redirect;
            PMON_TRAP_ENTRY: return events.trap_entry;
            PMON_INTERRUPT_ENTRY: return events.interrupt_entry;
            PMON_ICACHE_DEMAND_ACCESS: return events.icache_demand_access;
            PMON_ICACHE_DEMAND_MISS: return events.icache_demand_miss;
            PMON_ICACHE_REFILL: return events.icache_refill;
            PMON_DCACHE_READ_ACCESS: return events.dcache_read_access;
            PMON_DCACHE_READ_MISS: return events.dcache_read_miss;
            PMON_DCACHE_WRITE_MISS: return events.dcache_write_miss;
            PMON_DCACHE_REFILL: return events.dcache_refill;
            PMON_DCACHE_WRITEBACK: return events.dcache_writeback;
            PMON_ITLB_ACCESS: return events.itlb_access;
            PMON_ITLB_MISS: return events.itlb_miss;
            PMON_DTLB_ACCESS: return events.dtlb_access;
            PMON_DTLB_MISS: return events.dtlb_miss;
            PMON_WALK_ATTEMPT: return events.walk_attempt;
            PMON_WALK_ACTIVE: return events.walk_active;
            PMON_PTE_RETRY: return events.pte_retry;
            PMON_ICACHE_QUEUE_BLOCKED: return events.icache_queue_blocked;
            PMON_DCACHE_FILL_BLOCKED: return events.dcache_fill_blocked;
            PMON_MEM_FETCH_READ: return events.mem_fetch_read;
            PMON_MEM_DATA_READ: return events.mem_data_read;
            PMON_MEM_FILL_READ: return events.mem_fill_read;
            PMON_MEM_WRITE: return events.mem_write;
            PMON_MEM_BACKPRESSURE: return events.mem_backpressure;
            PMON_MEM_READ_SERVICE: return events.mem_read_service;
            PMON_MEM_WRITE_PENDING: return events.mem_write_pending;
            default: return 1'b0;
        endcase
    endfunction

    // All architectural HPM slots exist; slots above six are WARL zero.
    function automatic logic csr_addr_hpm_counter(input logic [11:0] addr);
        return ((addr >= 12'hb03) && (addr <= 12'hb1f)) ||
               ((addr >= 12'hb83) && (addr <= 12'hb9f));
    endfunction

    function automatic logic csr_addr_hpm_alias(input logic [11:0] addr);
        return ((addr >= 12'hc03) && (addr <= 12'hc1f)) ||
               ((addr >= 12'hc83) && (addr <= 12'hc9f));
    endfunction

    function automatic logic csr_addr_hpm_event(input logic [11:0] addr);
        return (addr >= 12'h323) && (addr <= 12'h33f);
    endfunction

    // Unprivileged counter aliases cycle/time/instret and their high halves
    // ("Counter-Enable Registers"): bits [4:0] of the address index the
    // CY/TM/IR enable bit that gates an S- or U-mode read
    function automatic logic csr_addr_counter_alias(input logic [11:0] addr);
        return csr_addr_hpm_alias(addr) || (addr == CSR_CYCLE) || (addr == CSR_CYCLEH) ||
               (addr == CSR_TIME) || (addr == CSR_TIMEH) ||
               (addr == CSR_INSTRET) || (addr == CSR_INSTRETH);
    endfunction

    // Counter-file CSRs (spec 3.1.10/3.1.12) and their unprivileged aliases:
    // software writes land when the writer retires, so a younger access waits.
    function automatic logic csr_addr_counter_file(input logic [11:0] addr);
        return csr_addr_hpm_counter(addr) || csr_addr_hpm_alias(addr) || csr_addr_hpm_event(addr) ||
               (addr == CSR_MCYCLE) || (addr == CSR_MCYCLEH) ||
               (addr == CSR_MINSTRET) || (addr == CSR_MINSTRETH) ||
               (addr == CSR_MCOUNTINHIBIT) ||
               (addr == CSR_CYCLE) || (addr == CSR_CYCLEH) ||
               (addr == CSR_TIME) || (addr == CSR_TIMEH) ||
               (addr == CSR_INSTRET) || (addr == CSR_INSTRETH);
    endfunction

    function automatic logic mem_addr_in_region(
        input logic [RV_ADDR_W-1:0] address,
        input logic [RV_ADDR_W-1:0] base_addr,
        input logic [RV_ADDR_W-1:0] size_bytes
    );
        logic [RV_ADDR_W:0] region_limit;

        region_limit = {1'b0, base_addr} + {1'b0, size_bytes};

        return (address >= base_addr) && ({1'b0, address} < region_limit);
    endfunction

    // Priority decode: the VGA text/font windows sit inside the MMIO aperture,
    // so they must be matched before the remaining aperture becomes MMIO.
    function automatic t_mem_region mem_region_from_addr(
        input logic [RV_ADDR_W-1:0] address
    );
        if (mem_addr_in_region(address, N2L_DMEM_BASE_ADDR,
                               RV_ADDR_W'(N2L_DMEM_SIZE_BYTES))) begin
            return MEM_REGION_DMEM;
        end
        if (mem_addr_in_region(address, N2L_VGA_TEXT_BASE_ADDR,
                               RV_ADDR_W'(N2L_VGA_TEXT_SIZE_BYTES))) begin
            return MEM_REGION_VGA_TEXT;
        end
        if (mem_addr_in_region(address, N2L_VGA_FONT_BASE_ADDR,
                               RV_ADDR_W'(N2L_VGA_FONT_SIZE_BYTES))) begin
            return MEM_REGION_VGA_FONT;
        end
        if (mem_addr_in_region(address, N2L_MMIO_BASE_ADDR,
                               RV_ADDR_W'(N2L_MMIO_SIZE_BYTES))) begin
            return MEM_REGION_MMIO;
        end
        if (mem_addr_in_region(address, N2L_IMEM_BASE_ADDR,
                               RV_ADDR_W'(N2L_IMEM_SIZE_BYTES))) begin
            return MEM_REGION_IMEM;
        end
        return MEM_REGION_NONE;
    endfunction

    function automatic logic [RV_ADDR_W-1:0] mem_word_index(
        input logic [RV_ADDR_W-1:0] address,
        input logic [RV_ADDR_W-1:0] base_addr
    );
        return (address - base_addr) >> 2;
    endfunction

    // The three `mmio_*` helpers below are the shared load/store shaping used by
    // every region behind `rv_ls`, not only by the MMIO aperture.
    function automatic t_mmio_access mmio_access_from_req(
        input logic [RV_ADDR_W-1:0] address,
        input logic [RV_XLEN-1:0]   wr_data,
        input logic [3:0]           byte_en,
        input logic [RV_ADDR_W-1:0] base_addr
    );
        t_mmio_access access;

        access.local_addr = address - base_addr;
        access.word_offset = {access.local_addr[RV_ADDR_W-1:2], 2'b00};
        access.byte_en = byte_en << access.local_addr[1:0];

        unique case (byte_en)
            4'b0001,
            4'b0011: access.wr_data = wr_data << (access.local_addr[1:0] * 8);
            default: access.wr_data = wr_data;
        endcase

        return access;
    endfunction

    // Merge enabled byte lanes while preserving the current register lanes.
    function automatic logic [RV_XLEN-1:0] mmio_merge_word(
        input logic [RV_XLEN-1:0] current_word,
        input logic [RV_XLEN-1:0] wr_data,
        input logic [3:0]         byte_en
    );
        logic [RV_XLEN-1:0] merged_word;

        merged_word = current_word;
        if (byte_en[0]) merged_word[7:0] = wr_data[7:0];
        if (byte_en[1]) merged_word[15:8] = wr_data[15:8];
        if (byte_en[2]) merged_word[23:16] = wr_data[23:16];
        if (byte_en[3]) merged_word[31:24] = wr_data[31:24];

        return merged_word;
    endfunction

    function automatic logic [RV_XLEN-1:0] mmio_read_data_from_word(
        input logic [RV_XLEN-1:0] word,
        input t_mmio_access       access,
        input logic [3:0]         req_byte_en,
        input logic               is_signed
    );
        logic [RV_XLEN-1:0] aligned_word;
        logic [RV_XLEN-1:0] shifted_data;

        aligned_word = mmio_merge_word('0, word, access.byte_en);
        shifted_data = aligned_word >> (access.local_addr[1:0] * 8);

        unique case (req_byte_en)
            4'b0001: return is_signed ? {{24{shifted_data[7]}}, shifted_data[7:0]}
                                      : {24'b0, shifted_data[7:0]};
            4'b0011: return is_signed ? {{16{shifted_data[15]}}, shifted_data[15:0]}
                                      : {16'b0, shifted_data[15:0]};
            default: return shifted_data;
        endcase
    endfunction

    // Map the MMIO color index (IRGB) to the 4-bit-per-channel board output.
    function automatic t_vga_color vga_color_from_index(
        input logic [3:0] color_index
    );
        t_vga_color color;
        logic [3:0] active_level;
        logic [3:0] inactive_level;

        active_level = color_index[3] ? 4'hf : 4'ha;
        inactive_level = color_index[3] ? 4'h5 : 4'h0;
        color.r = color_index[2] ? active_level : inactive_level;
        color.g = color_index[1] ? active_level : inactive_level;
        color.b = color_index[0] ? active_level : inactive_level;

        return color;
    endfunction

    //----------------------------------------------------------
    // Device helpers: pure decode/format functions used by
    // the CLINT, PLIC and 16550 modules. Word indexes and widths mirror the
    // device register layouts exactly; register state is passed in.
    //----------------------------------------------------------

    parameter logic [RV_ADDR_W-1:0] CLINT_MSIP_WORD        = CLINT_MSIP_OFFSET >> 2;
    parameter logic [RV_ADDR_W-1:0] CLINT_MTIMECMP_LO_WORD = CLINT_MTIMECMP_LO_OFFSET >> 2;
    parameter logic [RV_ADDR_W-1:0] CLINT_MTIMECMP_HI_WORD = CLINT_MTIMECMP_HI_OFFSET >> 2;
    parameter logic [RV_ADDR_W-1:0] CLINT_MTIME_LO_WORD    = CLINT_MTIME_LO_OFFSET >> 2;
    parameter logic [RV_ADDR_W-1:0] CLINT_MTIME_HI_WORD    = CLINT_MTIME_HI_OFFSET >> 2;

    // CLINT read decode (unmapped words read zero)
    function automatic logic [RV_XLEN-1:0] clint_read_word(
        input logic [RV_ADDR_W-1:0] word_idx,
        input logic [RV_XLEN-1:0]   msip,
        input logic [63:0]          mtimecmp,
        input logic [63:0]          mtime
    );
        case (word_idx)
            CLINT_MSIP_WORD:        return msip;
            CLINT_MTIMECMP_LO_WORD: return mtimecmp[31:0];
            CLINT_MTIMECMP_HI_WORD: return mtimecmp[63:32];
            CLINT_MTIME_LO_WORD:    return mtime[31:0];
            CLINT_MTIME_HI_WORD:    return mtime[63:32];
            default:                return '0;
        endcase
    endfunction

    parameter int PLIC_PRIO_W = $clog2(PLIC_PRIORITY_MAX + 1);
    parameter int PLIC_ID_W   = $clog2(PLIC_SOURCE_COUNT + 1);
    parameter logic [RV_ADDR_W-1:0] PLIC_PRIORITY_WORD_BASE  = PLIC_PRIORITY_BASE_OFFSET >> 2;
    parameter logic [RV_ADDR_W-1:0] PLIC_PENDING_WORD        = PLIC_PENDING_OFFSET >> 2;
    parameter logic [RV_ADDR_W-1:0] PLIC_ENABLE_WORD_BASE    = PLIC_ENABLE_BASE_OFFSET >> 2;
    parameter logic [RV_ADDR_W-1:0] PLIC_ENABLE_WORD_STRIDE  = PLIC_ENABLE_CONTEXT_STRIDE >> 2;
    parameter logic [RV_ADDR_W-1:0] PLIC_THRESHOLD_WORD_BASE = PLIC_THRESHOLD_BASE_OFFSET >> 2;
    parameter logic [RV_ADDR_W-1:0] PLIC_CLAIM_WORD_BASE     = PLIC_CLAIM_COMPLETE_BASE_OFFSET >> 2;
    parameter logic [RV_ADDR_W-1:0] PLIC_CONTEXT_WORD_STRIDE = PLIC_CONTEXT_STRIDE >> 2;

    // Source index of a priority word, 0 when the word is not one
    function automatic logic [PLIC_ID_W-1:0] plic_priority_source(
        input logic [RV_ADDR_W-1:0] word_idx
    );
        for (int s = 1; s <= PLIC_SOURCE_COUNT; s++) begin
            if (word_idx == PLIC_PRIORITY_WORD_BASE + RV_ADDR_W'(s)) return PLIC_ID_W'(s);
        end
        return '0;
    endfunction

    function automatic logic plic_is_enable_word(
        input logic [RV_ADDR_W-1:0] word_idx, input int ctx
    );
        return word_idx == PLIC_ENABLE_WORD_BASE + PLIC_ENABLE_WORD_STRIDE * RV_ADDR_W'(ctx);
    endfunction

    function automatic logic plic_is_threshold_word(
        input logic [RV_ADDR_W-1:0] word_idx, input int ctx
    );
        return word_idx == PLIC_THRESHOLD_WORD_BASE + PLIC_CONTEXT_WORD_STRIDE * RV_ADDR_W'(ctx);
    endfunction

    function automatic logic plic_is_claim_word(
        input logic [RV_ADDR_W-1:0] word_idx, input int ctx
    );
        return word_idx == PLIC_CLAIM_WORD_BASE + PLIC_CONTEXT_WORD_STRIDE * RV_ADDR_W'(ctx);
    endfunction

    // Highest-priority candidate, lowest id on a tie, zero when none qualifies
    function automatic logic [PLIC_ID_W-1:0] plic_select_source(
        input logic [PLIC_SOURCE_COUNT:1] candidates,
        input logic [PLIC_PRIO_W-1:0]     prio [0:PLIC_SOURCE_COUNT]
    );
        logic [PLIC_ID_W-1:0]   best_id;
        logic [PLIC_PRIO_W-1:0] best_prio;
        best_id   = '0;
        best_prio = '0;
        for (int s = 1; s <= PLIC_SOURCE_COUNT; s++) begin
            if (candidates[s] && (prio[s] > best_prio)) begin
                best_id   = PLIC_ID_W'(s);
                best_prio = prio[s];
            end
        end
        return best_id;
    endfunction

    // PLIC read decode (unmapped words read zero); the claim word reads claim_id
    function automatic logic [RV_XLEN-1:0] plic_read_word(
        input logic [RV_ADDR_W-1:0]       word_idx,
        input logic [PLIC_PRIO_W-1:0]     prio [0:PLIC_SOURCE_COUNT],
        input logic [PLIC_SOURCE_COUNT:1] pending,
        input logic [PLIC_SOURCE_COUNT:1] enable [0:PLIC_CONTEXT_COUNT-1],
        input logic [PLIC_PRIO_W-1:0]     threshold [0:PLIC_CONTEXT_COUNT-1],
        input logic [PLIC_ID_W-1:0]       claim_id [0:PLIC_CONTEXT_COUNT-1]
    );
        logic [PLIC_ID_W-1:0] src;
        src = plic_priority_source(word_idx);
        if (src != '0) return RV_XLEN'(prio[src]);
        if (word_idx == PLIC_PENDING_WORD) return RV_XLEN'({pending, 1'b0});
        for (int c = 0; c < PLIC_CONTEXT_COUNT; c++) begin
            if (plic_is_enable_word(word_idx, c))    return RV_XLEN'({enable[c], 1'b0});
            if (plic_is_threshold_word(word_idx, c)) return RV_XLEN'(threshold[c]);
            if (plic_is_claim_word(word_idx, c))     return RV_XLEN'(claim_id[c]);
        end
        return '0;
    endfunction

    // A context's line: some pending source it enables outranks its threshold
    function automatic logic plic_context_eip(
        input logic [PLIC_SOURCE_COUNT:1] pending_bits,
        input logic [PLIC_SOURCE_COUNT:1] enable_bits,
        input logic [PLIC_PRIO_W-1:0]     prio [0:PLIC_SOURCE_COUNT],
        input logic [PLIC_PRIO_W-1:0]     threshold
    );
        for (int s = 1; s <= PLIC_SOURCE_COUNT; s++) begin
            if (pending_bits[s] && enable_bits[s] && (prio[s] > threshold)) return 1'b1;
        end
        return 1'b0;
    endfunction

    parameter int UART16550_CNT_W = $clog2(UART16550_FIFO_DEPTH) + 1;
    parameter logic [RV_ADDR_W-1:0] UART16550_WORD0 = UART16550_RBR_THR_DLL_OFFSET >> 2;
    parameter logic [RV_ADDR_W-1:0] UART16550_WORD1 = UART16550_MCR_OFFSET >> 2;
    parameter logic [3:0] UART16550_IIR_NONE    = 4'b0001;
    parameter logic [3:0] UART16550_IIR_RLS     = 4'b0110;
    parameter logic [3:0] UART16550_IIR_RDA     = 4'b0100;
    parameter logic [3:0] UART16550_IIR_TIMEOUT = 4'b1100;
    parameter logic [3:0] UART16550_IIR_THRE    = 4'b0010;

    // 1 start + 5..8 data + optional parity + 1 or 2 stop bits (LCR[3:0])
    function automatic logic [3:0] uart16550_char_bits_of(input logic [3:0] frame);
        return 4'd1 + 4'd5 + 4'(frame[1:0]) + 4'(frame[3]) + 4'd1 + 4'(frame[2]);
    endfunction

    // Clocks per character: prescale clocks per bit per divisor unit; a
    // divisor of 0 disables the baud generator (one clock per byte)
    function automatic logic [31:0] uart16550_char_clks_of(
        input logic [15:0] div, input logic [3:0] frame, input int divisor_prescale
    );
        return (div == '0) ? 32'd0 : (32'(div) * 32'(divisor_prescale)) * 32'(uart16550_char_bits_of(frame));
    endfunction

    // Receive timeout: four character times without a push or a pop (four
    // bit-less characters when the baud generator is off)
    function automatic logic [31:0] uart16550_timeout_clks_of(
        input logic [15:0] div, input logic [3:0] frame, input int divisor_prescale
    );
        return (div == '0) ? (32'(uart16550_char_bits_of(frame)) << 2)
                           : (uart16550_char_clks_of(div, frame, divisor_prescale) << 2);
    endfunction

    // Receive trigger: 1/4/8/14 bytes with the FIFO, any byte without it
    function automatic logic uart16550_rda_of(
        input logic                       fifo_en,
        input logic [1:0]                 trigger,
        input logic [UART16550_CNT_W-1:0] count
    );
        logic [UART16550_CNT_W-1:0] level;
        case (trigger)
            2'd0:    level = UART16550_CNT_W'(1);
            2'd1:    level = UART16550_CNT_W'(4);
            2'd2:    level = UART16550_CNT_W'(8);
            default: level = UART16550_CNT_W'(14);
        endcase
        return fifo_en ? (count >= level) : (count != '0);
    endfunction

    // IIR priority: line status, then received data or timeout, then THRE
    function automatic logic [3:0] uart16550_iir_id_of(
        input logic [2:0] ier,
        input logic       oe,
        input logic       rda_i,
        input logic       timeout_i,
        input logic       thre_int
    );
        if (ier[2] && oe)        return UART16550_IIR_RLS;
        if (ier[0] && rda_i)     return UART16550_IIR_RDA;
        if (ier[0] && timeout_i) return UART16550_IIR_TIMEOUT;
        if (ier[1] && thre_int)  return UART16550_IIR_THRE;
        return UART16550_IIR_NONE;
    endfunction

    // 16550 read decode (unmapped words read zero); rx_head is the FIFO head byte
    function automatic logic [RV_XLEN-1:0] uart16550_read_word(
        input logic [RV_ADDR_W-1:0] word_idx,
        input logic [7:0]           lcr,
        input logic [7:0]           dll,
        input logic [7:0]           dlm,
        input logic [3:0]           ier,
        input logic                 fifo_en,
        input logic [3:0]           iir_id,
        input logic [7:0]           scr,
        input logic [7:0]           msr,
        input logic [7:0]           lsr,
        input logic [4:0]           mcr,
        input logic                 dr,
        input logic [7:0]           rx_head
    );
        logic [7:0] byte0;
        logic [7:0] byte1;
        // +0/+1 are the divisor latch when DLAB is set
        byte0 = lcr[7] ? dll : (dr ? rx_head : 8'h00);
        byte1 = lcr[7] ? dlm : {4'b0000, ier};
        case (word_idx)
            UART16550_WORD0: return {lcr, fifo_en, fifo_en, 2'b00, iir_id, byte1, byte0};
            UART16550_WORD1: return {scr, msr, lsr, 3'b000, mcr};
            default:         return '0;
        endcase
    endfunction

    //----------------------------------------------------------
    // Bus and boot-ROM helpers used by n2l_bus and
    // n2l_boot_rom. Window constants are the package's own.
    //----------------------------------------------------------

    function automatic logic bus_addr_is_ram(input logic [RV_ADDR_W-1:0] address);
        return mem_addr_in_region(address, N2L_RAM_BASE_ADDR, RV_ADDR_W'(N2L_RAM_SIZE_BYTES));
    endfunction

    // The shared host window and its mailbox: device windows of n2l_hostwin
    function automatic logic bus_addr_is_hostwin(input logic [RV_ADDR_W-1:0] address);
        return mem_addr_in_region(address, N2L_N2L_HOSTWIN_BASE_ADDR, RV_ADDR_W'(N2L_N2L_HOSTWIN_SIZE_BYTES));
    endfunction

    function automatic logic bus_addr_is_mailbox(input logic [RV_ADDR_W-1:0] address);
        return mem_addr_in_region(address, N2L_N2L_MAILBOX_BASE_ADDR, RV_ADDR_W'(N2L_N2L_MAILBOX_SIZE_BYTES));
    endfunction

    function automatic logic bus_addr_is_clint(input logic [RV_ADDR_W-1:0] address);
        return mem_addr_in_region(address, N2L_CLINT_BASE_ADDR, RV_ADDR_W'(N2L_CLINT_SIZE_BYTES));
    endfunction

    function automatic logic bus_addr_is_plic(input logic [RV_ADDR_W-1:0] address);
        return mem_addr_in_region(address, N2L_PLIC_BASE_ADDR, RV_ADDR_W'(N2L_PLIC_SIZE_BYTES));
    endfunction

    function automatic logic bus_addr_is_uart(input logic [RV_ADDR_W-1:0] address);
        return mem_addr_in_region(address, N2L_UART16550_BASE_ADDR, RV_ADDR_W'(N2L_UART16550_SIZE_BYTES));
    endfunction

    function automatic logic bus_addr_is_vga(input logic [RV_ADDR_W-1:0] address);
        return mem_addr_in_region(address, N2L_N2L_VGA_BASE_ADDR, RV_ADDR_W'(N2L_N2L_VGA_SIZE_BYTES));
    endfunction

    // PS/2 device window: the canonical occupant of the low MMIO base
    function automatic logic bus_addr_is_ps2(input logic [RV_ADDR_W-1:0] address);
        return mem_addr_in_region(address, N2L_N2L_PS2_BASE_ADDR, RV_ADDR_W'(N2L_N2L_PS2_SIZE_BYTES));
    endfunction

    // Unmapped: neither RAM nor a device window (the rest of the MMIO
    // aperture included; the PS/2 window is mapped but access-checked; the
    // shared window and mailbox are device windows)
    function automatic logic bus_addr_is_unmapped(input logic [RV_ADDR_W-1:0] address);
        return !bus_addr_is_ram(address) && !bus_addr_is_clint(address) && !bus_addr_is_plic(address) &&
               !bus_addr_is_uart(address) && !bus_addr_is_vga(address) && !bus_addr_is_ps2(address) &&
               !bus_addr_is_hostwin(address) && !bus_addr_is_mailbox(address);
    endfunction

    // PS/2 local register selector of a window address: 0 DATA, 1 STATUS,
    // 2 CONTROL, 3 for every other offset (the peripheral answers 3 with an
    // error, but the platform check below never lets it be issued)
    parameter logic [1:0] PS2_REG_DATA    = 2'd0;
    parameter logic [1:0] PS2_REG_STATUS  = 2'd1;
    parameter logic [1:0] PS2_REG_CONTROL = 2'd2;
    parameter logic [1:0] PS2_REG_INVALID = 2'd3;

    function automatic logic [1:0] ps2_register_select(input logic [RV_ADDR_W-1:0] address);
        logic [RV_ADDR_W-1:0] offset;
        offset = address - N2L_N2L_PS2_BASE_ADDR;
        if (offset == MMIO_PS2_DATA_OFFSET)    return PS2_REG_DATA;
        if (offset == MMIO_PS2_STATUS_OFFSET)  return PS2_REG_STATUS;
        if (offset == MMIO_PS2_CONTROL_OFFSET) return PS2_REG_CONTROL;
        return PS2_REG_INVALID;
    endfunction

    // The one legality predicate of a PS/2 window access (input/HAS.md
    // "Outer adapter"): evaluated on the Q102H effective address and request
    // metadata BEFORE the core issues (a failure is the load/store access
    // fault of that access), and re-evaluated by n2l_bus on the Q103H request
    // it does issue. Legal: a naturally aligned full-word read of DATA,
    // STATUS or CONTROL, or a naturally aligned full-word write of CONTROL
    // with no bit above bit 2 set. A page-table-walk read, an lr/sc/amo, any
    // narrower width, any misalignment, any other offset, and any other write
    // are illegal and must never reach the peripheral (a rejected DATA read
    // must not pop).
    function automatic logic ps2_access_is_legal(
        input logic [RV_ADDR_W-1:0] address,
        input logic                 is_write,
        input logic                 is_word,
        input logic [RV_XLEN-1:0]   wr_data,
        input logic                 is_atomic,
        input logic                 is_pte
    );
        logic [1:0] sel;
        sel = ps2_register_select(address);
        if (!is_word || (address[1:0] != 2'b00) || is_atomic || is_pte) return 1'b0;
        if (sel == PS2_REG_INVALID) return 1'b0;
        if (is_write) return (sel == PS2_REG_CONTROL) && ((wr_data & ~MMIO_PS2_CONTROL_WR_MASK) == '0);
        return 1'b1;
    endfunction

    // Boot ROM window: depth lines from the window's first line address
    function automatic logic boot_rom_line_in_window(
        input logic [CACHE_LINE_ADDR_W-1:0] line_addr,
        input logic [CACHE_LINE_ADDR_W-1:0] base_line,
        input logic [CACHE_LINE_ADDR_W-1:0] depth_lines
    );
        return (line_addr >= base_line) && (line_addr < base_line + depth_lines);
    endfunction


    // n2l_warm_reset phase (module-private; types live in packages, RTL BKM)
    typedef enum logic [3:0] {
        PHASE_READY        = 4'd0,
        PHASE_QUIESCE      = 4'd1,
        PHASE_SAFE_WAIT    = 4'd2,
        PHASE_RESET_HOLD   = 4'd3,
        PHASE_RELEASE_WAIT = 4'd4,
        PHASE_FAULT        = 4'd15
    } t_warm_reset_phase;
endpackage
