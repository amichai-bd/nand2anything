"""Build a bounded renderer slice from owned C; all output stays in the test dir."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
DEFAULT_SOURCE = ROOT / "src/nand2linux/sw/demos/donut.c"


def renderer(source):
    """Extract only the geometry block, stopping at render's closing brace."""
    start = source.index("#define Q 12")
    function = source.index("static void render(", start)
    opening = source.index("{", function)
    depth = 1
    end = opening + 1
    while depth:
        if source[end] == "{":
            depth += 1
        if source[end] == "}":
            depth -= 1
        end += 1
    geometry = source[start:end]
    assert geometry.count("u += 2") == 1, "renderer sampling loop changed"
    return geometry.replace("u += 2", "u += 86")


def run(command):
    result = subprocess.run(command, capture_output=True, timeout=20, check=True)
    with Path("compile.log").open("ab") as log:
        log.write((repr(command) + "\n").encode() + result.stdout + result.stderr)
    assert not result.stderr, result.stderr.decode()
    return result.stdout


def compile_programs():
    """Current and frozen baseline are compiled under the same flags and oracle."""
    gcc = shutil.which(os.environ.get("N2L_RISCV_GCC", "riscv64-unknown-elf-gcc"))
    objcopy = shutil.which(
        os.environ.get("N2L_RISCV_OBJCOPY", "riscv64-unknown-elf-objcopy")
    )
    cc = shutil.which(os.environ.get("CC", "cc"))
    assert gcc and objcopy and cc, "requires host C compiler and RV32 GCC/objcopy"
    source = Path(os.environ.get("N2L_DONUT_SOURCE", DEFAULT_SOURCE)).resolve()
    baseline = HERE / "donut_baseline.c"
    startup = HERE / "donut_start.S"
    linker = HERE / "donut.ld"
    prefix = """#include <stdint.h>
#include <stddef.h>
#define DEMO_ROWS 30
#define DEMO_COLS 80
void *memset(void *p, int v, size_t n) {
    unsigned char *q=p; while(n--) *q++=(unsigned char)v; return p;
}
"""
    suffix = """
static char cells[DEMO_ROWS][DEMO_COLS];
#ifdef HOST
#include <stdio.h>
int main(void) {
    render(cells,37,91);
    return fwrite(cells,1,sizeof(cells),stdout)==sizeof(cells) ? 0 : 1;
}
#else
void bench(void) {
    *(volatile unsigned *)0x1fff0=1;
    render(cells,37,91);
    *(volatile unsigned *)0x1fff0=2;
    unsigned digest=2166136261u;
    for(unsigned i=0;i<sizeof(cells);i++)
        digest=(digest^(unsigned char)((char*)cells)[i])*16777619u;
    *(volatile unsigned *)0x1fff4=digest;
    *(volatile unsigned *)0x1fff0=3;
}
#endif
"""
    programs = []
    reference = None
    for name, path in [("baseline", baseline), ("current", source)]:
        original = path.read_text()
        text = prefix + renderer(original) + suffix
        cfile = Path(name + ".c").resolve()
        cfile.write_text(text)
        host = Path(name + ".host").resolve()
        run(
            [
                cc,
                "-Os",
                "-DHOST",
                "-fno-builtin",
                "-Wall",
                "-Wextra",
                "-Werror",
                str(cfile),
                "-o",
                str(host),
            ]
        )
        output = run([str(host)])
        assert len(output) == 2400
        if reference is None:
            reference = output
        assert output == reference, (
            "current renderer differs from frozen baseline bytes"
        )
        digest = 2166136261
        for byte in output:
            digest = ((digest ^ byte) * 16777619) & 0xFFFFFFFF
        assert digest == 0x3C07BAE3, "frozen 768-point pose oracle changed"
        elf, binary = Path(name + ".elf").resolve(), Path(name + ".bin").resolve()
        command = [
            gcc,
            "-march=rv32im_zicsr_zifencei",
            "-mabi=ilp32",
            "-Os",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-ffreestanding",
            "-fno-builtin",
            "-fno-pic",
            "-mno-relax",
            "-msmall-data-limit=0",
            "-nostdlib",
            "-nostartfiles",
            "-Wl,--build-id=none",
            f"-Wl,-T,{linker}",
            str(startup),
            str(cfile),
            "-lgcc",
            "-o",
            str(elf),
        ]
        run(command)
        run([objcopy, "-O", "binary", str(elf), str(binary)])
        data = binary.read_bytes()
        assert 0 < len(data) < 0x10000
        data += bytes((-len(data)) % 4)
        words = [
            int.from_bytes(data[i : i + 4], "little") for i in range(0, len(data), 4)
        ]
        record = dict(
            name=name,
            source_sha256=hashlib.sha256(original.encode()).hexdigest(),
            compiled_source_sha256=hashlib.sha256(text.encode()).hexdigest(),
            binary_sha256=hashlib.sha256(data).hexdigest(),
            words=words,
            expected_digest=digest,
            points=768,
            tube_bands=[0, 86, 172],
            angles=[37, 91],
            compiler=run([gcc, "--version"]).decode().splitlines()[0],
            command=command,
        )
        programs.append(record)
    Path("programs.json").write_text(json.dumps(programs, indent=2) + "\n")
    return programs
