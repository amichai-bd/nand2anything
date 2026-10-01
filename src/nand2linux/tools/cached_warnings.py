"""Exact diagnostic contract for the isolated cached BOARD=1 elaboration.

This module never invokes a tool. A match is not build/behavior acceptance.
The owning cached WARNINGS.md limits applicability to the reviewed closure.
"""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re


class WarningMismatch(ValueError):
    pass


HEADER = re.compile(r"^%Warning-([^:]+): (.*?):(\d+):(\d+): (.*)$")


def subjects(text):
    result = []
    for line in text.splitlines():
        if line.startswith("%Warning"):
            match = HEADER.fullmatch(line)
            if not match:
                raise WarningMismatch("malformed diagnostic header")
            code, path, number, column, message = match.groups()
            result.append((code, path, int(number), int(column), message))
    return result


def verify_inputs(contract, root, tool_paths):
    root = Path(root).resolve()
    manifest = root / "src/nand2linux/cfg/cached/source_manifest.json"
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != contract["source_manifest_sha256"]:
        raise WarningMismatch("changed source manifest")
    for row in contract["source_inputs"]:
        path = root / row["path"]
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
            raise WarningMismatch("missing or escaped source: " + row["path"])
        if hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            raise WarningMismatch("changed source: " + row["path"])
    if set(tool_paths) != set(contract["tool_hashes"]):
        raise WarningMismatch("tool binding set differs")
    for name, expected in contract["tool_hashes"].items():
        path = Path(tool_paths[name])
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise WarningMismatch("changed tool: " + name)


def match_diagnostics(contract, stderr, *, stdout="", returncode=0):
    """Require success and the complete exact warning stream, never an error.

    Historical fatal-warning exits are intentionally rejected. Tests may form
    a synthetic successful collection stream; that does not relabel its run.
    Full rendering equality also catches altered continuations/unknown output.
    """
    if returncode != 0:
        raise WarningMismatch("tool did not exit successfully")
    if "%Error" in stderr or "%Error" in stdout:
        raise WarningMismatch("error diagnostic")
    if stdout:
        raise WarningMismatch("unexpected stdout")
    expected = [tuple(row["subject"]) for row in contract["warnings"]]
    actual = subjects(stderr)
    if Counter(actual) != Counter(expected):
        raise WarningMismatch("new, missing, changed or duplicate warning")
    if hashlib.sha256(stderr.encode("utf-8")).hexdigest() != contract["stderr_sha256"]:
        raise WarningMismatch("changed diagnostic context or extra output")
    return {"status": "EXACT_DIAGNOSTICS_MATCH", "warnings": len(actual)}


def load_contract(path):
    contract = json.loads(Path(path).read_text())
    if contract["schema"] != "n2l.cached-warning-contract.v1":
        raise WarningMismatch("wrong schema")
    return contract


def match_native_diagnostics(contract, log, *, returncode, stage_prefix):
    """Match only the pinned elaboration warning subjects, not full-flow acceptance.

    Caller supplies the exact execution-tree UNC prefix (including trailing /).
    No basename matching, arbitrary path stripping or QSF normalization occurs.
    Source/tool/generated identities are separate mandatory caller checks.
    """
    if returncode != 0:
        raise WarningMismatch("native tool did not exit successfully")
    if not stage_prefix or not stage_prefix.endswith("/"):
        raise WarningMismatch("exact stage prefix required")
    actual = []
    for raw in log.splitlines():
        line = raw.strip()
        if re.match(r"%?(?:Fatal |Internal )?Error(?:\s|:|\()", line, re.I):
            raise WarningMismatch("native error diagnostic")
        if re.match(r"(?:Critical )?Warning(?:\s|:|\()", line, re.I):
            match = re.fullmatch(r"Warning \((\d+)\): (.*)", line)
            if not match:
                raise WarningMismatch("unknown native warning form")
            actual.append((int(match[1]), match[2].replace(stage_prefix, "")))
    expected = [(row["code"], row["message"]) for row in contract["subjects"]]
    if Counter(actual) != Counter(expected):
        raise WarningMismatch("new, missing, changed or duplicate native warning")
    summary = f"Info: Quartus Prime Analysis & Elaboration was successful. 0 errors, {len(expected)} warnings"
    if log.splitlines().count(summary) != 1:
        raise WarningMismatch("missing or changed native terminal summary")
    if "Version 25.1std.0 Build 1129" not in log:
        raise WarningMismatch("wrong native version")
    return {"status": "EXACT_CONDITIONAL_DIAGNOSTICS_MATCH", "warnings": len(actual)}
