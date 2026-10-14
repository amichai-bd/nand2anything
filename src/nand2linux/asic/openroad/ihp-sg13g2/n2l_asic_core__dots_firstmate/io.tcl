# Exact 223-bit padless IO. Constants/aliases still receive real pins.
source [file join [file dirname [info script]] ports.tcl]
set block [ord::get_db_block]
if {[$block getName] ne "n2l_asic_core"} { error "Expected full Linux top" }
set actual [dict create]
foreach term [$block getBTerms] {
  if {[$term getSigType] in {POWER GROUND}} { continue }
  set name [$term getName]
  if {[dict exists $actual $name]} { error "Duplicate digital port: $name" }
  dict set actual $name [$term getIoType]
}
if {[lsort [dict keys $actual]] ne [lsort [dict keys $::n2l_dots_ports]]} { error "Full digital port inventory changed" }
dict for {name record} $::n2l_dots_ports {
  if {[dict get $actual $name] ne [lindex $record 0]} { error "Port direction changed: $name" }
}
set dbu [$block getDbUnitsPerMicron]
set die [$block getDieArea]
if {[[[ord::get_db] getTech] getManufacturingGrid] != round(.005 * $dbu)} {
  error "Manufacturing grid drift"
}
foreach method {xMin yMin xMax yMax} expected {0 0 10200 10200} {
  if {[$die $method] != round($expected*$dbu)} { error "Readiness die changed" }
}
foreach side {bottom left right top} {
  set names {}
  dict for {name record} $::n2l_dots_ports {
    if {[lindex $record 1] eq $side} { lappend names $name }
  }
  set count [llength $names]; set i 0
  foreach name [lsort -dictionary $names] {
    if {$side in {left right}} {
      set layer Metal3; set size {1.44 0.48}
      set x [expr {$side eq "left" ? 0 : 10200}]
      set y [expr {round((300+($i+.5)*9600/$count)/.48)*.48}]
    } else {
      set layer Metal2; set size {0.42 1.26}
      set x [expr {round((300+($i+.5)*9600/$count)/.42)*.42}]
      set y [expr {$side eq "bottom" ? 0 : 10200}]
    }
    place_pin -pin_name $name -layer $layer -location [list [format %.3f $x] [format %.3f $y]] -pin_size $size -force_to_die_boundary
    incr i
  }
}
