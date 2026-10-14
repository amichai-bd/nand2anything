# Verify neutral source/helper/view hashes again before physical modification.
# This does not admit a reused ODB or its expanded SDC; see the entrant README.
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
exec python3 -B [file join $::env(N2A_SOC_ROOT) tools asic soc_baseline prepare.py] \
  --verify $::env(N2A_SOC_INPUTS) >@ stdout 2>@ stderr
if {[[ord::get_db_block] getName] ne "n2d_asic_soc"} {
  error "Expected the full n2d_asic_soc block"
}
