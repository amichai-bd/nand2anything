# Observe the loaded database. This file neither creates clocks/parasitics nor
# repairs placement/logic, and cannot turn an unsupported stage into a pass.
if {![info exists ::n2a_physical_facts]} {error "Missing physical facts output"}
if {[llength [sta::scenes]] != 1} {error "Only the common single analysis scene is qualified"}
set block [ord::get_db_block]
if {$block eq "NULL" || [llength [$block getRows]] == 0} {error "No physical block/rows"}
check_placement -verbose
set facts [dict create top [$block getName] cells 0 macros 0 standard_cells 0 \
  placed_standard_cells 0 fixed_macros 0 inputs 0 outputs 0 placed_signal_io 0 \
  odb_cap_nodes 0 odb_rsegs 0 odb_ccsegs 0 signal_wires 0 signal_special_wires 0 \
  sta_parasitics_annotated 0 sta_driver_pins_checked 0]
foreach inst [$block getInsts] {
  dict incr facts cells
  if {[[$inst getMaster] isBlock]} {
    dict incr facts macros
    if {[$inst getPlacementStatus] in {LOCKED FIRM}} {dict incr facts fixed_macros}
  } else {
    dict incr facts standard_cells
    if {[$inst getPlacementStatus] in {PLACED LOCKED FIRM}} {dict incr facts placed_standard_cells}
  }
}
foreach term [$block getBTerms] {
  if {[$term getSigType] in {POWER GROUND}} {continue}
  set direction [$term getIoType]
  if {$direction eq "INPUT"} {dict incr facts inputs} elseif {$direction eq "OUTPUT"} {
    dict incr facts outputs
  } else {error "Unsupported signal port direction: [$term getName]"}
  set placed 0
  foreach pin [$term getBPins] {
    if {[$pin getPlacementStatus] in {PLACED LOCKED FIRM} && [llength [$pin getBoxes]] > 0} {set placed 1}
  }
  dict incr facts placed_signal_io $placed
}
# OpenDB's block-wide cap-node collection contains a reserved sentinel, even
# without RC. Per-net collections inspect only actual attached parasitics.
foreach net [$block getNets] {
  dict incr facts odb_cap_nodes [llength [$net getCapNodes]]
  dict incr facts odb_rsegs [llength [$net getRSegs]]
  if {[$net getSigType] ni {POWER GROUND} && [$net getWire] ne "NULL"} {
    dict incr facts signal_wires
  }
  # Signal routing may also live in dbSWire/dbSBox geometry. Reject even an
  # empty non-PG SWire container; PG special wires remain allowed at this stage.
  if {[$net getSigType] ni {POWER GROUND}} {
    dict incr facts signal_special_wires [llength [$net getSWires]]
  }
}
dict set facts odb_ccsegs [llength [$block getCCSegs]]
foreach net [get_nets -hierarchical *] {
  foreach driver [sta::net_driver_pins $net] {
    set annotated [sta::parasitics_annotated $driver [sta::cmd_scene]]
    if {$annotated ni {0 1}} {error "Unknown parasitic annotation state"}
    dict incr facts sta_driver_pins_checked
    dict incr facts sta_parasitics_annotated $annotated
  }
}
foreach clock [all_clocks] {
  set propagated [get_property $clock is_propagated]
  if {$propagated ni {0 1}} {error "Unknown clock propagation state"}
  dict set facts clock.[get_full_name $clock] [expr {$propagated ? "propagated" : "ideal"}]
}
set stream [open $::n2a_physical_facts w]
dict for {name value} $facts {puts $stream "$name\t$value"}
close $stream
