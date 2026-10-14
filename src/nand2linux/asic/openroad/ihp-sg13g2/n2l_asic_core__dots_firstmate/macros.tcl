# Source-only readiness geometry. Check actual DB membership and geometry before
# the first placement. This is not final-state or changed-graph equivalence proof.
source [file join [file dirname [info script]] placements.tcl]
set block [ord::get_db_block]
if {[$block getName] ne "n2l_asic_core"} { error "Expected full Linux top" }
set dbu [$block getDbUnitsPerMicron]
set core [$block getCoreArea]
foreach method {xMin yMin xMax yMax} expected {100.32 102.06 10100.16 10100.16} {
  if {[$core $method] != round($expected * $dbu)} { error "Readiness core rectangle changed" }
}
set master [[ord::get_db] findMaster RM_IHPSG13_2P_1024x16_c2_bm_bist]
if {$master in {NULL ""}} { error "Missing real IHP 2P SRAM LEF" }
if {[$master getWidth] != round(402.61*$dbu) || [$master getHeight] != round(385.37*$dbu)} {
  error "SRAM geometry drift"
}
set site_found 0
foreach lib [[ord::get_db] getLibs] {
  set site [$lib findSite CoreSite]
  if {$site in {NULL ""}} { continue }
  if {[$site getWidth] != round(.48*$dbu) || [$site getHeight] != round(3.78*$dbu)} {
    error "CoreSite drift"
  }
  set site_found 1
}
if {!$site_found} { error "CoreSite missing" }
if {[[[ord::get_db] getTech] getManufacturingGrid] != round(.005*$dbu)} { error "Manufacturing grid drift" }
set actual [dict create]
foreach inst [$block getInsts] {
  set m [$inst getMaster]
  if {![$m isBlock]} { continue }
  set original [$inst getName]
  # OpenDB escapes brackets in flattened Yosys instance names. Preserve the
  # actual spelling for place_macro; normalize only exact membership lookup.
  set name [string map [list {\[} {[} {\]} {]}] $original]
  if {[$m getName] ne "RM_IHPSG13_2P_1024x16_c2_bm_bist"} { error "Unexpected block master: $original" }
  if {[dict exists $actual $name]} { error "Duplicate normalized macro: $name" }
  dict set actual $name $original
}
if {[lsort [dict keys $actual]] ne [lsort [dict keys $::n2l_dots_placements]]} {
  error "Exact final SRAM membership differs from the expected inventory; reconcile and review"
}
# Validate the complete source geometry before emitting any placement command.
# Integer DBU arithmetic keeps manufacturing/site alignment and halo checks exact.
set grid [expr {round(.005 * $dbu)}]
if {$grid <= 0} { error "Database resolution cannot represent the macro grid" }
set rectangles {}
dict for {name location} $::n2l_dots_placements {
  if {[llength $location] != 3} { error "Malformed placement for $name" }
  lassign $location x y orientation
  if {$orientation ni {MX R0}} { error "Unsupported SRAM orientation: $name" }
  set coordinates {}
  foreach value [list $x $y] {
    if {![string is double -strict $value] ||
        [catch {expr {round($value * $dbu)}} snapped] ||
        abs($value * $dbu - $snapped) > 0.000001 || $snapped % $grid} {
      error "Macro origin is off manufacturing grid: $name"
    }
    lappend coordinates $snapped
  }
  lassign $coordinates x y
  if {$x % round(.48 * $dbu) || $y % round(3.78 * $dbu)} {
    error "Macro origin is off site grid: $name"
  }
  set rectangle [list [expr {$x - round(12 * $dbu)}] [expr {$y - round(15 * $dbu)}] \
    [expr {$x + [$master getWidth] + round(12 * $dbu)}] \
    [expr {$y + [$master getHeight] + round(15 * $dbu)}]]
  lassign $rectangle left bottom right top
  if {$left < [$core xMin] || $bottom < [$core yMin] ||
      $right > [$core xMax] || $top > [$core yMax]} {
    error "Macro halo exceeds core: $name"
  }
  foreach other $rectangles {
    lassign $other a b c d
    if {$left < $c && $a < $right && $bottom < $d && $b < $top} {
      error "Overlapping macro halos: $name"
    }
  }
  lappend rectangles $rectangle
}
dict for {name location} $::n2l_dots_placements {
  lassign $location x y orientation
  place_macro -macro_name [dict get $actual $name] -location [list $x $y] -orientation $orientation -exact
}
