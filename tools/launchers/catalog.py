"""Public entrypoint inventory. Implementations retain their own CLI contracts."""

# name: (implementation relative to checkout, guided action / safety boundary)
TOOLS = {
    'n2l_app': ('src/nand2linux/tools/n2l_console_app.py', 'Dashboard-styled Linux console: tabs, buttons and Files actions (Textual)'),
    'dashbord': ('tools/dashboard/dashboard.py', 'Read-only repository dashboard'),
    'build': ('tools/build/build.py', 'Plan or explicitly confirm a selected compile/test'),
    'rtl_style': ('tools/style/rtl_style.py', 'Select projects for a read-only style check'),
    'rtl_diagram': ('tools/rtl_diagram/rtl_diagram.py', 'Select project and show elaboration plan'),
    'n2l_console': ('src/nand2linux/tools/n2l_console.py', 'Offline console plan; device operations require explicit CLI arguments'),
    'n2l_doctor': ('src/nand2linux/tools/n2l_console_doctor_cli.py', 'Console Doctor without the TUI: read-only diagnose; recover through the TUI CLI, one confirmation per step; or spawn the Doctor crewmate'),
    'n2l_workbench': ('src/nand2linux/tools/n2l_workbench.py', 'Browse HOST or plan a source build with an explicit SDK'),
    'n2l_linux': ('src/nand2linux/tools/linux_software.py', 'Show the canonical software preparation plan'),
    'n2l_vendor': ('src/nand2linux/tools/vendor_inputs.py', 'Verify the pinned public sources; no downloads'),
    'n2l_boot': ('src/nand2linux/tools/n2l_boot.py', 'Read-only N2L1 boot ROM/DT preparation plan'),
    'n2l_quartus': ('src/nand2linux/tools/n2l_quartus.py', 'Select boot artifacts and show synthesis preparation plan'),
    'n2d_control': ('src/nand2doom/tools/n2d_control.py', 'Disconnected Doom controls; Connect remains explicit'),
    'n2d_play': ('src/nand2doom/tools/n2d_play.py', 'Plan the one-command DE2-115 Doom play flow; playing is explicit CLI only'),
    'n2d_uart': ('src/nand2doom/tools/n2d_uart.py', 'Select and plan UART command; never open a port'),
    'n2d_capture': ('src/nand2doom/tools/n2d_capture.py', 'Select provenance inputs and show capture plan'),
    'n2d_frame_decode': ('src/nand2doom/tools/n2d_frame_decode.py', 'Select frame/palette and duration for offline decode plan'),
    'n2d_image': ('src/nand2doom/tools/n2d_image.py', 'Show validation-image preparation plan'),
    'n2d_doom': ('src/nand2doom/tools/n2d_doom.py', 'Explicitly confirm selected Doom preparation/build'),
    'n2d_quartus': ('src/nand2doom/tools/quartus.py', 'Plan or explicitly confirm native Quartus compilation'),
    'n2m_cpu_sw': ('src/nand2mario/tools/cpu_sw.py', 'Select source/layout/entry and show assembly plan'),
}

# n2l_tui was the curses console; it now starts the Textual app with the same guided setup.
ALIASES = {'dashboard': 'dashbord', 'n2l_tui': 'n2l_app'}
