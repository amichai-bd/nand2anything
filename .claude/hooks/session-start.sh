#!/bin/bash
# Provision the pinned host toolchain in a Claude Code cloud session.
# wiki/bkm/bkm_host.md owns the inventory and canonical locations. Toolchain
# pins and locations are read from cfg/host.json and the files it names; only
# the Quartus installer build and its SHA-1s live here. Each step is skipped
# when its tool is already present, so a cached container starts in seconds.
#
# Quartus is licensed: it installs only when N2A_QUARTUS_GDRIVE_FOLDER (set in
# the cloud environment's settings, never in the repository) names the owner's
# private folder of chunked installers.
set -euo pipefail

if [ "${CLAUDE_CODE_REMOTE:-}" != "true" ]; then
  exit 0
fi

# Read pins from the owning config. The system python3 only needs json, so
# this runs before the venv below exists.
VERILATOR_VERSION='' VERILATOR_PREFIX='' DTC_VERSION='' DTC_PREFIX=''
PY_MIN='' PILLOW_VERSION='' QUARTUS_DIR=''
# An assignment, unlike eval "$(...)", fails under set -e when python3 does.
pins=$(python3 -I - "$CLAUDE_PROJECT_DIR" <<'PY'
import json, os, shlex, sys
root = sys.argv[1]
host = json.load(open(os.path.join(root, "cfg/host.json")))
platform = json.load(open(os.path.join(root, host["riscv"]["pinned_from"])))
home = os.path.expanduser
values = {
    "VERILATOR_VERSION": host["verilator"]["version"],
    "VERILATOR_PREFIX": home(host["verilator"]["prefix"]),
    "DTC_VERSION": platform["tools"]["dtc"],
    "DTC_PREFIX": home(host["dtc_prefix"]),
    "PY_MIN": host["python_minimum"],
    "PILLOW_VERSION": host["pillow_baseline"],
    "QUARTUS_DIR": os.path.dirname(home(host["quartus"]["native_root"])),
}
for key, value in values.items():
    if not isinstance(value, str) or not value:
        sys.exit(f"session-start: config value for {key} must be a non-empty string")
    print(f"{key}={shlex.quote(value)}")
PY
)
eval "$pins"
PY_VENV=$HOME/tools/n2a-py${PY_MIN//./}
QUARTUS_VER=25.1std.0.1129
QUARTUS_SHA1="ce0773469eacab5b7035c175484625f4ec3737d1  QuartusLiteSetup-${QUARTUS_VER}-linux.run
8936dac1b092853f3b49a67fef22968ec10f8087  max10-${QUARTUS_VER}.qdz
835d2b1732549294eed625b692d044135499b5e8  cyclone-${QUARTUS_VER}.qdz"

missing=()
for pkg in autoconf flex bison help2man g++ make perl libfl-dev zlib1g-dev \
  gcc-riscv64-unknown-elf cpio unzip locales "python${PY_MIN}-venv" \
  "python${PY_MIN}-dev"; do
  dpkg -s "$pkg" >/dev/null 2>&1 || missing+=("$pkg")
done
if [ "${#missing[@]}" -gt 0 ]; then
  apt-get update -q
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q "${missing[@]}"
fi

# Quartus's environment script asks for en_US.UTF-8.
if ! locale -a 2>/dev/null | grep -qi '^en_US\.utf8$'; then
  sed -i 's/^# *en_US.UTF-8/en_US.UTF-8/' /etc/locale.gen
  locale-gen >/dev/null
fi

if ! "$VERILATOR_PREFIX/bin/verilator" --version 2>/dev/null \
  | grep -q "Verilator ${VERILATOR_VERSION} "; then
  src=$(mktemp -d)
  git -c advice.detachedHead=false clone -q --depth 1 -b "v$VERILATOR_VERSION" \
    https://github.com/verilator/verilator "$src/verilator"
  (
    cd "$src/verilator"
    autoconf
    ./configure -q --prefix="$VERILATOR_PREFIX"
    make -j"$(nproc)" >/dev/null
    make install >/dev/null
  )
  rm -rf "$src"
fi

# Ubuntu's apt dtc is older than the pinned version.
if ! "$DTC_PREFIX/bin/dtc" --version 2>/dev/null | grep -q "DTC ${DTC_VERSION}$"; then
  src=$(mktemp -d)
  git -c advice.detachedHead=false clone -q --depth 1 -b "v$DTC_VERSION" \
    https://git.kernel.org/pub/scm/utils/dtc/dtc.git "$src/dtc"
  make -s -C "$src/dtc" NO_PYTHON=1 NO_YAML=1 install PREFIX="$DTC_PREFIX" >/dev/null
  rm -rf "$src"
fi

# The image's default python3 may be older than cfg/host.json's minimum.
if [ ! -x "$PY_VENV/bin/python3" ]; then
  "/usr/bin/python${PY_MIN}" -m venv "$PY_VENV"
fi
"$PY_VENV/bin/python3" -m pip install -q --disable-pip-version-check \
  -r "$CLAUDE_PROJECT_DIR/tools/build/requirements-dv.txt" \
  pyyaml pytest "pillow==$PILLOW_VERSION" gdown

quartus_has_families() {
  local families
  families=$(LC_ALL=C.UTF-8 "$QUARTUS_DIR/quartus/bin/quartus_sh" \
    --tcl_eval get_family_list 2>/dev/null) || return 1
  grep -q 'Cyclone IV E' <<<"$families" && grep -q 'MAX 10' <<<"$families"
}

if ! quartus_has_families && [ -n "${N2A_QUARTUS_GDRIVE_FOLDER:-}" ]; then
  dl=$(mktemp -d)
  "$PY_VENV/bin/gdown" -q --folder "$N2A_QUARTUS_GDRIVE_FOLDER" -O "$dl"
  for f in "QuartusLiteSetup-${QUARTUS_VER}-linux.run" \
    "max10-${QUARTUS_VER}.qdz" "cyclone-${QUARTUS_VER}.qdz"; do
    # Numeric order, so part10 follows part9 whatever the padding.
    find "$dl" -maxdepth 1 -name "$f.part*" -print0 | sort -zV \
      | xargs -0 cat > "$dl/$f"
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

if [ -n "${CLAUDE_ENV_FILE:-}" ]; then
  cat >> "$CLAUDE_ENV_FILE" <<ENV
export LC_ALL=C.UTF-8
export VERILATOR=$VERILATOR_PREFIX/bin/verilator
export QUARTUS_ROOTDIR=$QUARTUS_DIR/quartus
export QUARTUS_BIN=$QUARTUS_DIR/quartus/bin
export PATH=$PY_VENV/bin:$VERILATOR_PREFIX/bin:$DTC_PREFIX/bin:$QUARTUS_DIR/quartus/bin:\$PATH
ENV
fi

"$VERILATOR_PREFIX/bin/verilator" --version
"$DTC_PREFIX/bin/dtc" --version
riscv64-unknown-elf-gcc --version | head -n 1
"$PY_VENV/bin/python3" -c \
  'import sys, cocotb; print("python", sys.version.split()[0], "cocotb", cocotb.__version__)'
if quartus_has_families; then
  LC_ALL=C.UTF-8 "$QUARTUS_DIR/quartus/bin/quartus_sh" --version | sed -n 2p
else
  echo "Quartus not installed (set N2A_QUARTUS_GDRIVE_FOLDER to enable)"
fi
