# Lavish integration and private phone access

## Purpose and ownership

Lavish serves portable HTML with annotation and feedback controls. The
[local skill](../../../.agents/skills/lavish/SKILL.md) retains upstream provenance;
[agent-flow](../../../.agents/skills/agent-flow/SKILL.md) owns tracked changes.
The initial [n2l explorer](../../presentations/n2l-explorer.html) is a navigation
surface, not a live status service. Source owners remain authoritative.
This integration changes no RTL, tools or board behavior.

Durable HTML lives in `wiki/presentations/` with an index entry. Generated
copies, assets, exports, logs, attachments and session state live below
`workdir/`. No package framework, analytics pipeline or custom launcher is
required. Private runtime URLs and host details must not enter tracked files.

## Dependencies and discovery

Use Node.js/npm (`npx.cmd` on Windows), running Tailscale on the server and
phone, the same authorized tailnet, MagicDNS and tailnet policy allowing the
server port. Lavish is unauthenticated HTTP: restrict access to trusted
tailnet devices. Public sharing, Funnel, public reverse proxies and firewall
relaxation are outside this contract.

Before authoring, run `npx.cmd -y lavish-axi --help`, `--version`, `design`
and each relevant `playbook <id>` (the explorer uses `explanation` and
`diagram`). Read `open --help` and `poll --help` before their workflows.
Discovery on 2026-10-08 reported **0.1.84**. Examples pin that inspected
release; rediscover and verify behavior before changing versions. The page
uses the existing UART presentation's dark palette, cards, system typography
and focus treatment, with no CDN dependencies.

Navigation anchors carry `data-lavish-action` so taps bypass the SDK's
annotation interception. Native disclosure `summary` controls are already
interactive in 0.1.84 and need no extra attribute. This follows inspection of
the CLI `playbook input` and packaged SDK click classification; it does not
require a feedback listener or page JavaScript.

External HTTPS anchors use `target="_blank"` and `rel="noopener noreferrer"`
to open outside Lavish's artifact iframe. GitHub rejects framed navigation;
`data-lavish-action` alone does not change the browsing context. Internal
section and skip anchors have no external target and stay in the artifact.
The issue-local validator checks both rules for every anchor.

## Retained session from integrated main

Firstmate starts the retained session after reviewed content is integrated
and verified on `main`. From that checkout, in PowerShell:

```powershell
New-Item -ItemType Directory -Force workdir/lavish/state | Out-Null
Copy-Item wiki/presentations/n2l-explorer.html workdir/lavish/n2l-explorer.html
$env:LAVISH_AXI_STATE_DIR = Join-Path (Get-Location).Path 'workdir/lavish/state'
$env:LAVISH_AXI_IDLE_TIMEOUT_MS = 'off'
npx.cmd -y lavish-axi@0.1.84 workdir/lavish/n2l-explorer.html --no-open
```

Use the same state directory and HTML path for subsequent commands. State
includes `state.json`, `server.log` and session assets below the state directory.
Do not use the default home directory or change a global profile. If another
server owns the default port, use a distinct `LAVISH_AXI_PORT`; preserve
existing sessions and never take over unrelated state.

Version 0.1.84 detects Tailscale automatically, binds loopback and the detected
Tailscale IPv4 address when `LAVISH_AXI_HOST` is unset, and prefers MagicDNS
for the returned link. Explicit `LAVISH_AXI_HOST` disables automatic Tailscale
binding; inspect task-local overrides for a loopback-only URL. Do not use
an all-interfaces binding. `--no-open` creates/resumes the session without
opening a desktop browser; it does not disable phone access.

Record the actual URL privately. Check it with `Invoke-WebRequest <returned-url>`
and confirm status 200 before handing it to the owner. Open the same URL on
the phone with Tailscale connected. Check tailnet/MagicDNS/firewall policy if
unreachable; do not substitute public hosting. A host HTTP response proves
server reachability, not phone rendering. Report phone rendering only when
observed. GitHub links may require the owner's GitHub login.

The CLI creates a background server; the initial command returning does not
end it. The host must stay awake with Tailscale and the server running. The
default idle timeout is 30 minutes with no browser or poll connected.
`LAVISH_AXI_IDLE_TIMEOUT_MS=off` disables that idle shutdown for the retained
phone page while the host remains awake; it creates no feedback listener.
Set it only in the task's shell, never a global profile. The server can still
stop after the last session ends with nothing connected; a retained session
is not permanent hosting. Inspect CLI session state before reopening.
User-ended sessions require explicit authority for `--reopen`.

## Feedback and shutdown

A running page accepts annotations but does not imply an agent is listening.
No poll is started merely to provide a phone link. For a requested active loop:

```powershell
npx.cmd -y lavish-axi@0.1.84 poll workdir/lavish/n2l-explorer.html --owner issue-380
```

`poll` waits for sent feedback and consumes its delivery. It is exclusive:
a second listener fails with `LISTENER_ACTIVE`; `--takeover` replaces the
other listener and must not be used against unrelated work. Keep it attached
to the active agent turn or a verified completion-aware supervisor. Never
promise unattended monitoring from a detached terminal. Read the entire response.
Layout issues arrive only when the user sends them; fatal `artifact_failures`
can arrive without user action. Browser disconnection leaves a resumable
session; do not reopen or end it uninvited. `Send & End` ends the session and
delivers final feedback once. When handing back a result without another wait,
use `reply <html-file> --agent-reply <message>` and verify exit 0; an open
server or pane is not a reply receipt.

Use `end workdir/lavish/n2l-explorer.html` to end this session. Use `stop` only
when every session in this state directory may be stopped. Preserve needed
evidence before removing a worktree; firstmate owns post-merge cleanup.
Never invoke `share`: upstream publishes to a third-party service and is
public by default, even when a page contains only GitHub links.

## Verification

Check skill front matter, exact upstream license, Markdown paths/anchors and
HTML links. Check standalone phone and desktop rendering, focus, tap targets
and overflow; navigation works without JavaScript. Snapshot claims name a date
and immutable source ref; main links are current navigation, never snapshot
proof or measured/live state. Run scoped `level0` regression on the review
commit and record evidence in the draft PR. Runtime URL verification is
firstmate's post-merge gate; no physical action is needed.
