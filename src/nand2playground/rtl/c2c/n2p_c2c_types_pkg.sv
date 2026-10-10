// Type-only package of the c2c link (wiki/src/nand2playground/c2c/HAS.md).
// It holds no constants, so n2p_c2c_link can be compiled without the frame
// and control-register constants of n2p_c2c_pkg.
package n2p_c2c_types_pkg;
    // n2p_c2c_link transmit half: IDLE loads a nibble, SETUP toggles the
    // request one cycle later, WAIT holds both until the peer's acknowledge
    // equals the request level.
    typedef enum logic [1:0] {
        TX_IDLE,
        TX_SETUP,
        TX_WAIT
    } link_tx_state_t;
endpackage
