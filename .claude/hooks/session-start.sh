#!/bin/bash
# Install the simulation and synthesis toolchain for Claude Code cloud sessions.
# Versions match the repository's recorded profiles: Verilator 5.052,
# cocotb 2.1.0, RISC-V GCC 13.2 and Quartus Prime Lite 25.1std (MAX 10 and
# Cyclone IV E). Quartus is installed only when N2A_QUARTUS_GDRIVE_FOLDER names
# the owner's private Google Drive folder of chunked installers; the link is
# licensed material and must stay in environment settings, never in the repo.
set -euo pipefail

if [ "${CLAUDE_CODE_REMOTE:-}" != "true" ]; then
  exit 0
fi

VERILATOR_TAG=v5.052
QUARTUS_VER=25.1std.0.1129
QUARTUS_DIR=/root/intelFPGA_lite/25.1
QUARTUS_SHA1="ce0773469eacab5b7035c175484625f4ec3737d1  QuartusLiteSetup-${QUARTUS_VER}-linux.run
8936dac1b092853f3b49a67fef22968ec10f8087  max10-${QUARTUS_VER}.qdz
835d2b1732549294eed625b692d044135499b5e8  cyclone-${QUARTUS_VER}.qdz"

missing=()
for pkg in autoconf flex bison help2man g++ make perl libfl-dev zlib1g-dev \
  gcc-riscv64-unknown-elf unzip locales; do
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

# Quartus's environment script asks for en_US.UTF-8.
if ! locale -a 2>/dev/null | grep -qi '^en_US\.utf8$'; then
  sed -i 's/^# *en_US.UTF-8/en_US.UTF-8/' /etc/locale.gen
  locale-gen >/dev/null
fi

quartus_has_families() {
  local families
  families=$(LC_ALL=C.UTF-8 "$QUARTUS_DIR/quartus/bin/quartus_sh" \
    --tcl_eval get_family_list 2>/dev/null) || return 1
  grep -q 'Cyclone IV E' <<<"$families" && grep -q 'MAX 10' <<<"$families"
}

if ! quartus_has_families && [ -n "${N2A_QUARTUS_GDRIVE_FOLDER:-}" ]; then
  python3 -m pip install -q --root-user-action=ignore gdown
  dl=$(mktemp -d)
  gdown -q --folder "$N2A_QUARTUS_GDRIVE_FOLDER" -O "$dl"
  for f in "QuartusLiteSetup-${QUARTUS_VER}-linux.run" \
    "max10-${QUARTUS_VER}.qdz" "cyclone-${QUARTUS_VER}.qdz"; do
    cat "$dl/$f".part* > "$dl/$f"
    rm -f "$dl/$f".part*
  done
  # Verify against hashes pinned here, not the folder's own SHA1SUMS.
  (cd "$dl" && sha1sum --quiet -c - <<<"$QUARTUS_SHA1")
  chmod +x "$dl/QuartusLiteSetup-${QUARTUS_VER}-linux.run"
  # The installer picks up MAX 10 from the adjacent .qdz but not Cyclone IV.
  "$dl/QuartusLiteSetup-${QUARTUS_VER}-linux.run" --mode unattended \
    --accept_eula 1 --installdir "$QUARTUS_DIR" >/dev/null
  unzip -q -o "$dl/cyclone-${QUARTUS_VER}.qdz" -d "$QUARTUS_DIR"
  rm -rf "$dl"
  quartus_has_families
fi

if [ -x "$QUARTUS_DIR/quartus/bin/quartus_sh" ] && [ -n "${CLAUDE_ENV_FILE:-}" ]; then
  cat >> "$CLAUDE_ENV_FILE" <<ENV
export LC_ALL=C.UTF-8
export QUARTUS_ROOTDIR=$QUARTUS_DIR/quartus
export QUARTUS_BIN=$QUARTUS_DIR/quartus/bin
export PATH=$QUARTUS_DIR/quartus/bin:\$PATH
ENV
fi

verilator --version
riscv64-unknown-elf-gcc --version | head -n 1
python3 -c 'import cocotb; print("cocotb", cocotb.__version__)'
if [ -x "$QUARTUS_DIR/quartus/bin/quartus_sh" ]; then
  LC_ALL=C.UTF-8 "$QUARTUS_DIR/quartus/bin/quartus_sh" --version | sed -n 2p
  LC_ALL=C.UTF-8 "$QUARTUS_DIR/quartus/bin/quartus_sh" --tcl_eval get_family_list
else
  echo "Quartus not installed (set N2A_QUARTUS_GDRIVE_FOLDER to enable)"
fi
