# Lavish integration and private phone access

Lavish serves portable HTML with annotation and feedback controls to the
owner's phone over a private tailnet. The
[lavish skill](../../../.agents/skills/lavish/SKILL.md) owns the procedure and
upstream provenance; [agent-flow](../../../.agents/skills/agent-flow/SKILL.md)
owns tracked changes. The [n2l explorer](../../presentations/n2l-explorer.html)
is a navigation surface, not a live status service; source owners stay
authoritative. The integration changes no RTL, tools or board behavior.

## Requirements

| Area | Rule |
| --- | --- |
| Files | Durable HTML in `wiki/presentations/` with an index entry; copies, assets, exports, logs, attachments and session state under `workdir/`. No framework, analytics or custom launcher. Private URLs and host details never enter tracked files. |
| Access | Node.js/npm (`npx.cmd` on Windows), Tailscale on server and phone on the same authorized tailnet, MagicDNS, tailnet policy allowing the port. Lavish is unauthenticated HTTP: trusted tailnet devices only. No public sharing, Funnel, public reverse proxy, firewall relaxation, or all-interfaces binding. Never invoke `share` (publishes publicly to a third party). |
| Version | Discover with `npx.cmd -y lavish-axi --help`, `--version`, `design`, the relevant `playbook <id>` (the explorer uses `explanation`, `diagram`), `open --help`, `poll --help`. Pinned release **0.1.84** (discovered 2026-10-08); rediscover and verify before changing. |
| Page | The UART presentation's dark palette, cards, system typography and focus treatment; no CDN. Navigation anchors carry `data-lavish-action` so taps bypass annotation interception; native `summary` controls need nothing in 0.1.84. External HTTPS anchors use `target="_blank"` and `rel="noopener noreferrer"` (GitHub rejects framed navigation); internal anchors stay in the artifact. Works without JavaScript. |

## Retained session

The firstmate starts it from integrated, verified `main`, in PowerShell:

```powershell
New-Item -ItemType Directory -Force workdir/lavish/state | Out-Null
Copy-Item wiki/presentations/n2l-explorer.html workdir/lavish/n2l-explorer.html
$env:LAVISH_AXI_STATE_DIR = Join-Path (Get-Location).Path 'workdir/lavish/state'
$env:LAVISH_AXI_IDLE_TIMEOUT_MS = 'off'
npx.cmd -y lavish-axi@0.1.84 workdir/lavish/n2l-explorer.html --no-open
```

| Behavior (0.1.84) | Rule |
| --- | --- |
| State | `state.json`, `server.log`, session assets under the state directory; reuse the same directory and HTML path; never the home default or a global profile. Another server on the port: a distinct `LAVISH_AXI_PORT`; never take over unrelated state. |
| Binding | With `LAVISH_AXI_HOST` unset, binds loopback and the detected Tailscale IPv4 and returns a MagicDNS link; setting it disables Tailscale binding. `--no-open` skips the desktop browser only. |
| Lifetime | A background server outlives the command while the host stays awake. Default idle timeout 30 minutes with nothing connected; `LAVISH_AXI_IDLE_TIMEOUT_MS=off` (task shell only) disables it but the server may still stop after the last session ends: not permanent hosting. `--reopen` of a user-ended session needs explicit authority. |
| Handoff | Record the URL privately; `Invoke-WebRequest <url>` must return 200 before giving it to the owner. That proves reachability, not phone rendering, which is reported only when observed. If unreachable, check tailnet/MagicDNS/firewall; never substitute public hosting. GitHub links may need the owner's login. |

## Feedback and shutdown

A running page accepts annotations without implying a listener; no poll is
started just for a phone link. For a requested loop:

```powershell
npx.cmd -y lavish-axi@0.1.84 poll workdir/lavish/n2l-explorer.html --owner issue-380
```

`poll` waits for sent feedback and consumes it. It is exclusive (a second
listener fails `LISTENER_ACTIVE`; `--takeover` never against unrelated work)
and stays attached to the active agent turn or a verified completion-aware
supervisor; never promise unattended monitoring. Read the whole response:
layout issues arrive only when sent, fatal `artifact_failures` may arrive
unprompted. A browser disconnect leaves a resumable session; `Send & End`
ends it and delivers final feedback once. To hand back without waiting, run
`reply <html-file> --agent-reply <message>` and verify exit 0. `end
<html-file>` ends this session; `stop` only when every session in the state
directory may stop.

## Verification

Skill front matter, exact upstream license, Markdown paths and anchors, HTML
links and the anchor rules above (issue-local validator); standalone phone
and desktop rendering, focus, tap targets, overflow. Snapshot claims name a
date and immutable ref; `main` links are navigation, not snapshot proof.
Scoped `level0` regression on the review commit; runtime URL verification is
the firstmate's post-merge gate. No physical action.
