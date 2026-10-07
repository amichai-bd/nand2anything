// Type-only package of n2l_ps2's module-private record. It declares no
// constants, so the PS/2 and JTAG keyboard closures that do not list n2l_pkg
// gain no unused-parameter lint (RTL BKM "Types and shared constants live in
// packages").
package n2l_ps2_pkg;
    // n2l_ps2
    typedef struct packed {
        logic enable;
        logic [2:0] rd, wr;
        logic [3:0] count;
        logic overflow, parity, frame, error_seen, activity;
        logic response_valid, response_error;
        logic [31:0] response_data;
    } t_ps2_state;
endpackage
