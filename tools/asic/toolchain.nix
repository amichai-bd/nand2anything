# Pinned open ASIC toolchain for tools/asic/asic.py (wiki/tools/asic/SPEC.md).
# The host BKM "ASIC toolchain" section owns the install procedure:
#   nix-build tools/asic/toolchain.nix -o <cache>/toolchain
# Source pins (nixpkgs tarball, yosys-slang commit) are read from
# cfg/asic.json "toolchain", the single copy; doctor checks the built versions.
#
# OpenROAD 26Q2, KLayout and Yosys come prebuilt from cache.nixos.org (the
# nixos-26.05 channel). The yosys-slang plugin is not packaged there, so it is
# built from source at the commit ORFS 26Q2 pins (a few minutes).
let
  pins = (builtins.fromJSON (builtins.readFile ../../cfg/asic.json)).toolchain;
  pkgs = import (fetchTarball {
    url = pins.nixpkgs;
    sha256 = pins.nixpkgs_sha256;
  }) { };

  yosys-slang = pkgs.stdenv.mkDerivation {
    pname = "yosys-slang";
    version = "0-unstable-2026-01-02";
    # builtins.fetchGit runs on the host, so it honours the host's git proxy
    # and CA settings; a sandboxed fetcher would not.
    src = builtins.fetchGit {
      url = pins.yosys_slang_url;
      rev = pins.yosys_slang_rev;
      submodules = true;
    };
    nativeBuildInputs = [ pkgs.cmake pkgs.python3 ];
    buildInputs = [ pkgs.yosys pkgs.readline pkgs.zlib ];
    cmakeFlags = [ "-DYOSYS_CONFIG=${pkgs.yosys}/bin/yosys-config" ];
    installPhase = ''
      mkdir -p $out/share/yosys/plugins
      cp slang.so $out/share/yosys/plugins/slang.so
    '';
    passthru.plugin = "slang";
  };
in
pkgs.symlinkJoin {
  name = "n2a-asic-toolchain";
  paths = [
    (pkgs.yosys.withPlugins [ yosys-slang ])
    pkgs.openroad
    pkgs.klayout
    # ORFS stage scripts call GNU `time` for their elapsed/peak-memory lines.
    pkgs.time
  ];
}
