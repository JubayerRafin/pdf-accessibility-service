# 1. One repository for web, engine and evaluation

Date: 2026-12-20 · Status: accepted

**Context.** The checker and the engine share rules (the same veraPDF rule IDs, the same wording limits) and
the evaluation compares them. **Decision.** One repository: `apps/web` (pnpm workspace), `engine/` (uv),
`eval/`, `docs/`, `reference/`. **Consequences.** One CI run checks everything; each part keeps its own tool chain.
