`verilator_config
// The board reset asserts asynchronously and releases on the 25 MHz domain;
// c2c engine uses it synchronously, common UART/CDC blocks asynchronously.
// Match only this composed reset, never disable SYNCASYNCNET globally.
lint_off -rule SYNCASYNCNET -file "*src/common/rtl/n2a_reset_sync.sv" -match "*u_board.u_reset.stages_q*"
