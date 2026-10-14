# Verify neutral source/helper/view hashes again before physical modification.
# This is prepared-bundle/source/view/reference admission only. It does not
# admit reused artifacts, expanded SDC, final mapped state or changed graphs;
# #593/#601 own those independent gates. No user-supplied qualification hook.
foreach key {N2A_SOC_ROOT N2A_SOC_INPUTS SDC_FILE} {
  if {![info exists ::env($key)] || $::env($key) eq ""} {
    error "Missing neutral admission environment: $key"
  }
}
if {[file normalize $::env(SDC_FILE)] ne \
    [file normalize [file join $::env(N2A_SOC_INPUTS) reference.sdc]]} {
  error "Entrant SDC override is not allowed"
}
if {[info exists ::env(N2A_CLOCK_PERIOD)] && $::env(N2A_CLOCK_PERIOD) != 40.0} {
  error "This entry uses the common 40 ns core reference; no period override"
}
# Tcl checks the effective ORFS density before physical modification. Decimal
# syntax excludes NaN/Inf and unsupported words such as "auto"; range also
# rejects overflow, underflow and values with no positive placement capacity.
foreach key {N2L_PLACE_DENSITY PLACE_DENSITY} {
  if {![info exists ::env($key)] ||
      ![regexp {^([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?$} $::env($key)] ||
      [catch {expr {double($::env($key)) > 0 && double($::env($key)) <= 1}} valid] || !$valid} {
    error "$key must be an explicit finite placement density in (0,1]"
  }
}
if {$::env(PLACE_DENSITY) != $::env(N2L_PLACE_DENSITY)} {
  error "Conflicting PLACE_DENSITY override"
}
exec python3 -B [file join $::env(N2A_SOC_ROOT) tools asic soc_baseline prepare.py] \
  --verify $::env(N2A_SOC_INPUTS) >@ stdout 2>@ stderr
if {[[ord::get_db_block] getName] ne "n2l_asic_core"} {
  error "Expected the full n2l_asic_core block"
}
