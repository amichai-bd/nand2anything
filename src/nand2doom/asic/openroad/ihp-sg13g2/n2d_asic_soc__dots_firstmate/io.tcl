# Explicit padless digital pins on the Metal2/Metal3 grids. No random IO mode.
set groups [dict create \
  bottom {clk_i clock_ready_i halt_ack_o initialized_o ps2_clk_i ps2_data_i reset_active_o reset_ni uart_rx_i uart_tx_o} \
  left {scan_capture_i scan_ir_i[0] scan_ir_i[1] scan_shift_i scan_tck_i scan_tdi_i scan_tdo_o scan_update_i scan_update_ir_i} \
  right {sdram_cas_n_o sdram_cke_o sdram_clk_o sdram_cs_n_o sdram_dq_oe_o sdram_ras_n_o sdram_we_n_o} \
  top {vga_clk_o vga_hsync_o vga_vsync_o}]
foreach bus {sdram_address_o sdram_bank_o sdram_dq_i sdram_dq_o sdram_dqm_o} width {13 2 16 16 2} {
  for {set bit 0} {$bit < $width} {incr bit} {
    dict lappend groups right [format {%s[%d]} $bus $bit]
  }
}
foreach bus {vga_blue_o vga_green_o vga_red_o} {
  for {set bit 0} {$bit < 4} {incr bit} {
    dict lappend groups top [format {%s[%d]} $bus $bit]
  }
}
set expected {}
dict for {side names} $groups { lappend expected {*}$names }
set block [ord::get_db_block]
set actual {}
foreach term [$block getBTerms] {
  if {[$term getSigType] in {POWER GROUND}} { continue }
  set name [$term getName]
  set direction [expr {[regexp {_i(\[[0-9]+\])?$} $name] ? "INPUT" : "OUTPUT"}]
  if {[$term getIoType] ne $direction} { error "Unexpected IO direction: $name" }
  lappend actual $name
}
if {[lsort $actual] ne [lsort $expected]} { error "Full-SoC digital port inventory changed" }
set dbu [$block getDbUnitsPerMicron]
set die [$block getDieArea]
if {[$die xMin] != 0 || [$die yMin] != 0 || \
    [$die xMax] != 9200 * $dbu || [$die yMax] != 9200 * $dbu} {
  error "Explicit IO locations require the 9200 um square die"
}
dict for {side names} $groups {
  set index 0
  set count [llength $names]
  foreach name [lsort $names] {
    if {$side in {left right}} {
      set layer Metal3
      set size {1.44 0.48}
      set x [expr {$side eq "left" ? 0 : 9200}]
      set y [expr {round((300 + ($index + 0.5) * 8600 / $count) / 0.48) * 0.48}]
    } else {
      set layer Metal2
      set size {0.42 1.26}
      set x [expr {round((300 + ($index + 0.5) * 8600 / $count) / 0.42) * 0.42}]
      set y [expr {$side eq "bottom" ? 0 : 9200}]
    }
    place_pin -pin_name $name -layer $layer \
      -location [list [format %.3f $x] [format %.3f $y]] \
      -pin_size $size -force_to_die_boundary
    incr index
  }
}
