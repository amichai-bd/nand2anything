# Deterministic signature of the exact used master pin/geometry views, compared
# between fresh pinned-LEF import and the physical ODB. Never execute this data.
if {![info exists ::n2a_master_signature]} {error "Missing master-signature output"}
proc n2a_shape_signature {box} {
  if {[$box isVia]} {error "Unqualified via geometry in master pin/obstruction"}
  set layer [$box getTechLayer]
  if {$layer eq "NULL"} {error "Master geometry has no technology layer"}
  return [list [$layer getName] [$box xMin] [$box yMin] [$box xMax] [$box yMax]]
}
set masters {}
foreach inst [[ord::get_db_block] getInsts] {
  set master [$inst getMaster]
  set name [$master getName]
  if {[dict exists $masters $name] && [dict get $masters $name] ne $master} {
    error "Ambiguous same-name master view: $name"
  }
  dict set masters $name $master
}
if {[dict size $masters] == 0} {error "No used master views"}
set stream [open $::n2a_master_signature w]
set tech [ord::get_db_tech]
puts $stream [list technology_units [$tech getDbUnitsPerMicron] [$tech getManufacturingGrid]]
foreach name [lsort [dict keys $masters]] {
  set master [dict get $masters $name]
  set site [$master getSite]
  if {$site eq "NULL"} {set site_info NULL} else {
    set site_info [list [$site getName] [$site getClass] [$site getWidth] [$site getHeight]]
  }
  puts $stream [list master $name [$master getType] [$master getWidth] [$master getHeight] \
    [$master getOrigin] [$master getSymmetryX] [$master getSymmetryY] [$master getSymmetryR90] $site_info]
  set terms {}
  foreach term [$master getMTerms] {
    set pins {}
    foreach pin [$term getMPins] {
      set shapes {}
      foreach box [$pin getGeometry] {lappend shapes [n2a_shape_signature $box]}
      if {[llength $shapes] == 0} {error "Empty physical master pin: $name/[$term getName]"}
      lappend pins [lsort $shapes]
    }
    if {[llength $pins] == 0} {error "Missing physical master pin: $name/[$term getName]"}
    lappend terms [list pin [$term getName] [$term getIoType] [$term getSigType] [lsort $pins]]
  }
  foreach term [lsort $terms] {puts $stream $term}
  set obstructions {}
  foreach box [$master getObstructions] {lappend obstructions [n2a_shape_signature $box]}
  puts $stream [list obstructions [lsort $obstructions]]
}
close $stream
