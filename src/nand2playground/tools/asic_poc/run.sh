#!/usr/bin/env bash
# n2p ASIC PoC: n2p_c2c_link -> sky130hd GDS via ORFS 26Q2 and the Nix toolchain.
# Prereqs: ~/n2a-asic-toolchain (tools/asic/toolchain.nix from #582) and an
# ORFS 26Q2 sparse checkout at $ORFS (see README.md). Outputs go to workdir/.
set -euo pipefail
REPO=$(git rev-parse --show-toplevel)
export N2P_POC_DIR="$REPO/src/nand2playground/tools/asic_poc"
export N2P_POC_WORK="${N2P_POC_WORK:-$REPO/workdir/asic-poc-n2p}"
T="${N2A_ASIC_BIN:-$HOME/n2a-asic-toolchain/bin}"
ORFS="${ORFS:-$HOME/n2a-orfs-poc}"
. "$HOME/.nix-profile/etc/profile.d/nix.sh"
mkdir -p "$N2P_POC_WORK"
cd "$REPO"
"$T/yosys" -q -p "plugin -i slang; read_slang -I . -D SYNTHESIS \
  src/common/rtl/n2a_cdc_bit_sync.sv \
  src/nand2playground/rtl/c2c/n2p_c2c_types_pkg.sv \
  src/nand2playground/rtl/c2c/n2p_c2c_link.sv --top n2p_c2c_link; \
  proc; write_verilog -noattr $N2P_POC_WORK/n2p_c2c_link_elab.v"
cd "$ORFS/flow"
make DESIGN_CONFIG="$N2P_POC_DIR/config.mk" WORK_HOME="$N2P_POC_WORK/orfs" \
  YOSYS_EXE="$T/yosys" OPENROAD_EXE="$T/openroad" OPENSTA_EXE="$T/sta" \
  KLAYOUT_CMD="$T/klayout" NUM_CORES="${NUM_CORES:-2}" FLOW_HOME="$PWD"
