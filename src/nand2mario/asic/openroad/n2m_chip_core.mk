# n2m_chip_core design facts shared by every OpenROAD-flow-scripts platform
# config in ./<platform>/n2m_chip_core/config.mk and by the IHP full chip
# (../n2m_chip.mk). Run through tools/asic/asic.py (wiki/tools/asic/SPEC.md);
# this repo vendors neither ORFS nor a PDK.
#
# Inputs are the n2m_system sources of the n2m_chip target with the ASIC
# memory backends: n2m_dual_port_ram_asic.sv maps the 8 KiB VRAM and WRAM to
# the common write-through single-port n2a_sync_ram_wt and keeps OAM, HRAM
# and the loader buffer as flops. Here the store is its portable (behavioral)
# backend, which core-only configs mock; the IHP chip (n2m_chip.mk) selects
# the IHP macro backend instead. The display tier, the on-chip and
# SDRAM backings are listed only so every instantiated or generate-selected
# module elaborates; DISPLAY = 0 and CART_EXTERNAL = 1 leave nothing that
# consumes them. SYNTHESIS drops the simulation-only assertion macros.

export DESIGN_NICKNAME ?= n2m_chip_core
export DESIGN_NAME ?= n2m_chip_core

# This file lives at src/nand2mario/asic/openroad/.
_N2A_CORE_HERE := $(patsubst %/,%,$(dir $(lastword $(MAKEFILE_LIST))))
N2A_ROOT := $(abspath $(_N2A_CORE_HERE)/../../../../)

export VERILOG_FILES = \
    $(N2A_ROOT)/src/nand2mario/rtl/core/n2m_interfaces_pkg.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/core/n2m_cpu_pkg.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/core/n2m_cpu_alu.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/core/n2m_cpu_bus.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/core/n2m_cpu_control.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/core/n2m_cpu_execute.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/core/n2m_cpu_retire.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/core/n2m_cpu_stop_policy.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/core/n2m_cpu.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/core/n2m_timebase.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/memory/n2m_memory_pkg.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_sync_ram_wt.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/memory/n2m_dual_port_ram_asic.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/memory/n2m_memory_decode.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/memory/n2m_memory.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/cartridge/n2m_cartridge_pkg.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/cartridge/n2m_cartridge.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/cartridge/n2m_cartridge_backing.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/timer/n2m_timer_pkg.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/timer/n2m_timer.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/interrupts/n2m_interrupts.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/dma/n2m_dma_pkg.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/dma/n2m_dma.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/video/n2m_ppu_pkg.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/video/n2m_ppu_registers.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/video/n2m_ppu_timing.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/video/n2m_ppu_window.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/video/n2m_ppu_objects.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/video/n2m_ppu_background.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/video/n2m_ppu_mix.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/video/n2m_ppu.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_vga_timing.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_sdp_ram_portable.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/video/n2m_snapshot_pkg.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/video/n2m_display_pkg.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/video/n2m_frame_ram.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/video/n2m_frame_bridge.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/video/n2m_vga_scanout.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/video/n2m_frame_snapshot.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/video/n2m_display.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/joypad/n2m_joypad.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/serial/n2m_serial.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/audio/n2m_apu.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_cdc_bit_sync.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_types_pkg.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_uart_rx.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_uart_tx.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/storage/n2m_sdram_pkg.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/storage/n2m_sdram_ctrl.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/storage/n2m_sdram_backing.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/uart/n2m_loader_pkg.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/uart/n2m_uart_loader.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/cartridge/n2m_library_pkg.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/cartridge/n2m_library.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/system/n2m_system.sv \
    $(N2A_ROOT)/src/common/rtl/n2a_reset_sync.sv \
    $(N2A_ROOT)/src/nand2mario/rtl/system/n2m_chip_core.sv
export VERILOG_INCLUDE_DIRS = $(N2A_ROOT)
export VERILOG_DEFINES = -DSYNTHESIS
export SYNTH_HDL_FRONTEND = slang
