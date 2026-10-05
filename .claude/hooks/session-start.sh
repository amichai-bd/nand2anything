#!/bin/bash
# Install the Verilator simulation toolchain for Claude Code cloud sessions.
# Versions match the repository's recorded regression profile
# (Verilator 5.052, cocotb 2.1.0, RISC-V GCC 13.2). Quartus is not installed.
set -euo pipefail

if [ "${CLAUDE_CODE_REMOTE:-}" != "true" ]; then
  exit 0
fi

VERILATOR_TAG=v5.052

missing=()
for pkg in autoconf flex bison help2man g++ make perl libfl-dev zlib1g-dev \
  gcc-riscv64-unknown-elf; do
  dpkg -s "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
done
if [ "${#missing[@]}" -gt 0 ]; then
  apt-get update -q
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q "${missing[@]}"
fi

if ! verilator --version 2>/dev/null | grep -q "Verilator ${VERILATOR_TAG#v} "; then
  src=$(mktemp -d)
  git clone -q --depth 1 -b "$VERILATOR_TAG" \
    https://github.com/verilator/verilator "$src/verilator"
  (
    cd "$src/verilator"
    autoconf
    ./configure -q --prefix=/usr/local
    make -j"$(nproc)" >/dev/null
    make install >/dev/null
  )
  rm -rf "$src"
fi

python3 -m pip install -q --root-user-action=ignore \
  -r "$CLAUDE_PROJECT_DIR/tools/build/requirements-dv.txt"

verilator --version
riscv64-unknown-elf-gcc --version | head -n 1
python3 -c 'import cocotb; print("cocotb", cocotb.__version__)'
