# ORFS owns the pdngen invocation and failed-via report.
# Padless 1.2 V core. Array supply VDDARRAY! explicitly joins VDD.
add_global_connection -net VDD -pin_pattern {^VDD$} -power
add_global_connection -net VSS -pin_pattern {^VSS$} -ground
add_global_connection -net VDD -pin_pattern {^VDD!$} -power
add_global_connection -net VDD -pin_pattern {^VDDARRAY!$} -power
add_global_connection -net VSS -pin_pattern {^VSS!$} -ground
global_connect
set_voltage_domain -name CORE -power VDD -ground VSS
define_pdn_grid -name core_grid -voltage_domains CORE -pins {TopMetal1 TopMetal2}
add_pdn_ring -grid core_grid -layers {TopMetal1 TopMetal2} -widths 10.0 -spacings 5.0 -core_offsets 10.0
add_pdn_stripe -grid core_grid -layer Metal1 -width 0.44 -pitch 7.56 -offset 0 -followpins -extend_to_core_ring
add_pdn_stripe -grid core_grid -layer TopMetal1 -width 4.0 -pitch 151.2 -offset 13.6 -extend_to_core_ring
add_pdn_stripe -grid core_grid -layer TopMetal2 -width 4.0 -pitch 151.2 -offset 19.6 -extend_to_core_ring
add_pdn_connect -grid core_grid -layers {Metal1 TopMetal1}
add_pdn_connect -grid core_grid -layers {TopMetal1 TopMetal2}
define_pdn_grid -name sram_grid -voltage_domains CORE -macro -grid_over_boundary -cells RM_IHPSG13_2P_1024x16_c2_bm_bist
add_pdn_stripe -grid sram_grid -layer Metal5 -width 2.0 -pitch 40.0 -offset 5.0
add_pdn_connect -grid sram_grid -layers {Metal4 Metal5}
add_pdn_connect -grid sram_grid -layers {Metal5 TopMetal1}
