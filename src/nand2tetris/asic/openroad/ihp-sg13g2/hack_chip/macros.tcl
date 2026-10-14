# hack_chip macro placement: two rows facing a logic channel. Every IHP
# SRAM macro has its pins on one edge (the bottom in R0), so the bottom row
# is mirrored (MX, pins up) and the top row is R0 (pins down); both pin
# edges face the channel between them. Rows hold three 1P 4096x16 and four
# 2P 1024x16 macros each, 40 um apart, inside CORE_AREA 360..3560 x
# 360..2040. Coordinates are the lower-left corners on the placement grid.
place_macro -macro_name {u_computer.u_ram.g_bank\[0\].u_sram} -location {399.84 400.68} -orientation MX
place_macro -macro_name {u_computer.u_ram.g_bank\[1\].u_sram} -location {856.8 400.68} -orientation MX
place_macro -macro_name {u_computer.u_ram.g_bank\[2\].u_sram} -location {1313.28 400.68} -orientation MX
place_macro -macro_name {u_computer.u_scan.u_enabled.g_bank\[0\].u_sram} -location {1769.76 631.26} -orientation MX
place_macro -macro_name {u_computer.u_scan.u_enabled.g_bank\[1\].u_sram} -location {2212.32 631.26} -orientation MX
place_macro -macro_name {u_computer.u_scan.u_enabled.g_bank\[2\].u_sram} -location {2655.36 631.26} -orientation MX
place_macro -macro_name {u_computer.u_scan.u_enabled.g_bank\[3\].u_sram} -location {3097.92 631.26} -orientation MX
place_macro -macro_name {u_computer.u_ram.g_bank\[3\].u_sram} -location {399.84 1383.48} -orientation R0
place_macro -macro_name {u_computer.u_screen.g_bank\[0\].u_sram} -location {856.8 1383.48} -orientation R0
place_macro -macro_name {u_computer.u_screen.g_bank\[1\].u_sram} -location {1313.28 1383.48} -orientation R0
place_macro -macro_name {u_computer.u_scan.u_enabled.g_bank\[4\].u_sram} -location {1769.76 1383.48} -orientation R0
place_macro -macro_name {u_computer.u_scan.u_enabled.g_bank\[5\].u_sram} -location {2212.32 1383.48} -orientation R0
place_macro -macro_name {u_computer.u_scan.u_enabled.g_bank\[6\].u_sram} -location {2655.36 1383.48} -orientation R0
place_macro -macro_name {u_computer.u_scan.u_enabled.g_bank\[7\].u_sram} -location {3097.92 1383.48} -orientation R0
