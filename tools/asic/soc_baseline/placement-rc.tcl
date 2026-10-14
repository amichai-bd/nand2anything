# Native observation only. Does not estimate, clear or change parasitics.
if {![info exists ::n2a_placement_rc_output]} {error "Missing placement RC evidence path"}
set stream [open $::n2a_placement_rc_output w]
puts $stream "schema\tn2a-native-placement-pi/1"
puts $stream "estimated\t[est::have_estimated_parasitics]"
set seen [dict create]
foreach net [get_nets -hierarchical *] {
 set dbnet [sta::sta_to_db_net $net]
 if {$dbnet eq "NULL"} {error "STA net has no exact ODB object"}
 if {[$dbnet getSigType] in {POWER GROUND}} {continue}
 set name [get_full_name $net]
 set odb_name [$dbnet getName]
 if {[dict exists $seen $odb_name]} {error "Duplicate native STA/ODB net identity"}
 dict set seen $odb_name 1
 set drivers [sta::net_driver_pins $net]
 puts $stream [join [list net $name $odb_name [llength [$dbnet getITerms]] [llength [$dbnet getBTerms]] [llength $drivers]] \t]
 foreach driver $drivers {
  set fields [list driver $name [get_full_name $driver]]
  foreach spec {{rise min} {rise max} {fall min} {fall max}} {
   lassign $spec rf mm
   set pi [sta::find_pi_elmore $driver $rf $mm]
   if {[llength $pi] ni {0 3}} {error "Unexpected native PI tuple"}
   lappend fields [expr {[llength $pi] ? [join $pi ,] : "none"}]
  }
  puts $stream [join $fields \t]
 }
}
set expected [dict create]
foreach net [[ord::get_db_block] getNets] {
 if {[$net getSigType] ni {POWER GROUND}} {dict set expected [$net getName] 1}
}
if {[lsort [dict keys $expected]] ne [lsort [dict keys $seen]]} {error "STA/ODB signal-net coverage differs"}
close $stream
