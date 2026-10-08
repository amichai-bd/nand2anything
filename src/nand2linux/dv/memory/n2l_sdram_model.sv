// nand2linux pin-level SDR SDRAM device model (platform/MAS.md "SDRAM command sequencer")
//----------------------------------------------------------
// 1. Decode the command pins at every device clock edge (DRAM_CLK = ~clk of
//    the controller) and check the protocol: power-up length, tRP, tRCD,
//    tRC, tWR, tRAS, the refresh interval, the mode word, closed/open banks,
//    4-aligned columns, no overlapping bursts.
// 2. Serve CL2 BL4 read bursts (beat 0 after device edge n + CL - 1) from a halfword storage (with written bits) over the whole
//    64 MiB (word index = (bank << 22) | (row << 10) | column;
//    each x32 beat addresses two halfwords at byte offset >> 1)
//    and apply masked write bursts (DQM[3:0] per beat, JEDEC write mask).
// 3. Return a poison halfword for never-written locations (the two halves
//    of the flat RAM's UNWRITTEN_WORD) or $fatal on them (ALLOW_UNWRITTEN).
// 4. Expose the backdoor the DV harness loads images through.
//----------------------------------------------------------
// The device drives read data at its own edge with a nonblocking assignment
// and no fixed delay (the controller samples half a cycle later, whatever
// the period), honours DQM as a write mask, and adds the poison and the
// backdoor to the protocol checks
// (platform/MAS.md "SDRAM command sequencer"). Simulation-only behavioral
// model, like n2l_ram; the board part is the ISSI IS42S16320D.
//----------------------------------------------------------

`include "src/common/rtl/macros.vh"

module n2l_sdram_model #(
    // 1: a never-written halfword reads UNWRITTEN_HALF and is counted;
    // 0: it is a fatal protocol error (the smoke's strict instance)
    parameter bit          ALLOW_UNWRITTEN = 1'b1,
    parameter logic [15:0] UNWRITTEN_HALF  = 16'ha5a5,
    // 1: a PRECHARGE that truncates a read burst is fatal; 0: it is only
    // counted in `truncating_precharges` (the G3 fixture's probe instance,
    // which proves the rule at the pins without ending the simulation)
    parameter bit          FATAL_TRUNCATE  = 1'b1,
    parameter int CLOCK_HZ = 25_000_000,
    // Fast fixtures model a bounded pad-to-IO-register propagation; the
    // independent Python pin oracle separately tests its min/max envelope.
    parameter int IO_DELAY_PS = 0
)
(
    input  logic        rst,
    input  logic        dram_clk,
    input  logic [12:0] addr,
    input  logic [1:0]  bank,
    input  logic        ras_n,
    input  logic        cas_n,
    input  logic        we_n,
    input  logic        cke,
    input  logic        cs_n,
    input  logic [3:0]  dqm,
    inout  tri   [31:0] dq,
    output int          refreshes,
    output int          reads,
    output int          writes,
    output int          unwritten_reads,
    // Public record of the last column command (DV harness placement witness):
    // a count that steps once per READ/WRITE command, whether it was a write,
    // and the burst's byte offset inside the RAM window (the line address).
    // The harness samples them once per controller clock after the device edge.
    output int          event_count,
    output logic        event_write,
    output int          event_offset
);

    localparam int POWERUP_MIN = CLOCK_HZ / 5000;
    localparam int REFRESH_MAX = CLOCK_HZ / 128000;
    localparam int TRC_MIN = (60 * (CLOCK_HZ / 1000000) + 999) / 1000;
    localparam int TRP_MIN = (15 * (CLOCK_HZ / 1000000) + 999) / 1000;
    localparam int TRAS_MIN = CLOCK_HZ == 100_000_000 ? 4 : 2;
    localparam int TWR_MIN = (14 * (CLOCK_HZ / 1000000) + 999) / 1000;
    localparam int MODE_REFRESHES  = 8;
    // Device edges from the READ edge to the edge beat 0 leaves at. The
    // IS42S16320D at CL2 launches beat 0 after edge n + CL - 1 (plus tAC) and
    // holds it to edge n + CL (plus tOH); this zero-delay model drives it with
    // a nonblocking assignment at edge n + CL - 1, so the controller samples
    // it half a cycle later, CL - 1 controller cycles after the READ command,
    // the capture the boards use (platform/MAS.md "SDRAM device clock and
    // read capture").
    localparam int READ_LAUNCH     = n2l_sdram_pkg::SDRAM_CAS_LATENCY - 1;

    // Storage indexed by the halfword index (byte offset >> 1), with one
    // written bit per halfword: never-written halfwords read the poison. A
    // dense array (64 MiB + 4 MiB) instead of an associative one: a loaded
    // Linux image is ~10^7 halfwords, which a per-key tree held in ~0.5 GiB.
    localparam int HALVES = 1 << n2l_sdram_pkg::SDRAM_HALF_ADDR_W;
    logic [15:0] storage [0:HALVES-1];
    logic [31:0] written [0:HALVES/32-1];
    initial foreach (written[i]) written[i] = '0;

    function automatic bit is_written(input logic [n2l_sdram_pkg::SDRAM_HALF_ADDR_W-1:0] key);
        return written[key[n2l_sdram_pkg::SDRAM_HALF_ADDR_W-1:5]][key[4:0]];
    endfunction

    function automatic void store_half(input logic [n2l_sdram_pkg::SDRAM_HALF_ADDR_W-1:0] key,
                                       input logic [15:0] value);
        storage[key] = value;
        written[key[n2l_sdram_pkg::SDRAM_HALF_ADDR_W-1:5]][key[4:0]] = 1'b1;
    endfunction

    logic [31:0] device_data;
    logic        device_drive;
    // Capture each beat in an automatic task frame before scheduling it.
    // A delayed NBA whose RHS is a shared compiler temporary can be overwritten
    // by the next 10 ns beat while this 12 ns input-path delay is outstanding.
    task automatic publish_read(input logic [31:0] beat, input logic drive);
        if (IO_DELAY_PS == 0) begin
            device_data <= beat;
            device_drive <= drive;
        end else begin
            fork
                begin
                    #(IO_DELAY_PS * 1ps);
                    device_data <= beat;
                    device_drive <= drive;
                end
            join_none
        end
    endtask
    logic [12:0] open_row      [0:3];
    bit          bank_open     [0:3];
    int          last_activate [0:3];
    int          last_precharge[0:3];
    int          cycle;
    int          last_refresh;
    int          last_write;
    int          burst_base;
    int          write_remaining;
    int          read_remaining;
    int          read_due;
    int          write_index;
    int          read_index;
    bit          initialized;
    int          truncating_precharges;

    assign dq = device_drive ? device_data : 32'hzzzzzzzz;

    // N2L_RTL_EXCEPTION: ram - simulation-only device model state (no reset
    // pin on the part; the counters start at time 0).
    // Protocol state of the device process. The part has no reset pin, so `rst`
    // only gates command decoding: a controller that restarts its power-up
    // sequence in the same simulation (a harness resetting the SoC between
    // programs) would otherwise meet a device that is already initialized,
    // owes a refresh and may hold a burst. `reinitialize` is the DV-only
    // protocol reset for that harness (n2l_halt_fixture calls it under
    // SoC reset, from its image-load edge): it restores the time-0 protocol
    // state and counters exactly, keeps the storage (the loaded image
    // and every written halfword survive, as the flat RAM's did), and relaxes
    // no timing check: the following power-up must again be POWERUP_MIN device
    // cycles, eight refreshes and the mode word.
    function automatic void reinitialize();
        device_drive    = 1'b0;
        device_data     = '0;
        cycle           = 0;
        last_refresh    = -100;
        last_write      = -100;
        burst_base      = 0;
        write_remaining = 0;
        read_remaining  = 0;
        read_due        = 0;
        write_index     = 0;
        read_index      = 0;
        initialized     = 1'b0;
        refreshes       = 0;
        reads           = 0;
        writes          = 0;
        unwritten_reads = 0;
        truncating_precharges = 0;
        event_count     = 0;
        event_write     = 1'b0;
        event_offset    = 0;
        for (int b = 0; b < 4; b++) begin
            bank_open[b]      = 1'b0;
            open_row[b]       = '0;
            last_precharge[b] = -100;
            last_activate[b]  = -100;
        end
    endfunction

    initial reinitialize();

    // The poison-aware halfword read. `index` is an int for its arithmetic
    // callers; only its halfword-address bits select a key.
    /* verilator lint_off UNUSEDSIGNAL */
    function automatic logic [15:0] read_half(input int index);
    /* verilator lint_on UNUSEDSIGNAL */
        logic [n2l_sdram_pkg::SDRAM_HALF_ADDR_W-1:0] key;
        key = n2l_sdram_pkg::SDRAM_HALF_ADDR_W'(index);
        return is_written(key) ? storage[key] : UNWRITTEN_HALF;
    endfunction

    // A masked write of one beat: unmasked bytes must be known; a masked byte
    // keeps its old value (the poison when the halfword was never written)
    function automatic void write_half(input int index, input logic [15:0] beat,
                                       input logic mask_low, input logic mask_high,
                                       input string what);
        logic [n2l_sdram_pkg::SDRAM_HALF_ADDR_W-1:0] key;
        logic [15:0] merged;
        key    = n2l_sdram_pkg::SDRAM_HALF_ADDR_W'(index);
        merged = read_half(index);
        if (!mask_low) begin
            if ($isunknown(beat[7:0])) $fatal(1, "n2l_sdram_model: unknown %s (low)", what);
            merged[7:0] = beat[7:0];
        end
        if (!mask_high) begin
            if ($isunknown(beat[15:8])) $fatal(1, "n2l_sdram_model: unknown %s (high)", what);
            merged[15:8] = beat[15:8];
        end
        if (!mask_low || !mask_high) store_half(key, merged);
    endfunction

    //----------------------------------------------------------
    // Backdoor (DV harness image load, platform/DV.md)
    //----------------------------------------------------------

    // `offset` is the byte offset inside the RAM window (word aligned); its
    // byte bit 0 never selects a halfword.
    /* verilator lint_off UNUSEDSIGNAL */
    function automatic void backdoor_write_word(input logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0] offset,
                                                input logic [31:0] word);
    /* verilator lint_on UNUSEDSIGNAL */
        store_half(offset[n2l_sdram_pkg::SDRAM_ADDR_W-1:1], word[15:0]);
        store_half(offset[n2l_sdram_pkg::SDRAM_ADDR_W-1:1] + 1'b1, word[31:16]);
    endfunction

    /* verilator lint_off UNUSEDSIGNAL */
    function automatic logic [31:0] backdoor_read_word(input logic [n2l_sdram_pkg::SDRAM_ADDR_W-1:0] offset);
    /* verilator lint_on UNUSEDSIGNAL */
        logic [n2l_sdram_pkg::SDRAM_HALF_ADDR_W-1:0] low_key;
        logic [n2l_sdram_pkg::SDRAM_HALF_ADDR_W-1:0] high_key;
        logic [15:0] low_half;
        logic [15:0] high_half;
        low_key   = offset[n2l_sdram_pkg::SDRAM_ADDR_W-1:1];
        high_key  = low_key + 1'b1;
        low_half  = is_written(low_key) ? storage[low_key] : UNWRITTEN_HALF;
        high_half = is_written(high_key) ? storage[high_key] : UNWRITTEN_HALF;
        return {high_half, low_half};
    endfunction

    //----------------------------------------------------------
    // Device
    //----------------------------------------------------------

    // Independent pin-level subset: CL2/BL4, explicit precharge, four banks.
    // Timing bounds come from the ISSI datasheet, not from the controller's
    // constants (only the profile record is shared through the package).
    // N2L_RTL_EXCEPTION: ram - simulation-only behavioral device process
    // clocked by the device clock pin (the inverted controller clock).
    always @(posedge dram_clk) begin : device
        logic [2:0] command;
        cycle++;
        if (!rst && cke && !cs_n) begin
            command = {ras_n, cas_n, we_n};
            if (initialized && (cycle - last_refresh > REFRESH_MAX))
                $fatal(1, "n2l_sdram_model: refresh interval exceeded");
            // A write burst in progress takes this edge's beat (masked bytes kept)
            if (write_remaining != 0) begin
                write_half(burst_base + 2 * write_index, dq[15:0], dqm[0], dqm[1], "write beat low");
                write_half(burst_base + 2 * write_index + 1, dq[31:16], dqm[2], dqm[3], "write beat high");
                write_index++;
                write_remaining--;
                last_write = cycle;
            end
            case (command)
                // PRECHARGE (one bank or all)
                3'b010: begin
                    if (cycle < POWERUP_MIN) $fatal(1, "n2l_sdram_model: powerup too short");
                    if (write_remaining != 0 || cycle - last_write < TWR_MIN)
                        $fatal(1, "n2l_sdram_model: early write precharge");
                    // JEDEC: a PRECHARGE before READ + BL truncates the burst
                    // (one at READ + BL lets the remaining beats finish)
                    // (read_due - READ_LAUNCH is the READ edge)
                    if (read_remaining != 0 &&
                        cycle - (read_due - READ_LAUNCH) < n2l_sdram_pkg::SDRAM_BURST_BEATS) begin
                        truncating_precharges++;
                        if (FATAL_TRUNCATE) $fatal(1, "n2l_sdram_model: precharge truncates a read burst");
                    end
                    for (int b = 0; b < 4; b++) begin
                        if (addr[10] || (b == int'(bank))) begin
                            if (bank_open[b] && (cycle - last_activate[b] < TRAS_MIN))
                                $fatal(1, "n2l_sdram_model: tRAS");
                            bank_open[b]      = 1'b0;
                            last_precharge[b] = cycle;
                        end
                    end
                end
                // REFRESH
                3'b001: begin
                    for (int b = 0; b < 4; b++) begin
                        if (bank_open[b] || (cycle - last_precharge[b] < TRP_MIN))
                            $fatal(1, "n2l_sdram_model: refresh with open bank/tRP");
                    end
                    if (cycle - last_refresh < TRC_MIN) $fatal(1, "n2l_sdram_model: tRC");
                    last_refresh = cycle;
                    refreshes++;
                end
                // MODE REGISTER SET
                3'b000: begin
                    if ((refreshes < MODE_REFRESHES) || (addr != n2l_sdram_pkg::SDRAM_MODE_VALUE) || (bank != '0))
                        $fatal(1, "n2l_sdram_model: initialization/mode mismatch");
                    initialized = 1'b1;
                end
                // ACTIVATE
                3'b011: begin
                    if (!initialized || bank_open[bank] ||
                        (cycle - last_precharge[bank] < TRP_MIN) || (cycle - last_refresh < TRC_MIN))
                        $fatal(1, "n2l_sdram_model: invalid ACT timing/state");
                    if (addr[12]) $fatal(1, "n2l_sdram_model: row exceeds 64 MiB map");
                    bank_open[bank]     = 1'b1;
                    open_row[bank]      = addr;
                    last_activate[bank] = cycle;
                end
                // WRITE / READ
                3'b100, 3'b101: begin
                    if (!initialized || !bank_open[bank] ||
                        (cycle - last_activate[bank] < TRP_MIN) || addr[10] || (addr[1:0] != 2'b0))
                        $fatal(1, "n2l_sdram_model: invalid column command");
                    if (read_remaining != 0 || write_remaining != 0)
                        $fatal(1, "n2l_sdram_model: overlapping burst");
                    burst_base = (int'(bank) << 23) | (int'(open_row[bank][11:0]) << 11) | (int'(addr[9:0]) << 1);
                    event_count++;
                    event_write  = (command == 3'b100);
                    event_offset = burst_base * 2;
                    if (command == 3'b100) begin
                        // Beat 0 of the write is on the pins with the command
                        write_half(burst_base, dq[15:0], dqm[0], dqm[1], "first write low");
                        write_half(burst_base + 1, dq[31:16], dqm[2], dqm[3], "first write high");
                        write_index     = 1;
                        write_remaining = n2l_sdram_pkg::SDRAM_BURST_BEATS - 1;
                        last_write      = cycle;
                        writes++;
                    end else begin
                        read_due       = cycle + READ_LAUNCH;
                        read_remaining = n2l_sdram_pkg::SDRAM_BURST_BEATS;
                        read_index     = 0;
                        reads++;
                    end
                end
                // NOP
                3'b111: begin end
                default: $fatal(1, "n2l_sdram_model: unexpected command %b", command);
            endcase
            // Read beats leave at this edge (beat 0 at READ + READ_LAUNCH); the
            // controller samples them half a cycle later on its own rising edge
            if ((read_remaining != 0) && (cycle >= read_due)) begin
                if (!is_written(n2l_sdram_pkg::SDRAM_HALF_ADDR_W'(burst_base + 2 * read_index)) ||
                    !is_written(n2l_sdram_pkg::SDRAM_HALF_ADDR_W'(burst_base + 2 * read_index + 1))) begin
                    if (!ALLOW_UNWRITTEN) $fatal(1, "n2l_sdram_model: unwritten read");
                    unwritten_reads++;
                end
                publish_read({read_half(burst_base + 2 * read_index + 1), read_half(burst_base + 2 * read_index)}, 1'b1);
                read_index++;
                read_remaining--;
            end else if (device_drive) begin
                // Schedule release only while the part still owns DQ. Idle
                // edges need no redundant delayed task or publication.
                publish_read('0, 1'b0);
            end
        end
    end

endmodule
