# Neutral post-mapping provenance, layered on the pinned original ORFS script.
# No shared ORFS file is modified and no mapping/timing checks are bypassed.
foreach required {N2A_SOC_ROOT N2A_SOC_INPUTS RESULTS_DIR LIB_FILES} {
  if {![info exists ::env($required)] || $::env($required) eq ""} {
    error "Missing neutral SoC input $required"
  }
}
set admission [list python3 -B \
  [file join $::env(N2A_SOC_ROOT) tools asic soc_baseline prepare.py] \
  --verify $::env(N2A_SOC_INPUTS) --execution]
exec {*}$admission >@ stdout 2>@ stderr
source [file join $::env(SCRIPTS_DIR) synth.tcl]
exec {*}$admission >@ stdout 2>@ stderr
# The final Verilog is already written by ORFS. Strip only source-location
# attributes from its equivalent in-memory mapped image to bound JSON size.
# All names, aliases, bit vectors, ports and actual connectivity are retained.
yosys setattr -unset src
yosys setattr -mod -unset src
set mapped_json [file join $::env(RESULTS_DIR) n2a_mapped.json]
yosys write_json $mapped_json
set command [list python3 -B \
  [file join $::env(N2A_SOC_ROOT) tools asic soc_baseline bindings.py] \
  --contract [file join $::env(N2A_SOC_INPUTS) contract.json] \
  --mapped-json $mapped_json \
  --mapped-verilog [file join $::env(RESULTS_DIR) 1_2_yosys.v] \
  --output-dir [file join $::env(RESULTS_DIR) n2a_timing]]
foreach liberty $::env(LIB_FILES) { lappend command --liberty $liberty }
puts "N2A_BIND_FINAL_MAPPED_IMAGE src_attributes_removed_only"
exec {*}$command >@ stdout 2>@ stderr
exec {*}$admission >@ stdout 2>@ stderr
