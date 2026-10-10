---
name: lavish
description: Turn complex or visual agent responses into rich, reviewable HTML artifacts (HTML files) the user can annotate and send feedback on, using the lavish-axi CLI. Use when about to give a plan, comparison, diagram, table, code diff, report, or anything easier to grasp visually than as prose.
license: MIT
metadata:
  author: Kun Chen (kunchenguid)
  argument-hint: <what the artifact should show>
  hermes-tags: html, review, artifacts, visualization
  hermes-category: productivity
---

# Lavish Editor

Lavish Editor opens agent-generated HTML in the browser so a human can annotate it and send feedback back to the agent.
Reach for it when a plan, comparison, diagram, table, code view, report, prototype, or review loop will be clearer as a page than as prose.

## Current guidance lives in the CLI

CLI guidance can change. Discover current commands and design/playbooks from the CLI; the repository constraints below remain authoritative:

- `npx -y lavish-axi --help` for commands and the review-loop workflow
- `npx -y lavish-axi reply --help` to post an agent reply and exit once the server accepts it, when you are not about to long-poll
- `npx -y lavish-axi design` for design-direction priority and current snippets
- `npx -y lavish-axi playbook <id>` for focused artifact guidance (`npx -y lavish-axi playbook` lists ids)

You do not need lavish-axi installed globally - invoke it with `npx -y lavish-axi <html-file>`.
If lavish-axi output shows a follow-up command starting with `lavish-axi`, run it as `npx -y lavish-axi ...` instead.

## Repository adaptation

Installed from [kunchenguid/lavish-axi](https://github.com/kunchenguid/lavish-axi/tree/8039751b60f5e3aadaf5fc0ee90864d6e667d70a/skills/lavish)
at SHA `8039751b60f5e3aadaf5fc0ee90864d6e667d70a` using Codex skill-installer
with `--dest <issue-worktree>/.agents/skills`. Original author: Kun Chen.
Exact upstream MIT attribution is retained in [LICENSE](LICENSE).
[PROVENANCE.md](PROVENANCE.md) records the installation and adaptation.

- Read [agent-flow](../agent-flow/SKILL.md) before tracked changes. Feedback
  never bypasses issue scope, worktree isolation, tests or independent review.
- Follow [the integration contract](../../../wiki/tools/lavish/SPEC.md).
  Durable HTML belongs in `wiki/presentations/` and its index. Temporary HTML,
  copied runtime pages, assets, exports and state belong in `workdir/`,
  overriding upstream's `.lavish/` default. Set `LAVISH_AXI_STATE_DIR` to an
  absolute directory under `workdir/` before runtime commands. Do not change
  global shell profiles.
- On Windows use `npx.cmd`. Read `--help`, `design` and each applicable
  `playbook` before authoring. Match existing project presentations before
  choosing the CDN fallback. Preserve standalone rendering.
- For phone access use automatic Tailscale binding and `--no-open`. Return
  the generated URL privately after checking its response. Do not use `share`,
  public ingress or tracked private hostnames/IPs. Firstmate owns the retained
  runtime from verified integrated `main`.
- A server is not a feedback listener. Start `poll` only for a requested active
  review loop; it consumes feedback and has an exclusive listener. Keep it
  attached to the agent or a verified completion-aware callback. Never claim
  unattended monitoring.

## Request

$ARGUMENTS

If the request above is non-empty, the user invoked `/lavish` explicitly - fetch the current CLI guidance, then build that artifact as an HTML file.
If it is empty, infer what to visualize from the conversation.
