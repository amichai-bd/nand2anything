---
name: needme
description: Identify whether human input or action can unblock the current task and ask focused selectable questions. Use when the user asks whether they are needed, offers help, or another skill finds a genuine human dependency; not for routine agent-resolvable failures.
---

# Need me

## Find an actual human dependency

Inspect the current task, evidence, existing decisions and approvals before asking. Distinguish these cases:

- Agent-owned work: ordinary debugging, failed tests, review findings, merge conflicts, evidence collection, and already-authorized implementation. Resolve these without handing them back to the human.
- Human-owned dependencies: a material product choice, unavailable access, physical setup or action, release of a resource the human is using, missing context that cannot be recovered, or authority outside the agreed scope.

Do not manufacture blockers, ask the same answered question again, or seek permission for routine work already authorized. Never request credentials or secrets in chat; ask for secure access setup instead.

If no human dependency exists, say: "Nothing needed from you; I’m continuing with <specific next action>." Continue the authorized work rather than opening an unnecessary question.

## Ask with sufficient detail and minimal typing

For each genuine dependency state what is blocked, exactly what the human can do, what it unlocks, and any important risk or consequence. Identify the recommendation and why; distinguish preferences from permissions.

Use an available interactive question harness, normally one to three questions per batch and two to four concise choices each, always obeying the actual tool schema. Make each question self-contained. Put the recommended option first; use descriptions to explain tradeoffs rather than long labels.

- Mutually exclusive decisions: select-one choices.
- Independent decisions: genuine multi-select if supported; otherwise separate yes/no questions or a small set of clearly described bundles.
- An indispensable fact with no known options: a short free-text question is appropriate. Do not fabricate choices just to avoid typing.
- An unavailable or unsuitable harness: briefly explain and provide numbered alternatives in the response.

Check tools' current availability and restrictions. A plan-only tool must not be used outside its mode. A question tool that forbids permission requests must not be used to obtain approval; use the allowed approval mechanism or ask explicitly in the final response instead. Never pretend to have opened a question or enabled multi-select.

For asynchronous questions, do not treat a preselected option or silence as submission. Pause only the dependent action and continue safe, independent, authorized work. If nothing can proceed, report the precise blocker without repeatedly prompting.

## Follow through

Apply the answer to its stated scope, preserving safety and repository acceptance rules. Confirm the resulting decision briefly, then resume work. For physical or destructive actions, ensure the answer covers the exact action and consequences; broad urgency does not supply missing authority.

When used by another skill, return the actual dependency and submitted decision, or "no human input needed"; do not expand into an unrelated status report.
