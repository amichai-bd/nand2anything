"""N2L1 source-only ROM plan/packing; no compiler or serial invocation.

The owning contract is wiki/src/nand2linux/platform/MAS.md. Preserve the
reference ROM/data/stack composition; this is not the old N2A1 builder.
"""
from pathlib import Path
import argparse
import hashlib
import json
import re

ROOT = Path(__file__).resolve().parents[3]
PROJECT = ROOT / "src/nand2linux"
MAP = PROJECT / "cfg/memory_map.yaml"
MANIFEST = PROJECT / "cfg/cached/source_manifest.json"


def layout_from_text(text):
    """Read the pinned map's region-record subset, not a general YAML parser."""
    if text.count("\nregions:\n") != 1 or text.count("\nregisters:\n") != 1:
        raise ValueError("expected one canonical region section")
    section = text.split("\nregions:\n", 1)[1].split("\nregisters:\n", 1)[0]
    records = re.split(r"^  - name: ", section, flags=re.M)[1:]
    regions = {}
    for record in records:
        name = record.splitlines()[0]
        if not re.fullmatch(r"[a-z0-9_]+", name) or name in regions:
            raise ValueError("duplicate or malformed region name")
        values = {}
        for field in ("base", "size"):
            found = re.findall(r"^    " + field + r": (0x[0-9a-fA-F]+|[0-9]+)$", record, re.M)
            if len(found) != 1:
                raise ValueError("missing/ambiguous numeric region field")
            values[field] = int(found[0], 0)
        if values["size"] <= 0 or values["base"] + values["size"] > 1 << 32:
            raise ValueError("invalid region extent")
        regions[name] = values
    for name in ("bootrom", "n2l_data", "firmware", "kernel", "dtb", "ram"):
        if name not in regions:
            raise ValueError("missing required region: " + name)
    rom, data = regions["bootrom"], regions["n2l_data"]
    if rom["base"] % 16 or rom["size"] != 4096 or data["base"] % 4 or data["size"] <= 4096:
        raise ValueError("unsupported ROM/data/stack geometry")
    if max(rom["base"], data["base"]) < min(rom["base"] + rom["size"], data["base"] + data["size"]):
        raise ValueError("ROM and loader workspace overlap")
    return regions


PIN = PROJECT / "cfg/memory_map_pin.json"


def pinned_layout():
    """The current map must match its pin, which records the transferred hash it replaced."""
    pin = json.loads(PIN.read_text())
    manifest = json.loads(MANIFEST.read_text())
    path = MAP.relative_to(ROOT).as_posix()
    # the transfer manifest is a historical record: it names the path the map was transferred to
    rows = [r for r in manifest["files"] if r["destination"] == pin["historical_transfer_destination"]]
    if len(rows) != 1 or rows[0]["destination_sha256"] != pin["historical_transfer_sha256"]:
        raise ValueError("cached map transfer identity mismatch")
    if pin["path"] != path or hashlib.sha256(MAP.read_bytes()).hexdigest() != pin["sha256"]:
        raise ValueError("cached map identity mismatch")
    return layout_from_text(MAP.read_text())


def render_linker(regions):
    rom, data = regions["bootrom"], regions["n2l_data"]
    return "\n".join([
        "/* Destination N2L1 ROM linker, derived from pinned cached memory_map.yaml. */",
        "OUTPUT_ARCH(riscv)", "ENTRY(_start)", "MEMORY", "{",
        f"    BOOTROM (rx) : ORIGIN = 0x{rom['base']:08x}, LENGTH = 0x{rom['size']:08x}",
        f"    DATA (rw) : ORIGIN = 0x{data['base']:08x}, LENGTH = 0x{data['size']:08x}",
        "}", "SECTIONS", "{", "    .text : ALIGN(4) {",
        "        KEEP(*(.text.start))", "        *(.text*)", "        *(.rodata*)",
        "        *(.srodata*)", "        . = ALIGN(4);", "    } > BOOTROM",
        "    .bss (NOLOAD) : ALIGN(4) {", "        __bss_start = .;",
        "        *(.bss*)", "        *(.sbss*)", "        *(COMMON)",
        "        . = ALIGN(4);", "        __bss_end = .;", "    } > DATA",
        "    __stack_size = 0x1000;", "    __stack_top = ORIGIN(DATA) + LENGTH(DATA);",
        "    __stack_bottom = __stack_top - __stack_size;",
        '    ASSERT(_start == ORIGIN(BOOTROM), "boot_rom: _start must sit at the reset vector")',
        '    ASSERT(SIZEOF(.data) == 0, "boot_rom: the loader must have no initialised data")',
        '    ASSERT(__bss_end <= __stack_bottom, "boot_rom: .bss overlaps the stack")',
        "    .data : { *(.data*) *(.sdata*) } > DATA", "}", "",
    ])


def pack_rom(binary):
    if not binary or len(binary) % 4 or len(binary) > 4096:
        raise ValueError("ROM binary must be nonempty, word-aligned and at most4096 bytes")
    padded = binary + bytes(4096 - len(binary))
    return "".join(padded[offset:offset + 16][::-1].hex() + "\n" for offset in range(0, 4096, 16))


def plan(output):
    # Reuse the existing strict destination validator, not a parallel output policy.
    from src.nand2linux.tools.linux_software import output_path
    output = output_path(output)
    if output.exists():
        raise ValueError("fresh absent ROM output required")
    regions = pinned_layout()
    return {"status": "PLAN_ONLY", "output": str(output), "protocol": "N2L1",
            "linker": render_linker(regions), "rom_bytes": 4096, "row_bytes": 16,
            "map_sha256": hashlib.sha256(MAP.read_bytes()).hexdigest(),
            "dts": str(PROJECT / "sw/platform/nand2linux.dts"),
            "dts_sha256": hashlib.sha256((PROJECT / "sw/platform/nand2linux.dts").read_bytes()).hexdigest(),
            "regions": regions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(plan(args.output), indent=2))


if __name__ == "__main__":
    # Direct script and module invocations share the same repository imports.
    import sys
    sys.path.insert(0, str(ROOT))
    main()
