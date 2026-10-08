"""Opt-in native Windows worker for the existing 25 MHz Hack DE2-115 project.

This is a compute-only qualification trial. It does not discover or program
hardware and does not make Windows independent of the WSL desktop's budget.
"""
import ctypes
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

TOOLS = ("quartus_sh", "quartus_map", "quartus_fit", "quartus_sta", "quartus_asm", "quartus_cdb")
PIN = "Version 25.1std.0 Build 1129"
VERSION_LINE = PIN + " 10/21/2025 SC Lite Edition"
DEVICE = "EP4CE115F29C7"
TBB_DIAGNOSTIC = ("TBBmalloc: skip allocation functions replacement in ucrtbase.dll: "
                  "unknown prologue for function _msize")


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, value):
    Path(path).write_bytes((json.dumps(value, indent=2) + "\n").encode("utf-8"))


def tools(bin_dir):
    bin_dir = Path(bin_dir).resolve()
    result = {name: bin_dir / (name + ".exe") for name in TOOLS}
    for name, path in result.items():
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"missing native tool {name}: {path}")
    return result


def plan(bin_dir, project, timeout):
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")
    bin_dir = Path(bin_dir).resolve()
    return {"backend": "native-windows-trial", "device": DEVICE, "clock_hz": 25000000,
            "shared_with_wsl": True, "threads": 2, "timeout_seconds": timeout,
            "commands": [[str(Path(bin_dir) / "quartus_sh.exe"), "--flow", "compile", project],
                         [str(Path(bin_dir) / "quartus_sta.exe"), "-t", "native-audit.tcl"]],
            "physical_actions": False, "retry": False}


class NativeJob:
    """A worker enters its non-breakaway kill-on-close Job before spawning.

    Killing this worker closes its sole job handle, terminating every inherited
    descendant. No other tool or service is enrolled in this job.
    """
    def __init__(self):
        if os.name != "nt":
            raise ValueError("native Job Objects require Windows")
        from ctypes import wintypes
        k = self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.GetCurrentProcess.restype = wintypes.HANDLE
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.SetInformationJobObject.restype = wintypes.BOOL
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.AssignProcessToJobObject.restype = wintypes.BOOL
        k.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                                wintypes.DWORD, ctypes.c_void_p]
        k.QueryInformationJobObject.restype = wintypes.BOOL

        class Basic(ctypes.Structure):
            _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
                        ("flags", wintypes.DWORD), ("minimum", ctypes.c_size_t),
                        ("maximum", ctypes.c_size_t), ("active_limit", wintypes.DWORD),
                        ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                        ("scheduling", wintypes.DWORD)]

        class IO(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in
                        ("read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes")]

        class Limits(ctypes.Structure):
            _fields_ = [("basic", Basic), ("io", IO), ("process_memory", ctypes.c_size_t),
                        ("job_memory", ctypes.c_size_t), ("peak_process", ctypes.c_size_t),
                        ("peak_job", ctypes.c_size_t)]

        self.handle = k.CreateJobObjectW(None, None)
        limits = Limits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE; no breakaway.
        if (not self.handle or not k.SetInformationJobObject(self.handle, 9, ctypes.byref(limits),
                                                            ctypes.sizeof(limits))
                or not k.AssignProcessToJobObject(self.handle, k.GetCurrentProcess())):
            raise OSError(ctypes.get_last_error(), "cannot establish owned compiler job")

    def wait_children(self):
        class Accounting(ctypes.Structure):
            _fields_ = [(name, ctypes.c_int64) for name in ("user", "kernel", "period_user", "period_kernel")] + [
                (name, ctypes.c_uint32) for name in ("faults", "total", "active", "terminated")]
        while True:
            state = Accounting()
            if not self.kernel.QueryInformationJobObject(self.handle, 1, ctypes.byref(state),
                                                          ctypes.sizeof(state), None):
                raise OSError("cannot verify compiler descendants")
            if state.active == 1:  # This worker is the final job member.
                return
            time.sleep(0.02)


def worker(argv):
    path = Path(argv[0])
    if not path.is_absolute() or path.name not in {name + ".exe" for name in TOOLS}:
        raise ValueError("worker accepts only native compiler tools, never programming")
    job = NativeJob()
    child = subprocess.Popen(argv, stdin=subprocess.DEVNULL)
    print(f"[native-owned tool_pid={child.pid} worker_pid={os.getpid()}]", flush=True)
    rc = child.wait()
    job.wait_children()
    print("[native-descendants-terminal]", flush=True)
    return rc


def recovery_gate():
    return Path(tempfile.gettempdir()) / "n2t-quartus-native-recovery.json"


def transaction_path():
    return Path(tempfile.gettempdir()) / "n2t-quartus-native.lock"


def run(argv, cwd, log, timeout):
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")
    started = time.monotonic()
    helper = [sys.executable, str(Path(__file__).resolve()), "--worker", *map(str, argv)]
    gate = recovery_gate()
    ownership = {"state": "OWNED", "parent_pid": os.getpid(), "worker_pid": None,
                 "argv": helper, "log": str(Path(log).resolve()),
                 "deadline_epoch": time.time() + timeout,
                 "worker_source_sha256": digest(__file__),
                 "reap_responsibility": "firstmate must resolve this exact owned worker before native admission"}
    # Persist before launch; a parent crash must not reopen native admission.
    with gate.open("x", encoding="utf-8") as stream:
        json.dump(ownership, stream)
        stream.flush()
        os.fsync(stream.fileno())
    proc = None
    primary = None
    terminal = False
    failures = []
    try:
        proc = subprocess.Popen(helper, cwd=cwd, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        ownership["worker_pid"] = proc.pid
        write_json(gate, ownership)
        try:
            text, _ = proc.communicate(timeout=timeout)
            rc = proc.returncode
        except subprocess.TimeoutExpired:
            proc.kill()  # Worker death closes its Job, including all compiler descendants.
            text, _ = proc.communicate(timeout=15)
            rc = 124
    except BaseException as error:
        primary = error
    finally:
        if proc is None:
            terminal = True  # No worker was created.
        else:
            # Kill failure does not relinquish bounded reap responsibility.
            try:
                if proc.poll() is None:
                    proc.kill()
            except BaseException as error:
                failures.append(error)
            try:
                proc.wait(timeout=15)
                terminal = proc.poll() is not None
            except BaseException as error:
                failures.append(error)
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except BaseException as error:
                failures.append(error)
        if primary is None and failures:
            primary = failures[0]
        if not terminal:
            if primary is None:
                primary = OSError("owned worker terminal state unverified")
            ownership.update(state="UNCERTAIN", cleanup_errors=[str(e) for e in failures],
                             terminal_verified=False)
            primary.add_note("owned worker terminal state unverified; native admission CLOSED by " + str(gate))
            primary.native_cleanup = ownership
        for secondary in failures:
            if secondary is not primary:
                primary.add_note("secondary native cleanup failure: " + repr(secondary))
        try:
            if terminal:
                gate.unlink()
            else:
                write_json(gate, ownership)
        except OSError as error:
            if primary is None:
                raise
            primary.add_note("native ownership receipt/gate update failed: " + str(error))
    if primary is not None:
        raise primary
    decoded = text.decode("utf-8", errors="replace")
    with Path(log).open("ab") as stream:
        stream.write(("$ " + subprocess.list2cmdline(helper) + "\n").encode("utf-8") + text)
        if rc == 124:
            stream.write(f"\n[timeout after {timeout}s; no automatic retry]\n".encode())
    if rc == 0 and "[native-descendants-terminal]" not in decoded:
        raise ValueError("missing terminal descendant proof")
    return rc, round(time.monotonic() - started, 3), decoded


@contextmanager
def transaction():
    import msvcrt
    path = transaction_path()
    stream = path.open("a+b")
    acquired = False
    try:
        stream.seek(0)
        if not stream.read(1):
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            acquired = True
        except OSError as error:
            raise ValueError(f"native Quartus transaction busy: {path}; no retry") from error
        if recovery_gate().exists():
            raise ValueError(f"native ownership unresolved: {recovery_gate()}; admission CLOSED; no retry")
        yield str(path)
    finally:
        primary = sys.exception()
        failures = []
        try:
            if acquired:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        except BaseException as error:
            failures.append(error)
        try:
            stream.close()
        except BaseException as error:
            failures.append(error)
        if primary is not None:
            for error in failures:
                primary.add_note("secondary native transaction teardown failure: " + repr(error))
        elif failures:
            primary = failures[0]
            for error in failures[1:]:
                primary.add_note("secondary native transaction teardown failure: " + repr(error))
            raise primary


def allocator_diagnostics(text):
    diagnostics = [line.strip() for line in text.splitlines() if line.strip().startswith("TBBmalloc:")]
    if any(line != TBB_DIAGNOSTIC for line in diagnostics):
        raise ValueError("unreviewed native allocator diagnostic")
    return diagnostics


def inventory_diagnostics(text):
    diagnostics = allocator_diagnostics(text)
    if any(line.strip().startswith(("Warning (", "Critical Warning (", "Error ("))
           for line in text.splitlines()):
        raise ValueError("unexplained native inventory warning/error")
    return diagnostics


def worker_identity():
    root = Path(__file__).resolve().parents[3]
    head = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    dirty = subprocess.check_output(["git", "-C", str(root), "status", "--porcelain",
                                     "--untracked-files=no"], text=True)
    return {"git_sha": head, "dirty": bool(dirty), "dirty_status": dirty,
            "source_sha256": digest(__file__), "python": sys.executable,
            "python_sha256": digest(sys.executable)}


def inventory(bin_dir, output):
    found = tools(bin_dir)
    receipts = {}
    for name, path in found.items():
        rc, seconds, text = run([str(path), "--version"], output, output / "inventory.log", 30)
        versions = [line.strip() for line in text.splitlines() if line.strip().startswith("Version ")]
        if rc or versions != [VERSION_LINE]:
            raise ValueError(f"unqualified native {name} version; see inventory.log")
        diagnostics = inventory_diagnostics(text)
        receipts[name] = {"path": str(path), "sha256": digest(path), "version_output": text,
                          "seconds": seconds, "startup_diagnostics": diagnostics,
                          "startup_diagnostic_disposition": {
                              "exact_message": TBB_DIAGNOSTIC, "qualified_scope": "inventory-only",
                              "effect": "allocator replacement skipped; hardware compile not qualified",
                              "reference": "https://github.com/uxlfoundation/oneTBB/blob/master/src/tbbmalloc_proxy/proxy.cpp"}}
    script = output / "native-device.tcl"
    script.write_bytes(
        b"load_package device\nputs [get_part_info -family EP4CE115F29C7]\nqexit -success\n")
    rc, _, text = run([str(found["quartus_sh"]), "-t", str(script)], output, output / "inventory.log", 30)
    inventory_diagnostics(text)
    if rc or "{Cyclone IV E}" not in text:
        raise ValueError("required native Cyclone IV E part not recognized")
    write_json(output / "tools.json", {"tools": receipts, "device": DEVICE, "device_query": text,
                                      "worker": worker_identity()})
    return found, receipts


def capacity(output):
    from ctypes import wintypes
    class Memory(ctypes.Structure):
        _fields_ = [("length", wintypes.DWORD), ("load", wintypes.DWORD)] + [
            (name, ctypes.c_uint64) for name in
            ("total_phys", "avail_phys", "total_page", "avail_page", "total_virtual", "avail_virtual", "extended")]
    memory = Memory()
    memory.length = ctypes.sizeof(memory)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(Memory)]
    kernel.GlobalMemoryStatusEx.restype = wintypes.BOOL
    if not kernel.GlobalMemoryStatusEx(ctypes.byref(memory)):
        raise OSError("cannot read shared desktop memory")
    import shutil
    result = {"windows_available_bytes": memory.avail_phys,
              "windows_total_bytes": memory.total_phys, "disk_free_bytes": shutil.disk_usage(output).free,
              "same_physical_desktop_as_wsl": True}
    if memory.avail_phys < 4 * 1024**3 or result["disk_free_bytes"] < 15 * 1024**3:
        raise ValueError("shared Windows/WSL resource gate: need >=4GiB available RAM and >=15GiB free disk")
    return result


def audit_script(project):
    return f"""project_open {project}
create_timing_netlist
read_sdc
update_timing_netlist
report_ucp -file output_files/native-unconstrained.rpt
report_sdc -ignored -file output_files/native-ignored.rpt
set out [open output_files/native-clocks.tsv w]
foreach_in_collection c [get_clocks *] {{
    puts $out "[get_clock_info -name $c]\t[get_clock_info -period $c]"
}}
close $out
set out [open output_files/native-corners.tsv w]
foreach_in_collection c [get_available_operating_conditions] {{
    puts $out "[get_operating_conditions_info -model $c]\t[get_operating_conditions_info -temperature $c]"
}}
close $out
project_close
"""


def source_receipt(q, sources):
    """Bind ROM source and Python generators to the same declared commit."""
    if len(sources) == 1 and sources[0].suffix == ".hex":
        inputs = list(sources)
    else:
        inputs = [path for group in q.n2t_build.collect(sources).values() for path in group]
    inputs += list((q.ROOT / "src/nand2tetris/tools").glob("*.py"))
    inputs += [q.ROOT / "tools/build/rom_image.py", q.ROOT / "tools/host/host_check.py"]
    record = {}
    for path in inputs:
        path = path.resolve()
        try:
            name = path.relative_to(q.ROOT).as_posix()
        except ValueError:
            raise ValueError("native trial ROM sources must belong to the declared repository") from None
        expected = digest(path)
        try:
            blob = subprocess.check_output(["git", "-C", str(q.ROOT), "show", f"HEAD:{name}"],
                                           stderr=subprocess.PIPE)
        except subprocess.CalledProcessError:
            raise ValueError("native input is not committed: " + name) from None
        if hashlib.sha256(blob).hexdigest() != expected:
            raise ValueError("ROM source/generator differs from Git HEAD: " + name)
        record[name] = expected
    return record


def pilot_receipt(q, sources, hardware, checkpoint):
    """Keep the agreed product checkpoint distinct from the evolving runner."""
    if not checkpoint or not re.fullmatch(r"[0-9a-f]{40}", checkpoint):
        raise ValueError("native build requires an explicit 40-digit --source-checkpoint")
    if {path.resolve() for path in sources} != {path.resolve() for path in q.DEFAULT_SOURCES}:
        raise ValueError("native pilot supports only the agreed default Tetris/OS sources")
    files = dict(hardware)
    for group in q.n2t_build.collect(sources).values():
        for path in group:
            files[path.relative_to(q.ROOT).as_posix()] = digest(path)
    for name, expected in files.items():
        blob = subprocess.check_output(["git", "-C", str(q.ROOT), "show", f"{checkpoint}:{name}"],
                                       stderr=subprocess.PIPE)
        if hashlib.sha256(blob).hexdigest() != expected:
            raise ValueError("native pilot input differs from approved checkpoint: " + name)
    return {"source_sha": checkpoint, "files": files}


def validate(project_dir, q, log_text):
    reports = project_dir / "output_files"
    hashes = {}
    names = [f"{q.PROJECT}.{suffix}" for suffix in
             ("map.rpt", "fit.rpt", "sta.rpt", "sta.summary", "asm.rpt", "sof")]
    names += ["native-corners.tsv", "native-clocks.tsv", "native-unconstrained.rpt", "native-ignored.rpt"]
    for name in names:
        p = reports / name
        if not p.is_file() or p.is_symlink() or p.stat().st_size == 0:
            raise ValueError(f"missing native full-flow artifact {p.name}")
        hashes[p.name] = digest(p)
    fit = (reports / f"{q.PROJECT}.fit.rpt").read_text(encoding="latin-1")
    asm = (reports / f"{q.PROJECT}.asm.rpt").read_text(encoding="latin-1")
    if (not re.search(r";\s*Device\s*;\s*EP4CE115F29C7\s*;", fit)
            or not re.search(r";\s*Fitter Status\s*;\s*Successful", fit)
            or not re.search(r";\s*Assembler Status\s*;\s*Successful", asm)
            or "Info (293000): Quartus Prime Full Compilation was successful." not in log_text):
        raise ValueError("native device/fitter/assembler completion evidence missing")
    result = q.review(project_dir, log_text)
    if not result["family_override_applied"] or not result["timing_met"] or result["critical_warnings"]:
        raise ValueError("native family/timing/critical-warning gate failed")
    summary = (reports / f"{q.PROJECT}.sta.summary").read_text(encoding="latin-1")
    rows = re.findall(r"^Type\s*:\s*(.+?) Model (.+?) '([^']+)'\s*"
                      r"Slack\s*:\s*(-?\d+(?:\.\d+)?)\s*TNS\s*:\s*(-?\d+(?:\.\d+)?)", summary, re.M)
    if (not rows or len(rows) != len(re.findall(r"^Type\s*:", summary, re.M))
            or any(float(slack) < 0 or float(tns) != 0 for _, _, _, slack, tns in rows)):
        raise ValueError("missing/failing native all-corner timing")
    corners = (reports / "native-corners.tsv").read_text().splitlines()
    available = {(model.lower(), float(temp)) for model, temp in (line.split("\t") for line in corners)}
    observed = {(corner.split()[0].lower(), float(corner.split()[-1].removesuffix("C"))) for corner, *_ in rows}
    if not available or available != observed:
        raise ValueError("native timing summary does not cover all available corners")
    kinds = {kind for _, kind, *_ in rows}
    if not {"Setup", "Hold", "Recovery", "Removal", "Minimum Pulse Width"} <= kinds:
        raise ValueError("incomplete native timing checks")
    ucp = (reports / "native-unconstrained.rpt").read_text(encoding="latin-1")
    categories = ("Illegal Clocks", "Unconstrained Clocks", "Unconstrained Input Ports",
                  "Unconstrained Input Port Paths", "Unconstrained Output Ports", "Unconstrained Output Port Paths")
    for category in categories:
        counts = re.search(r";\s*" + category + r"\s*;\s*(\d+)\s*;\s*(\d+)\s*;", ucp)
        if not counts or counts.groups() != ("0", "0"):
            raise ValueError("unconstrained native timing: " + category)
    ignored = (reports / "native-ignored.rpt").read_text(encoding="latin-1")
    if not re.fullmatch(r"\s*-+\s*;\s*SDC Assignments\s*;\s*-+\s*No constraints were ignored\.\s*", ignored):
        raise ValueError("native ignored SDC constraints")
    clocks = dict(line.split("\t") for line in (reports / "native-clocks.tsv").read_text().splitlines())
    system = {name: period for name, period in clocks.items() if name.endswith("clk[0]")}
    if len(system) != 1 or float(next(iter(system.values()))) != 40.0:
        raise ValueError("native system clock is not the required 25MHz")
    system_clock = next(iter(system))
    keys = {(corner.split()[0].lower(), float(corner.split()[-1].removesuffix("C")), kind, clock)
            for corner, kind, clock, *_ in rows}
    required = {(model, temp, kind, system_clock) for model, temp in available
                for kind in ("Setup", "Hold", "Recovery", "Removal", "Minimum Pulse Width")}
    required |= {(model, temp, kind, clock) for model, temp in available
                 for kind in ("Setup", "Hold") for clock in ("vga_dac_clk", "jtag_tck")}
    if (not required <= keys or float(clocks.get("vga_dac_clk", "nan")) != 40.0
            or float(clocks.get("jtag_tck", "nan")) != 100.0
            or float(clocks.get("clk_50", "nan")) != 20.0):
        raise ValueError("missing required per-clock all-corner timing")
    # Until exact native warning lines and hierarchies have been qualified,
    # warn-bearing builds retain all reports but cannot claim acceptance.
    warning_lines = [line.strip() for line in log_text.splitlines()
                     if line.strip().startswith(("Warning (", "Critical Warning ("))]
    if warning_lines:
        raise ValueError("native warning dispositions require exact-line qualification; reports retained")
    allocator_diagnostics(log_text)
    result.update(report_sha256=hashes, corners=sorted(available), clocks=clocks)
    return result


def main(args, q):
    if args.action != "build":
        raise ValueError("native trial supports build only; update/program are Linux board-host actions")
    bin_dir = args.quartus_bin or Path(os.environ.get("QUARTUS_BIN", "C:/altera_lite/25.1std/quartus/bin64"))
    planned = plan(bin_dir, q.PROJECT, args.timeout_seconds)
    planned["source_checkpoint"] = args.source_checkpoint
    if args.dry_run:
        print(json.dumps(planned, indent=2))
        return 0
    if os.name != "nt":
        raise ValueError("native Windows execution requires Windows")
    output = q.fresh_output(args.output)
    if args.check_tools:
        output.mkdir(parents=True)
        with transaction():
            _, receipts = inventory(bin_dir, output)
        print(json.dumps({"inventory": str(output / "tools.json"), "tools": list(receipts)}))
        return 0
    output.parent.mkdir(parents=True, exist_ok=True)
    budget = capacity(output.parent)
    sources = args.sources or list(q.DEFAULT_SOURCES)
    generators = source_receipt(q, sources)
    rom = q.build_rom(sources, output)
    stage = q.stage(output, rom)
    for name, expected in stage["files"].items():
        if digest(output / name) != expected or digest(q.ROOT / name) != expected:
            raise ValueError("staged source byte mismatch: " + name)
        blob = subprocess.check_output(["git", "-C", str(q.ROOT), "show", f"HEAD:{name}"])
        if hashlib.sha256(blob).hexdigest() != expected:
            raise ValueError("source differs from its declared Git commit: " + name)
    worker_sha = subprocess.check_output(["git", "-C", str(q.ROOT), "rev-parse", "HEAD"], text=True).strip()
    pilot = pilot_receipt(q, sources, stage["files"], args.source_checkpoint)
    compiled_sha = pilot["source_sha"]
    dirty = subprocess.check_output(["git", "-C", str(q.ROOT), "status", "--porcelain", "--untracked-files=no"], text=True)
    stage.update(source_sha=compiled_sha, worker_git_sha=worker_sha, worker_dirty=bool(dirty),
                 worker_dirty_status=dirty, pilot_inputs=pilot["files"],
                 host_budget=budget, plan=planned, program_inputs=generators,
                 python={"version": sys.version, "path": sys.executable, "sha256": digest(sys.executable)},
                 worker_sha256=digest(__file__))
    write_json(output / "stage.json", stage)
    project_dir = output / q.FPGA
    (project_dir / "native-audit.tcl").write_bytes(audit_script(q.PROJECT).encode("ascii"))
    try:
        with transaction() as lock:
            found, receipts = inventory(bin_dir, output)
            executions = []
            for command, log_name in zip(planned["commands"], ("compile.log", "native-audit.log")):
                rc, seconds, text = run(command, project_dir, project_dir / log_name, args.timeout_seconds)
                executions.append({"argv": command, "returncode": rc, "seconds": seconds, "log": log_name})
                write_json(output / "native-executions.json", {"source_sha": compiled_sha,
                           "worker_git_sha": worker_sha, "commands": executions})
                if rc:
                    raise ValueError(f"native {log_name} exited {rc}; no retry; reports retained")
            log_text = "\n".join((project_dir / name).read_text(errors="replace")
                                 for name in ("compile.log", "native-audit.log"))
            for name, expected in stage["files"].items():
                if digest(output / name) != expected:
                    raise ValueError("compiler changed staged source: " + name)
            if digest(project_dir / q.ROM_MIF) != stage["rom"]["mif_sha256"]:
                raise ValueError("compiler changed staged ROM image")
            result = validate(project_dir, q, log_text)
            result.update(source_sha=compiled_sha, worker_git_sha=worker_sha,
                          worker_dirty=bool(dirty), worker_dirty_status=dirty,
                          tools=receipts, lock=lock, physical_evidence=False,
                          qualification="trial-only", source_manifest=str(output / "stage.json"))
            write_json(project_dir / "compile.json", result)
    except (ValueError, OSError, KeyboardInterrupt) as error:
        sof = project_dir / "output_files" / f"{q.PROJECT}.sof"
        record = {"state": "BLOCKED", "reason": str(error) or type(error).__name__,
                  "source_sha": compiled_sha, "worker_git_sha": worker_sha, "sof_sha256": None}
        record.update(worker_dirty=bool(dirty), worker_dirty_status=dirty)
        record["error_notes"] = list(getattr(error, "__notes__", ()))
        record["native_cleanup"] = getattr(error, "native_cleanup", None)
        try:
            if sof.is_file():
                record["sof_sha256"] = digest(sof)
        except OSError as hash_error:
            record["sof_read_error"] = str(hash_error)
        try:
            write_json(output / "native-validation.json", record)
        except OSError as receipt_error:
            error.add_note("cannot retain failure receipt: " + str(receipt_error))
        raise
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] != ["--worker"] or len(sys.argv) < 3:
        raise SystemExit("internal owned compiler worker only")
    try:
        raise SystemExit(worker(sys.argv[2:]))
    except (ValueError, OSError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(2)
