"""Stage a reviewed playground Quartus project below workdir/."""
import argparse
from pathlib import Path
import re
import shutil


ROOT = Path(__file__).resolve().parents[3]
FPGA = ROOT / "src/nand2playground/fpga"
PROJECT = "n2p_dma_de10_lite"
PROJECTS = (PROJECT, "n2p_c2c_de2_115", "n2p_c2c_de10_lite")


def stage(destination, project=PROJECT):
    if project not in PROJECTS:
        raise ValueError(f"unsupported project: {project}")
    destination = destination.resolve()
    if not destination.is_relative_to(ROOT / "workdir"):
        raise ValueError("destination must be under this checkout's workdir/")
    qsf = FPGA / f"{project}.qsf"
    files = [qsf, FPGA / f"{project}.qpf",
             ROOT / "src/common/rtl/macros.vh",
             ROOT / "src/common/rtl/assertion_macros.vh"]
    for line in qsf.read_text().splitlines():
        match = re.fullmatch(r"set_global_assignment -name (?:SYSTEMVERILOG_FILE|SDC_FILE) (.+)", line)
        if match:
            source = (FPGA / match.group(1)).resolve()
            if not source.is_relative_to(ROOT):
                raise ValueError(f"source outside checkout: {source}")
            files.append(source)
    for source in files:
        target = destination / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    return destination / "src/nand2playground/fpga"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "workdir/quartus/n2p_dma_2083k")
    parser.add_argument("--project", choices=PROJECTS, default=PROJECT)
    args = parser.parse_args()
    print(stage(args.output, args.project))


if __name__ == "__main__":
    main()
