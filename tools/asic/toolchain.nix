# Pinned open ASIC toolchain for tools/asic/asic.py (wiki/tools/asic/SPEC.md).
# The host BKM "ASIC toolchain" section owns the install procedure:
#   nix-build tools/asic/toolchain.nix -o <cache>/toolchain
# Every pin here must match cfg/asic.json "toolchain".
#
# OpenROAD 26Q2, KLayout and Yosys come prebuilt from cache.nixos.org (the
# nixos-26.05 channel). The yosys-slang plugin is not packaged there, so it is
# built from source at the commit ORFS 26Q2 pins (a few minutes).
let
  pkgs = import (fetchTarball {
    url = "https://releases.nixos.org/nixos/26.05/nixos-26.05.11767.7993f34ee47e/nixexprs.tar.xz";
    sha256 = "1zlk74yi9xzdbbhr7pbwilzx3ij0wa6xn148a5nzg8vwm8y0nw2f";
  }) { };

  yosys-slang = pkgs.stdenv.mkDerivation {
    pname = "yosys-slang";
    version = "0-unstable-2026-01-02";
    # builtins.fetchGit runs on the host, so it honours the host's git proxy
    # and CA settings; a sandboxed fetcher would not.
    src = builtins.fetchGit {
      url = "https://github.com/povik/yosys-slang.git";
      rev = "64b44616a3798f07453b14ea03e4ac8a16b77313";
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
