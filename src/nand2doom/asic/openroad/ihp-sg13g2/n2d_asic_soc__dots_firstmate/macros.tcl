# 18 x 18 slots, one spare. Natural hierarchy order within each consumer.
# MX bottom / R0 top rows face signal pins into the paired routing channel.
set block [ord::get_db_block]
set dbu [$block getDbUnitsPerMicron]
set core [$block getCoreArea]
foreach method {xMin yMin xMax yMax} expected {100.32 102.06 9099.84 9102.24} {
  if {[$core $method] != round($expected * $dbu)} { error "Core rectangle changed" }
}
set master [[ord::get_db] findMaster RM_IHPSG13_2P_1024x16_c2_bm_bist]
if {$master eq "NULL" || $master eq ""} { error "Missing real IHP 2P SRAM LEF" }
if {[$master getWidth] != round(402.61 * $dbu) || \
    [$master getHeight] != round(385.37 * $dbu)} {
  error "SRAM footprint differs from the readiness geometry"
}
set site_found 0
foreach lib [[ord::get_db] getLibs] {
  set site [$lib findSite CoreSite]
  if {$site eq "NULL" || $site eq ""} { continue }
  if {[$site getWidth] != round(0.48 * $dbu) || \
      [$site getHeight] != round(3.78 * $dbu)} { error "CoreSite changed" }
  set site_found 1
}
if {!$site_found} { error "CoreSite is missing" }
if {[[[ord::get_db] getTech] getManufacturingGrid] != round(0.005 * $dbu)} {
  error "Manufacturing grid changed"
}
set groups [dict create core {} icache {} dcache {} debug {} palette {} framebuffer {}]
foreach inst [$block getInsts] {
  set m [$inst getMaster]
  if {![$m isBlock]} { continue }
  set name [$inst getName]
  if {[$m getName] ne "RM_IHPSG13_2P_1024x16_c2_bm_bist"} {
    error "Unexpected macro master for $name"
  }
  if {[string match *.u_core.* $name]} { set group core
  } elseif {[string match *.u_icache.* $name]} { set group icache
  } elseif {[string match *.u_dcache.* $name]} { set group dcache
  } elseif {[string match *.u_debug.* $name]} { set group debug
  } elseif {[string match *.u_palette_* $name]} { set group palette
  } elseif {[string match *.u_framebuffer.* $name]} { set group framebuffer
  } else { error "Unrecognized SRAM consumer: $name" }
  dict lappend groups $group $name
}
# Validate the complete inventory before placing anything.
foreach group {core icache dcache debug palette framebuffer} count {3 18 36 6 4 256} {
  if {[llength [dict get $groups $group]] != $count} {
    error "Wrong SRAM count for $group: expected $count"
  }
}
set index 0
foreach group {core icache dcache debug palette framebuffer} {
  foreach name [lsort -dictionary [dict get $groups $group]] {
    set row [expr {$index / 18}]
    set col [expr {$index % 18}]
    if {$row % 2} { set col [expr {17 - $col}] }
    set x [format %.3f [expr {300 + 480 * $col}]]
    set y [format %.3f [expr {302.4 + 480.06 * $row}]]
    set orientation [expr {$row % 2 ? "R0" : "MX"}]
    # getName supplies the OpenDB-escaped array indices required by place_macro.
    place_macro -macro_name $name -location [list $x $y] -orientation $orientation -exact
    incr index
  }
}
