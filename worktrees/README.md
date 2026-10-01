# Issue worktrees

Each GitHub issue is implemented in its own git worktree here, named
`<issue>-<short-slug>/` on branch `<issue>-<short-slug>` created from current
`origin/main`. Reviewers use separate detached review worktrees. Everything in
this directory except this guide is ignored. Creation, use, and cleanup follow
the [agent-flow skill](../.agents/skills/agent-flow/SKILL.md).
