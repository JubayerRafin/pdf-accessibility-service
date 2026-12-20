# 5. Claude only makes judgment calls, through one wrapper

Date: 2026-12-20 · Status: accepted

**Decision.** `JudgmentClient` (official `anthropic` SDK): model per step from settings, default
`claude-opus-5-5`; structured output with a JSON schema and a second Pydantic validation; PDF text wrapped in a
`<document>` block and declared as data; server-side refusal fallbacks on by default
(`server-side-fallback-2026-07-01`, `fallbacks: "default"`); refusals and cut-off output raise errors; one log
line per call with tokens, cost and time per page. **Consequences.** Tests run with a fake client and no key.
No judgment step is live in phase 1.
