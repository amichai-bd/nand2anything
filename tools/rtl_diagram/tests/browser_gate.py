#!/usr/bin/env python3
"""Rendered-interaction gate for the offline viewer using an installed Chrome.

Drives an already-installed Chromium-based browser over the DevTools protocol
through the ``--remote-debugging-pipe`` file descriptors (no TCP debugging
port), with a temporary isolated user-data directory under ``workdir/``,
loading only ``file://`` URLs of generated viewer files. Page http(s)
requests are intercepted through CDP Fetch and failed; any attempt fails the
gate. This is request interception, not an OS network sandbox. Nothing is
installed or downloaded. The browser runs in its own session owned by this
script, bounded by ``--timeout`` (default 30 s); the whole process group is
terminated and waited for, its stderr goes to a log under ``workdir/``, and
the profile directory is removed afterwards.

Checks: one focusable box per instance; clicking a box fills the Details
panel; arrow keys walk parent/child/sibling; ``/`` focuses search and Enter
selects the first hit; switching to a blocked profile draws no boxes and
arrow keys raise nothing; a malformed ``#`` fragment loads without an
uncaught exception. Any page exception or console error fails the gate.

Usage:
  browser_gate.py --browser /usr/bin/google-chrome --html FILE [--timeout 30] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]


class GateError(Exception):
    """The viewer failed a rendered-interaction check."""


def browser_argv(browser: str, user_data_dir: Path) -> list[str]:
    """Exact launch line. Isolated profile, headless, pipe-only DevTools, no
    first-run UI, no extensions, sync, background networking or crash
    reporting. The resolver rule is defense in depth only; request
    interception in run_gate is the enforced check."""
    return [
        browser,
        "--headless=new",
        "--remote-debugging-pipe",
        f"--user-data-dir={user_data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-sync",
        "--disable-background-networking",
        "--disable-component-update",
        "--disable-breakpad",
        "--disable-crash-reporter",
        "--metrics-recording-only",
        "--use-mock-keychain",
        "--host-resolver-rules=MAP * ~NOTFOUND",
        "--window-size=1400,900",
        "about:blank",
    ]


class Devtools:
    """Minimal DevTools client over the pipe (fd 3 out, fd 4 in), flat sessions."""

    def __init__(self, process: subprocess.Popen, write_fd: int, read_fd: int, deadline: float) -> None:
        self.process = process
        self.write_fd = write_fd
        self.read_fd = read_fd
        self.deadline = deadline
        self.next_id = 1
        self.buffer = b""
        self.events: list[dict[str, Any]] = []

    def _remaining(self) -> float:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise GateError("browser gate exceeded its time budget")
        return remaining

    def _read_message(self) -> dict[str, Any]:
        import select

        while b"\0" not in self.buffer:
            ready, _, _ = select.select([self.read_fd], [], [], self._remaining())
            if not ready:
                raise GateError("timed out waiting for the browser")
            try:
                chunk = os.read(self.read_fd, 65536)
            except OSError as error:
                raise GateError(f"browser pipe read failed: {error}") from error
            if not chunk:
                raise GateError("browser closed the DevTools pipe")
            self.buffer += chunk
        raw, _, self.buffer = self.buffer.partition(b"\0")
        return json.loads(raw.decode("utf-8"))

    def send(self, method: str, params: dict[str, Any] | None = None, session: str | None = None) -> dict[str, Any]:
        message: dict[str, Any] = {"id": self.next_id, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        self.next_id += 1
        try:
            os.write(self.write_fd, json.dumps(message).encode("utf-8") + b"\0")
        except (BrokenPipeError, OSError) as error:
            raise GateError(f"browser pipe closed while sending {method}: {error}") from error
        while True:
            reply = self._read_message()
            if reply.get("id") == message["id"]:
                if "error" in reply:
                    raise GateError(f"{method} failed: {reply['error']}")
                return reply.get("result", {})
            self.events.append(reply)

    def drain(self, seconds: float) -> None:
        import select

        end = time.monotonic() + seconds
        while time.monotonic() < end:
            ready, _, _ = select.select([self.read_fd], [], [], max(0.0, end - time.monotonic()))
            if not ready:
                break
            chunk = os.read(self.read_fd, 65536)
            if not chunk:
                break
            self.buffer += chunk
            while b"\0" in self.buffer:
                raw, _, self.buffer = self.buffer.partition(b"\0")
                self.events.append(json.loads(raw.decode("utf-8")))

    def page_errors(self) -> list[str]:
        errors = []
        for event in self.events:
            if event.get("method") == "Runtime.exceptionThrown":
                details = event["params"]["exceptionDetails"]
                errors.append("exception: " + (details.get("exception", {}).get("description") or details.get("text", "?")))
            elif event.get("method") == "Runtime.consoleAPICalled" and event["params"].get("type") in ("error", "assert"):
                errors.append("console." + event["params"]["type"] + ": " + " ".join(str(a.get("value", a.get("description", ""))) for a in event["params"].get("args", [])))
        return errors


PIPE_IN_FD = 3   # browser reads DevTools messages here
PIPE_OUT_FD = 4  # browser writes DevTools messages here


def launch_with_pipe(argv: list[str], stdio, env: dict[str, str]) -> tuple[subprocess.Popen, int, int]:
    """Start ``argv`` in its own session with DevTools pipe fds 3 and 4.

    The child ends of two pipes are moved onto fds 3 and 4 in the child by
    ``preexec_fn``. CPython runs ``preexec_fn`` before it closes inherited
    descriptors, and it keeps only ``pass_fds``, so 3 and 4 themselves are
    listed in ``pass_fds`` (with the original ends) to survive that close, and
    the original ends are closed in the child so only stdio plus 3/4 remain.
    The parent's own fds 3 and 4, whatever they are, are never touched. Returns
    the process and the parent's (write_to_browser, read_from_browser) fds;
    the child ends are closed in the parent before returning.
    """
    read_parent, write_child = os.pipe()   # browser fd 4 -> us
    read_child, write_parent = os.pipe()   # us -> browser fd 3
    try:
        process = subprocess.Popen(
            argv,
            pass_fds=(read_child, write_child, PIPE_IN_FD, PIPE_OUT_FD),
            stdin=subprocess.DEVNULL,
            stdout=stdio,
            stderr=stdio,
            start_new_session=True,
            preexec_fn=lambda: _child_fd_layout(read_child, write_child),
            env=env,
        )
    except Exception:
        for fd in (read_parent, write_child, read_child, write_parent):
            os.close(fd)
        raise
    os.close(read_child)
    os.close(write_child)
    return process, write_parent, read_parent


def _child_fd_layout(read_child: int, write_child: int) -> None:
    """Runs in the child before exec: place the pipe ends on fds 3 and 4 and
    drop their original numbers so the browser sees exactly stdio plus 3/4."""
    os.dup2(read_child, PIPE_IN_FD)
    os.dup2(write_child, PIPE_OUT_FD)
    for fd in (read_child, write_child):
        if fd not in (PIPE_IN_FD, PIPE_OUT_FD):
            os.close(fd)


def group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def terminate_group(process: subprocess.Popen) -> None:
    """Stop the browser and every descendant, then prove the group is gone.

    The process leads its own session, so its process group is the owned set
    (Chrome's renderer, GPU and utility children included). SIGTERM the group
    and wait for the leader; if the leader is gone but any group member
    survives, SIGKILL the group and poll; if members still survive after the
    budget, raise so the leak is never silent.
    """
    import signal

    pgid = process.pid
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=5.0)
    except subprocess.TimeoutExpired:
        pass
    deadline = time.monotonic() + 5.0
    killed = False
    while group_alive(pgid):
        if not killed:
            try:
                os.killpg(pgid, signal.SIGKILL)
            except ProcessLookupError:
                break
            killed = True
        if process.poll() is None:
            try:
                process.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                pass
        if time.monotonic() > deadline:
            raise GateError(f"owned browser process group {pgid} survived SIGKILL; manual cleanup required")
        time.sleep(0.05)
    if process.poll() is None:
        process.wait(timeout=1.0)


def release_resources(process: subprocess.Popen | None, fds: list[int], stderr_file, user_data_dir: Path | None) -> None:
    """Release everything the gate owns, in order, even when a step raises.

    Group termination runs first; whatever it does, the parent pipe ends are
    closed, the stderr log handle is closed and the temporary profile is
    removed. A termination failure is re-raised only after the rest is done,
    so a surviving process group can never also leak descriptors or a
    profile directory. The stderr log itself is kept as evidence.
    """
    try:
        if process is not None:
            terminate_group(process)
    finally:
        try:
            for fd in fds:
                try:
                    os.close(fd)
                except OSError:
                    pass
        finally:
            try:
                if stderr_file is not None:
                    stderr_file.close()
            finally:
                if user_data_dir is not None:
                    shutil.rmtree(user_data_dir, ignore_errors=True)


def run_gate(browser: str, html: Path, timeout: float, workdir: Path) -> list[str]:
    """Run every check; return the list of passed check names or raise GateError.

    Setup (profile directory, pipes, stderr file, process) happens inside the
    guarded region so every resource is released on any failure, including a
    failed launch. Page network access is intercepted through CDP Fetch: any
    http(s) request is failed and recorded as a gate violation; the DNS
    resolver flag is only defense in depth, not a sandbox.
    """
    if not os.access(browser, os.X_OK):
        raise GateError(f"browser is not executable: {browser}")
    html = html.resolve()
    if not html.is_file():
        raise GateError(f"viewer file not found: {html}")
    workdir.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    passed: list[str] = []
    user_data_dir: Path | None = None
    process: subprocess.Popen | None = None
    stderr_file = None
    fds: list[int] = []
    try:
        user_data_dir = Path(tempfile.mkdtemp(prefix="chrome-profile-", dir=workdir))
        stderr_path = user_data_dir.with_name(user_data_dir.name + "-stderr.log")
        stderr_file = stderr_path.open("wb")
        env = dict(os.environ)
        env.pop("DISPLAY", None)  # headless; never attach to a live display
        process, write_parent, read_parent = launch_with_pipe(browser_argv(browser, user_data_dir), stderr_file, env)
        fds = [read_parent, write_parent]
        dev = Devtools(process, write_parent, read_parent, deadline)
        target = dev.send("Target.createTarget", {"url": "about:blank"})["targetId"]
        session = dev.send("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
        dev.send("Runtime.enable", session=session)
        dev.send("Page.enable", session=session)
        # Intercept every http(s) request the page might make and fail it.
        dev.send("Fetch.enable", {"patterns": [{"urlPattern": "http://*"}, {"urlPattern": "https://*"}]}, session)
        blocked_requests: list[str] = []

        def service_events() -> None:
            for event in list(dev.events):
                if event.get("method") == "Fetch.requestPaused" and event.get("sessionId") == session:
                    dev.events.remove(event)
                    blocked_requests.append(event["params"]["request"]["url"])
                    dev.send("Fetch.failRequest", {"requestId": event["params"]["requestId"], "errorReason": "BlockedByClient"}, session)

        def evaluate(expression: str) -> Any:
            service_events()
            result = dev.send("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True}, session)
            if "exceptionDetails" in result:
                raise GateError(f"evaluate failed: {result['exceptionDetails'].get('text')} :: {expression[:120]}")
            return result.get("result", {}).get("value")

        def navigate(url: str) -> None:
            if not url.startswith("file://"):
                raise GateError(f"gate only loads local generated files, refused {url}")
            dev.send("Page.navigate", {"url": url}, session)
            for _ in range(200):
                dev.drain(0.05)
                service_events()
                if evaluate("document.readyState === 'complete' && !!document.getElementById('diagram-data')"):
                    return
            raise GateError(f"page did not finish loading: {url}")

        def key(name: str, text: str | None = None) -> None:
            params: dict[str, Any] = {"type": "keyDown", "key": name, "code": name if len(name) > 1 else f"Key{name.upper()}"}
            if text is not None:
                params["text"] = text
            dev.send("Input.dispatchKeyEvent", params, session)
            dev.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": name}, session)

        navigate(html.as_uri())
        data = evaluate("JSON.parse(document.getElementById('diagram-data').textContent)")
        profiles = data["profiles"]
        elaborated = [i for i, p in enumerate(profiles) if "blocked" not in p]
        blocked = [i for i, p in enumerate(profiles) if "blocked" in p]
        if not elaborated:
            raise GateError("viewer file has no elaborated profile to exercise")
        first = profiles[elaborated[0]]
        if elaborated[0] != 0:
            evaluate(f"(() => {{ const s = document.getElementById('profile'); s.value = '{elaborated[0]}'; s.dispatchEvent(new Event('change')); return true; }})()")
        count = evaluate("document.querySelectorAll('g.node[role=\"button\"][tabindex=\"0\"]').length")
        if count != len(first["instances"]):
            raise GateError(f"rendered {count} boxes for {len(first['instances'])} instances")
        passed.append("one-focusable-box-per-instance")

        top = first["instances"][0]
        child_id = (first["layout"]["order"].get("0") or top["children"])[0]
        child = first["instances"][child_id]
        evaluate(f"document.querySelector('g.node[data-id=\"{child_id}\"]').dispatchEvent(new MouseEvent('click', {{bubbles: true}}))")
        details = evaluate("document.getElementById('tab-details').textContent")
        module = first["modules"][child["module"]]
        for needle in (child["path"], module["orig_name"], f"{module['loc']} ({data['loc_metric']['name']})", "Child instances"):
            if needle not in details:
                raise GateError(f"details panel lacks {needle!r} after clicking {child['path']}")
        if not evaluate(f"document.querySelector('g.node[data-id=\"{child_id}\"]').classList.contains('selected')"):
            raise GateError("clicked box is not marked selected")
        passed.append("click-fills-details")

        evaluate(f"document.querySelector('g.node[data-id=\"{child_id}\"]').focus()")
        key("ArrowUp")
        if evaluate("document.querySelector('g.node.selected').dataset.id") != "0":
            raise GateError("ArrowUp did not select the parent")
        key("ArrowDown")
        if evaluate("document.querySelector('g.node.selected').dataset.id") != str(child_id):
            raise GateError("ArrowDown did not select the first ordered child")
        siblings = first["layout"]["order"].get("0") or top["children"]
        if len(siblings) > 1:
            key("ArrowRight")
            if evaluate("document.querySelector('g.node.selected').dataset.id") != str(siblings[1]):
                raise GateError("ArrowRight did not select the next sibling")
            key("ArrowLeft")
            if evaluate("document.querySelector('g.node.selected').dataset.id") != str(siblings[0]):
                raise GateError("ArrowLeft did not return to the previous sibling")
        key("Enter")
        if not evaluate("document.getElementById('tab-details').classList.contains('active')"):
            raise GateError("Enter did not show the Details tab")
        passed.append("arrow-key-hierarchy-navigation")

        key("/", "/")
        if evaluate("document.activeElement && document.activeElement.id") != "search":
            raise GateError("'/' did not focus the search box")
        needle = first["instances"][-1]["name"]
        evaluate(f"(() => {{ const s = document.getElementById('search'); s.value = {json.dumps(needle)}; s.dispatchEvent(new Event('input')); return true; }})()")
        hits = evaluate("document.querySelectorAll('g.node.hit').length")
        if hits < 1:
            raise GateError(f"search for {needle!r} highlighted nothing")
        key("Enter")
        if not evaluate("document.querySelector('g.node.selected') && document.querySelector('g.node.selected').classList.contains('hit')"):
            raise GateError("Enter in search did not select a matching box")
        key("Escape")
        if evaluate("document.querySelectorAll('g.node.dim').length") != 0:
            raise GateError("Escape did not clear the search dimming")
        passed.append("search-focus-select-clear")

        if blocked:
            evaluate(f"(() => {{ const s = document.getElementById('profile'); s.value = '{blocked[0]}'; s.dispatchEvent(new Event('change')); return true; }})()")
            if evaluate("document.querySelectorAll('g.node').length") != 0:
                raise GateError("blocked profile drew instance boxes")
            if profiles[blocked[0]]["blocked"]["reason"].split(".")[0] not in evaluate("document.getElementById('canvas').textContent"):
                raise GateError("blocked profile does not show its reason on the canvas")
            evaluate("document.getElementById('canvas').focus()")
            for name in ("ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight", "Enter"):
                key(name)
            dev.drain(0.2)
            errors = dev.page_errors()
            if errors:
                raise GateError("blocked profile navigation raised: " + "; ".join(errors))
            passed.append("blocked-profile-keys-are-inert")

        # A fragment change on the same document is not a load; go through
        # about:blank so the malformed fragment is applied on a fresh load.
        dev.send("Page.navigate", {"url": "about:blank"}, session)
        dev.drain(0.2)
        navigate(html.as_uri() + "#%E0%A4%A")
        dev.drain(0.2)
        if evaluate("document.querySelectorAll('g.node').length") < 1:
            raise GateError("malformed fragment prevented rendering")
        passed.append("malformed-fragment-tolerated")

        dev.drain(0.3)
        errors = dev.page_errors()
        if errors:
            raise GateError("page errors during the gate: " + "; ".join(errors))
        passed.append("no-page-errors")
        service_events()
        if blocked_requests:
            raise GateError("page attempted network requests (blocked): " + ", ".join(blocked_requests[:5]))
        passed.append("no-network-requests")
        return passed
    finally:
        release_resources(process, fds, stderr_file, user_data_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--browser", required=True, help="installed Chromium-based browser executable")
    parser.add_argument("--html", required=True, help="generated viewer HTML to exercise")
    parser.add_argument("--timeout", type=float, default=30.0, help="total wall-clock budget in seconds")
    parser.add_argument("--workdir", default=str(REPO_ROOT / "workdir" / "browser-gate"), help="where the temporary browser profile lives")
    parser.add_argument("--dry-run", action="store_true", help="print the exact browser argv and exit without launching")
    args = parser.parse_args(argv)
    if args.dry_run:
        print(" ".join(browser_argv(args.browser, Path(args.workdir) / "chrome-profile-XXXX")))
        print(f"url: {Path(args.html).resolve().as_uri()}  timeout: {args.timeout}s")
        return 0
    try:
        passed = run_gate(args.browser, Path(args.html), args.timeout, Path(args.workdir))
    except GateError as error:
        print(f"BROWSER GATE FAIL: {error}", file=sys.stderr)
        return 1
    for name in passed:
        print(f"PASS {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
