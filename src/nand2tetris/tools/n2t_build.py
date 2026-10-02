#!/usr/bin/env python3
"""Build a Hack ROM image from a directory of `.jack`, `.vm` or `.asm` sources.

`.jack` files compile to `.vm`, every `.vm` (given or compiled) translates
to one `program.asm` with the Sys.init bootstrap, and the assembly becomes
`rom.hex`, the common `n2a_rom` portable image. An `.asm`-only directory is
assembled directly (files concatenated in name order). Output goes below the
repository `workdir/`. See wiki/tools/n2t-sw/SPEC.md.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

if __package__:
    from . import hack_asm, hack_vm, jack_compiler
else:
    import hack_asm
    import hack_vm
    import jack_compiler

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools/build"))
import rom_image  # noqa: E402  (shared exact ROM image definition)


class BuildError(ValueError):
    """The build failed; the message names the stage and cause."""


def rom_hex_text(words: list[int]) -> str:
    """Pad to the 32768-word ROM and render the exact `$readmemh` image."""
    if len(words) > hack_asm.ROM_WORDS:
        raise BuildError(f"{len(words)} words exceed the {hack_asm.ROM_WORDS}-word ROM")
    padded = tuple(words) + (0,) * (hack_asm.ROM_WORDS - len(words))
    return rom_image.format_hex_text(rom_image.RomImage(16, hack_asm.ROM_WORDS, padded))


def output_dir(path: Path | str) -> Path:
    resolved = Path(path).resolve()
    workdir = ROOT / "workdir"
    if not resolved.is_relative_to(workdir) or resolved == workdir:
        raise BuildError(f"output {path} must be below {workdir}")
    return resolved


def collect(sources: list[Path]) -> dict[str, list[Path]]:
    """Expand directories and group sources by suffix, sorted by name."""
    files: list[Path] = []
    for source in sources:
        if source.is_dir():
            files.extend(p for p in sorted(source.iterdir()) if p.suffix in (".jack", ".vm", ".asm"))
        elif source.suffix in (".jack", ".vm", ".asm") and source.is_file():
            files.append(source)
        else:
            raise BuildError(f"{source}: not a .jack/.vm/.asm file or a directory")
    groups = {".jack": [], ".vm": [], ".asm": []}
    for path in files:
        groups[path.suffix].append(path)
    if not files:
        raise BuildError("no .jack, .vm or .asm sources found")
    if groups[".asm"] and (groups[".jack"] or groups[".vm"]):
        raise BuildError("mix .asm sources with .jack/.vm sources is not supported")
    return groups


def build(sources: list[Path], output: Path | str, bootstrap: bool = True) -> dict:
    """Build; returns a summary dict (paths and ROM word count)."""
    groups = collect(sources)
    out = output_dir(output)
    out.mkdir(parents=True, exist_ok=True)
    try:
        if groups[".asm"]:
            asm = "".join(path.read_text(encoding="utf-8") + "\n" for path in groups[".asm"])
        else:
            units = []
            for path in groups[".jack"]:
                vm = jack_compiler.compile_jack(path.read_text(encoding="utf-8"), path.name)
                (out / (path.stem + ".vm")).write_text(vm, encoding="utf-8")
                units.append((path.stem, vm))
            for path in groups[".vm"]:
                units.append((path.stem, path.read_text(encoding="utf-8")))
            names = [unit for unit, _ in units]
            if len(set(names)) != len(names):
                raise BuildError(f"duplicate unit names: {sorted(set(n for n in names if names.count(n) > 1))}")
            asm = hack_vm.translate(units, bootstrap=bootstrap)
        words = hack_asm.assemble(asm)
    except (jack_compiler.JackError, hack_vm.VmError, hack_asm.AsmError) as error:
        raise BuildError(str(error)) from None
    (out / "program.asm").write_text(asm, encoding="utf-8")
    (out / "rom.hex").write_text(rom_hex_text(words), encoding="ascii")
    return {"output": out, "rom": out / "rom.hex", "asm": out / "program.asm", "words": len(words)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sources", type=Path, nargs="+", help="source directory or .jack/.vm/.asm files")
    parser.add_argument("-o", "--output", type=Path, required=True,
                        help="output directory below the repository workdir/")
    parser.add_argument("--no-bootstrap", action="store_true",
                        help="VM programs: omit SP=256 and the call to Sys.init")
    args = parser.parse_args(argv)
    try:
        summary = build(args.sources, args.output, bootstrap=not args.no_bootstrap)
    except (OSError, BuildError) as error:
        print(f"n2t_build: {error}", file=sys.stderr)
        return 2
    print(f"{summary['rom']}: {summary['words']} of {hack_asm.ROM_WORDS} ROM words")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
