// Type-only package of the memory controller's pending-read records. It
// declares no constants, so the closures that compile n2l_mc_read_queue
// without n2l_pkg or n2l_sdram_pkg gain no unused-parameter lint (RTL BKM
// "Types and shared constants live in packages").
package n2l_mc_types_pkg;
    // Cache-line address (address >> 4): n2l_pkg::CACHE_LINE_ADDR_W bits
    typedef logic [27:0] t_mc_line_addr;

    // Stable read-request owner ID of n2l_mem_ctrl's line channels
    typedef logic [2:0] t_mc_req_id;

    // n2l_mc_read_queue: one pending read
    typedef struct packed {
        t_mc_line_addr line;
        t_mc_req_id    owner;
        logic          demand;
    } t_mc_read_queue_entry;
endpackage
