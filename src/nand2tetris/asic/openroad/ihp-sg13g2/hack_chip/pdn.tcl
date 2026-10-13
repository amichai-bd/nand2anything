# hack_chip power grid: the IHP platform grid (core ring on TopMetal1/2
# connected to the supply pads, Metal1 follow-pins, TopMetal1/2 stripes) plus
# a grid over each SRAM macro: Metal5 straps across the macros' vertical
# Metal4 supply pins, tied up to the TopMetal1 stripes. VDDARRAY! is the
# macro array supply, on the core VDD in this proof of concept.

# standard cells
add_global_connection -net {VDD} -pin_pattern {^VDD$} -power
add_global_connection -net {VDD} -pin_pattern {^VDDPE$}
add_global_connection -net {VDD} -pin_pattern {^VDDCE$}
add_global_connection -net {VSS} -pin_pattern {^VSS$} -ground
add_global_connection -net {VSS} -pin_pattern {^VSSE$}

# SRAM macros
add_global_connection -net {VDD} -inst_pattern {.*} -pin_pattern {^VDD!$} -power
add_global_connection -net {VDD} -inst_pattern {.*} -pin_pattern {^VDDARRAY!$} -power
add_global_connection -net {VSS} -inst_pattern {.*} -pin_pattern {^VSS!$} -ground

# pad ring core supply pins
add_global_connection -net {VDD} -pin_pattern {^vdd$} -power
add_global_connection -net {VSS} -pin_pattern {^vss$} -ground

global_connect

set_voltage_domain -name {CORE} -power {VDD} -ground {VSS}

define_pdn_grid -name {grid} -voltage_domains {CORE} -pins {TopMetal1 TopMetal2}
add_pdn_ring -grid {grid} -layers {TopMetal1 TopMetal2} -widths {10.0} -spacings {5.0} \
  -core_offsets {10.0} -connect_to_pads
add_pdn_stripe -grid {grid} -layer {Metal1} -width {0.44} -pitch {7.56} -offset {0} \
  -followpins -extend_to_core_ring
add_pdn_stripe -grid {grid} -layer {TopMetal1} -width {4.0} -pitch {75.6} -offset {13.6} \
  -extend_to_core_ring
add_pdn_stripe -grid {grid} -layer {TopMetal2} -width {4.0} -pitch {75.6} -offset {13.6} \
  -extend_to_core_ring
add_pdn_connect -grid {grid} -layers {Metal1 TopMetal1}
add_pdn_connect -grid {grid} -layers {TopMetal1 TopMetal2}

define_pdn_grid -name {sram} -voltage_domains {CORE} -macro -grid_over_boundary \
  -cells {RM_IHPSG13_1P_4096x16_c3_bm_bist RM_IHPSG13_2P_1024x16_c2_bm_bist}
add_pdn_stripe -grid {sram} -layer {Metal5} -width {2.0} -pitch {20.0} -offset {5.0}
add_pdn_connect -grid {sram} -layers {Metal4 Metal5}
add_pdn_connect -grid {sram} -layers {Metal5 TopMetal1}
