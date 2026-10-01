// nand2playground SDRAM baseline package. Adapted from this repository's
// src/nand2linux/rtl/ls/n2l_sdram_pkg.sv at local-N2P-01's base revision.
// MAFIA ancestry and MIT notice: src/nand2playground/LICENSE-MAFIA.
//----------------------------------------------------------
// 1. The SDR SDRAM timing profile of the DE10-Lite part (ISSI IS42S16320D,
//    64 MB, 16-bit): the conservative 25 MHz / CL2 / BL8 constants of the
//    MAFIA controller, kept as cycle counts (#52 runs them at 25 MHz).
// 2. The 26-bit device geometry: bank[25:24], row[23:11], column[10:1].
// 3. The command, phase, and state records of n2l_sdram_ctrl.
// 4. The write-buffer depth and records of n2l_mem_ctrl.
//----------------------------------------------------------
// Adapted from src/rtl/mafia/sdram/mafia_sdram_pkg.sv (MSDRAM_ -> SDRAM_,
// same values); see MAS_memory_controller.md "MAFIA Adaptation".
//----------------------------------------------------------

package n2p_sdram_pkg;

    // Power-up wait before the first command (200 us at 25 MHz)
    localparam int SDRAM_POWERUP_CYCLES   = 5000;
    // Refresh requested at this age and asserted never to exceed the deadline
    // (8192 rows in 64 ms at 25 MHz is 195 cycles)
    localparam int SDRAM_REFRESH_INTERVAL = 160;
    localparam int SDRAM_REFRESH_DEADLINE = 195;
    localparam int SDRAM_CAS_LATENCY      = 2;
    // Beats after the READ command at which the controller samples the first
    // data beat. Settled by -mem_ctrl_smoke (mc-read-word-*): the device
    // samples the command half a cycle after the controller's edge and drives
    // beat 0 two device edges later, which is 1.5 controller cycles after the
    // command, so the controller's edge CL cycles after the command sees it
    // (CL + 1 captures the burst shifted by one beat). MAFIA's value.
    localparam int SDRAM_READ_CAPTURE     = SDRAM_CAS_LATENCY;
    localparam int SDRAM_BURST_BEATS      = 8;
    localparam int SDRAM_TRP              = 2;
    localparam int SDRAM_TRCD             = 2;
    localparam int SDRAM_TRC              = 3;
    localparam int SDRAM_TWR              = 2;
    localparam int SDRAM_TMRD             = 2;
    // Mode register: CL2, sequential, burst length 8
    localparam logic [12:0] SDRAM_MODE_VALUE = 13'h023;

    // Geometry: 4 banks x 8192 rows x 1024 columns x 16 bits = 64 MiB
    localparam int SDRAM_ADDR_W = 26;
    localparam int SDRAM_BANK_W = 2;
    localparam int SDRAM_ROW_W  = 13;
    localparam int SDRAM_COL_W  = 10;
    localparam int SDRAM_DATA_W = 16;
    localparam int SDRAM_LINE_W = SDRAM_DATA_W * SDRAM_BURST_BEATS;   // 128
    localparam int SDRAM_MASK_W = SDRAM_LINE_W / 8;                    // 16 bytes

    typedef enum logic [2:0] {
        SDRAM_NOP_CMD       = 3'b111,
        SDRAM_READ_CMD      = 3'b101,
        SDRAM_WRITE_CMD     = 3'b100,
        SDRAM_ACTIVATE_CMD  = 3'b011,
        SDRAM_PRECHARGE_CMD = 3'b010,
        SDRAM_REFRESH_CMD   = 3'b001,
        SDRAM_MODE_CMD      = 3'b000
    } t_sdram_command;

    typedef enum logic [3:0] {
        SDRAM_POWERUP, SDRAM_INIT_PRECHARGE, SDRAM_INIT_REFRESH,
        SDRAM_MODE, SDRAM_WAIT, SDRAM_IDLE, SDRAM_ACTIVATE,
        SDRAM_READ, SDRAM_WRITE, SDRAM_RECOVERY, SDRAM_PRECHARGE,
        SDRAM_REFRESH, SDRAM_COMPLETE,
        // Warm reset (#88, wiki/src/nand2linux/reset/MAS.md): parked with every
        // bank closed, refresh still serviced, no request accepted
        SDRAM_SAFE_HOLD
    } t_sdram_phase;

    // The captured operation and the sequencer state (one record, one flop)
    typedef struct packed {
        t_sdram_phase             phase;
        t_sdram_phase             after_wait;
        logic [12:0]              count;
        logic [7:0]               refresh_age;
        logic [3:0]               init_refreshes;
        logic                     initialized;
        // Warm reset (#88): parked in SAFE_HOLD (a refresh returns there), the
        // first IDLE after (re)initialisation has been reached, a REINIT chain
        // is running (the cold chain minus the power-up wait)
        logic                     parked;
        logic                     ready;
        logic                     reinit;
        logic                     write;
        logic [SDRAM_ADDR_W-1:0]  address;
        logic [SDRAM_MASK_W-1:0]  mask;
        logic [SDRAM_LINE_W-1:0]  write_data;
        logic [SDRAM_LINE_W-1:0]  read_data;
    } t_sdram_state;


endpackage
