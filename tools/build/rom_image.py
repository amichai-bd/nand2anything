#!/usr/bin/env python3
"""Exact ROM image representation for the common `n2a_rom` backends.

The portable backend reads a Verilog-hex word image with `$readmemh`; the
Intel backend reads an Intel Memory Initialization File (.mif). This module
is the single shared definition of what a complete image is, converts one
representation to the other without changing any word, and proves the
conversion by parsing the result back. It is standard-library only and
runs without a simulator or Quartus.

Image completeness (contract P1, wiki/src/common/memory/SHARED_CONTRACTS.md):
exactly DEPTH data lines, no `@` address records, every line exactly
ceil(DATA_WIDTH / 4) hex digits, value below 2**DATA_WIDTH, no `x`, `z`, `_`,
comments or blank lines. A violation fails closed with the offending line
number; nothing is padded, truncated, reordered or written. Widths not
divisible by four keep their unused high nibble bits zero.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re

CONVERTER_VERSION = "n2a-rom-image-1"
_HEX_LINE = re.compile(r"^[0-9a-fA-F]+$")


class RomImageError(ValueError):
    """An image violates the exact-representation contract."""


@dataclass(frozen=True)
class RomImage:
    data_width: int
    depth: int
    words: tuple[int, ...]

    @property
    def digits(self) -> int:
        return (self.data_width + 3) // 4


def _check_geometry(data_width: int, depth: int) -> None:
    if data_width < 1:
        raise RomImageError(f"DATA_WIDTH must be at least 1, got {data_width}")
    if depth < 2 or depth & (depth - 1):
        raise RomImageError(f"DEPTH must be a power of two and at least 2, got {depth}")


def parse_hex_text(text: str, data_width: int, depth: int) -> RomImage:
    """Parse a `$readmemh` word image under the completeness contract.

    Only the exact producer form is accepted: DEPTH lines of ceil(width/4)
    hex digits each, terminated by `\\n`. Anything `$readmemh` would tolerate
    beyond that (address records, comments, blanks, x/z/_ digits, CRLF,
    a missing final newline) is a contract violation named by line.
    """
    _check_geometry(data_width, depth)
    digits = (data_width + 3) // 4
    if text and not text.endswith("\n"):
        raise RomImageError("image must end with a newline")
    lines = text.split("\n")[:-1] if text else []
    if len(lines) != depth:
        raise RomImageError(f"image has {len(lines)} data lines, DEPTH is {depth}")
    words = []
    for number, line in enumerate(lines, 1):
        if line.startswith("@"):
            raise RomImageError(f"line {number}: address record '@' is not permitted")
        if not _HEX_LINE.match(line):
            raise RomImageError(
                f"line {number}: only hex digits are permitted (no x/z/_, comments, "
                f"blanks or carriage returns): {line!r}")
        if len(line) != digits:
            raise RomImageError(
                f"line {number}: {len(line)} hex digits, DATA_WIDTH {data_width} "
                f"needs exactly {digits}")
        value = int(line, 16)
        if value >= 1 << data_width:
            raise RomImageError(
                f"line {number}: value 0x{line} does not fit in {data_width} bits")
        words.append(value)
    return RomImage(data_width, depth, tuple(words))


def read_text_exact(path: Path) -> str:
    """Read a file byte-for-byte as ASCII: no newline translation, so a
    carriage return or a non-ASCII byte reaches the contract check and the
    hash covers exactly the bytes on disk."""
    data = path.read_bytes()
    try:
        return data.decode("ascii")
    except UnicodeDecodeError as error:
        raise RomImageError(f"{path}: non-ASCII byte at offset {error.start}") from None


def parse_hex_file(path: Path, data_width: int, depth: int) -> RomImage:
    return parse_hex_text(read_text_exact(path), data_width, depth)


def format_hex_text(image: RomImage) -> str:
    """Render the exact producer form (the inverse of parse_hex_text)."""
    return "".join(f"{word:0{image.digits}x}\n" for word in image.words)


def format_mif_text(image: RomImage) -> str:
    """Render the image as an Intel .mif: word i at address i, full width.

    Deterministic: same image, same bytes. The header carries the converter
    version so a staged file names the rule set that produced it.
    """
    address_digits = max(1, (image.depth - 1).bit_length() + 3) // 4
    address_digits = max(address_digits, len(f"{image.depth - 1:x}"))
    out = [
        f"-- {CONVERTER_VERSION}: exact word-for-word image, no padding or truncation\n",
        f"WIDTH={image.data_width};\n",
        f"DEPTH={image.depth};\n",
        "ADDRESS_RADIX=HEX;\n",
        "DATA_RADIX=HEX;\n",
        "CONTENT BEGIN\n",
    ]
    out += [f"  {address:0{address_digits}x} : {word:0{image.digits}x};\n"
            for address, word in enumerate(image.words)]
    out.append("END;\n")
    return "".join(out)


_MIF_HEADER = re.compile(r"^(WIDTH|DEPTH|ADDRESS_RADIX|DATA_RADIX)=(\w+);$")
_MIF_ENTRY = re.compile(r"^\s*([0-9a-fA-F]+)\s*:\s*([0-9a-fA-F]+);$")


def parse_mif_text(text: str) -> RomImage:
    """Parse exactly the .mif form this module writes; anything else fails."""
    header: dict[str, str] = {}
    words: list[int] = []
    in_content = False
    ended = False
    if text and not text.endswith("\n"):
        raise RomImageError("mif must end with a newline")
    for number, line in enumerate(text.split("\n")[:-1] if text else [], 1):
        if ended:
            raise RomImageError(f"mif line {number}: material after END; is not permitted")
        if line.startswith("--"):
            if number != 1:
                raise RomImageError(f"mif line {number}: only the first line may be a comment")
            continue
        if not in_content:
            if line == "CONTENT BEGIN":
                in_content = True
                continue
            match = _MIF_HEADER.match(line)
            if not match:
                raise RomImageError(f"mif line {number}: unexpected header line {line!r}")
            if match[1] in header:
                raise RomImageError(f"mif line {number}: duplicate header {match[1]}")
            header[match[1]] = match[2]
            continue
        if line == "END;":
            ended = True
            continue
        match = _MIF_ENTRY.match(line)
        if not match:
            raise RomImageError(f"mif line {number}: unexpected content line {line!r}")
        if int(match[1], 16) != len(words):
            raise RomImageError(
                f"mif line {number}: address 0x{match[1]} out of order, expected 0x{len(words):x}")
        words.append(int(match[2], 16))
    if not ended:
        raise RomImageError("mif has no END;")
    for key in ("WIDTH", "DEPTH", "ADDRESS_RADIX", "DATA_RADIX"):
        if key not in header:
            raise RomImageError(f"mif header lacks {key}")
    if header["ADDRESS_RADIX"] != "HEX" or header["DATA_RADIX"] != "HEX":
        raise RomImageError("mif radix must be HEX for both address and data")
    data_width, depth = int(header["WIDTH"]), int(header["DEPTH"])
    _check_geometry(data_width, depth)
    if len(words) != depth:
        raise RomImageError(f"mif has {len(words)} words, DEPTH is {depth}")
    for index, word in enumerate(words):
        if word >= 1 << data_width:
            raise RomImageError(f"mif word {index} does not fit in {data_width} bits")
    return RomImage(data_width, depth, tuple(words))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def converter_source_sha256() -> str:
    """Identity of this converter's own source: a version string alone does
    not prove which rules produced a staged file."""
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def convert_hex_to_mif(hex_text: str, data_width: int, depth: int) -> tuple[str, dict]:
    """Convert and self-check: returns the .mif text and a staging record.

    The record is what a staging tool writes into its inputs.json: hashes
    of both representations, the converter version and source hash, the
    line count and the completeness verdict. The round trip is asserted before returning, so a
    caller never receives an unproven file.
    """
    image = parse_hex_text(hex_text, data_width, depth)
    mif_text = format_mif_text(image)
    back = parse_mif_text(mif_text)
    if back != image:
        raise RomImageError("internal: mif round trip differs from the hex image")
    record = {
        "converter_version": CONVERTER_VERSION,
        "converter_source_sha256": converter_source_sha256(),
        "data_width": data_width,
        "depth": depth,
        "line_count": len(image.words),
        "completeness_check": "pass",
        "hex_sha256": sha256_text(hex_text),
        "mif_sha256": sha256_text(mif_text),
    }
    return mif_text, record


def fixture_image(data_width: int, depth: int) -> RomImage:
    """Deterministic non-repeating test pattern used by the committed fixtures.

    A 32-bit LCG (Numerical Recipes constants) supplies 32 fresh bits per
    lane, so every 32-bit lane of a wide word is exercised; the result is
    truncated to the width and the last word forced non-zero so a test
    reading DEPTH-1 proves full depth.
    """
    _check_geometry(data_width, depth)
    mask = (1 << data_width) - 1
    state = 0x2545F491
    words = []
    for _ in range(depth):
        word = 0
        for lane in range(0, data_width, 32):
            state = (1664525 * state + 1013904223) & 0xFFFFFFFF
            word |= (((state >> 8) ^ state) & 0xFFFFFFFF) << lane
        words.append(word & mask)
    if words[-1] == 0:
        words[-1] = mask
    return RomImage(data_width, depth, tuple(words))


if __name__ == "__main__":  # pragma: no cover - tiny convenience for fixture refresh
    import sys
    width, depth, out = int(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3])
    out.write_text(format_hex_text(fixture_image(width, depth)), encoding="ascii")
    print(f"wrote {out} ({depth} x {width})")
