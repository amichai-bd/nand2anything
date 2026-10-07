// nand2linux SDRAM stack package (platform/MAS.md "SDRAM command sequencer")
//----------------------------------------------------------
// 1. The SDR SDRAM timing profile of the board part (ISSI IS42S16320D,
//    64 MB mapped, 32-bit): conservative 25 MHz / CL2 / BL4 timings, kept as cycle
//    counts (run at 25 MHz).
// 2. The 26-bit device geometry: bank[25:24], row[23:12] (pin A12=0), column[11:2].
// 3. The command, phase, and state records of n2l_sdram_ctrl.
// 4. The write-buffer depth and records of n2l_mem_ctrl.
//----------------------------------------------------------
// Constants use the SDRAM_ prefix; see platform/MAS.md "SDRAM command sequencer".
//----------------------------------------------------------

package n2l_sdram_pkg;

    // Profile record: the clock the counts below were derived for
    localparam int SDRAM_CLOCK_HZ         = 25000000;
    // Power-up wait before the first command (200 us at 25 MHz)
    localparam int SDRAM_POWERUP_CYCLES   = 5000;
    // Refresh requested at this age and asserted never to exceed the deadline
    // (8192 rows in 64 ms at 25 MHz is 195 cycles)
    localparam int SDRAM_REFRESH_INTERVAL = 160;
    localparam int SDRAM_REFRESH_DEADLINE = 195;
    // An idle engine refreshes once the age reaches the interval minus this
    // margin, so a refresh rarely has to be forced in front of a request
    localparam int SDRAM_REFRESH_EARLY_MARGIN = 32;
    localparam int SDRAM_CAS_LATENCY      = 2;
    // Beats after the READ command at which the controller samples the first
    // data beat, the one rule for simulation and boards (platform/MAS.md
    // "SDRAM device clock and read capture"): the device samples the command half a cycle
    // after the controller's edge (DRAM_CLK = ~clk) and drives beat 0 after
    // its edge CL - 1 later, so the controller's edge CL - 1 cycles after the
    // command samples it (CL captures the burst shifted by one beat).
    localparam int SDRAM_READ_CAPTURE     = SDRAM_CAS_LATENCY - 1;
    localparam int SDRAM_BURST_BEATS      = 4;
    localparam int SDRAM_TRP              = 2;
    localparam int SDRAM_TRCD             = 2;
    localparam int SDRAM_TRC              = 3;
    localparam int SDRAM_TWR              = 2;
    localparam int SDRAM_TMRD             = 2;
    // Mode register: CL2, sequential, burst length 4
    localparam logic [12:0] SDRAM_MODE_VALUE = 13'h022;

    // Geometry: 4 banks x 4096 mapped rows x 1024 columns x 32 bits = 64 MiB;
    // the devices have 8192 rows, but their row pin A12 stays zero
    localparam int SDRAM_ADDR_W = 26;
    localparam int SDRAM_BANK_W = 2;
    localparam int SDRAM_ROW_W  = 12;
    localparam int SDRAM_COL_W  = 10;
    localparam int SDRAM_DATA_W = 32;
    localparam int SDRAM_LINE_W = SDRAM_DATA_W * SDRAM_BURST_BEATS;   // 128
    localparam int SDRAM_MASK_W = SDRAM_LINE_W / 8;                    // 16 bytes
    localparam int SDRAM_HALF_ADDR_W = SDRAM_ADDR_W - 1;               // halfword index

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
        // Warm reset (wiki/src/nand2linux/reset/MAS.md): parked with every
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
        // Warm reset: parked in SAFE_HOLD (a refresh returns there), the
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

    //----------------------------------------------------------
    // Memory controller (n2l_mem_ctrl)
    //----------------------------------------------------------

    // Write buffer: evictions and bypass stores, merged per line
    localparam int MC_WB_DEPTH  = 4;
    // At this many entries the next operation is a write
    localparam int MC_WB_URGENT = 2;
    localparam int MC_WB_PTR_W  = $clog2(MC_WB_DEPTH);
    localparam int MC_WB_CNT_W  = $clog2(MC_WB_DEPTH + 1);
    // A read slot valid this long has been dropped
    localparam int MC_SLOT_TIMEOUT = 8192;

    // Which line channel owns the read in flight
    typedef enum logic [1:0] {
        MC_OWNER_NONE  = 2'd0,
        MC_OWNER_FETCH = 2'd1,
        MC_OWNER_DATA  = 2'd2,
        MC_OWNER_FILL  = 2'd3
    } t_mc_owner;

    typedef struct packed {
        logic                     valid;
        logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] line_addr;   // absolute line address (address >> 4)
        logic [SDRAM_LINE_W-1:0]  line;
        logic [SDRAM_MASK_W-1:0]  mask;
    } t_mc_wb_entry;

    //----------------------------------------------------------
    // Memory-controller helpers of n2l_mem_ctrl,
    // used by its assertions. The write buffer is passed explicitly.
    //----------------------------------------------------------

    // The line lies inside the RAM window (the 64 MiB of the part)
    function automatic logic mem_ctrl_line_in_window(
        input logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] line_addr
    );
        return ({line_addr, {n2l_pkg::CACHE_LINE_OFFSET_W{1'b0}}} - n2l_pkg::N2L_RAM_BASE_ADDR) < 32'(n2l_pkg::N2L_RAM_SIZE_BYTES);
    endfunction

    // Reference merge of buffered bytes over a returned line (same rule as the
    // controller's forwarding, written once more for the assertion)
    function automatic logic [n2l_pkg::CACHE_LINE_W-1:0] mem_ctrl_fwd_check(
        input logic [n2l_pkg::CACHE_LINE_W-1:0]      base,
        input logic [n2l_pkg::CACHE_LINE_ADDR_W-1:0] line_addr,
        input t_mc_wb_entry                                 wb [0:MC_WB_DEPTH-1]
    );
        logic [n2l_pkg::CACHE_LINE_W-1:0] merged;
        merged = base;
        for (int i = 0; i < MC_WB_DEPTH; i++)
            if (wb[i].valid && (wb[i].line_addr == line_addr))
                for (int b = 0; b < SDRAM_MASK_W; b++)
                    if (wb[i].mask[b]) merged[b*8 +: 8] = wb[i].line[b*8 +: 8];
        return merged;
    endfunction

endpackage
