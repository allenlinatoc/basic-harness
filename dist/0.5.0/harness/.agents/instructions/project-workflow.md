# Project workflow

Read relevant instructions, existing work and project baselines. Treat missing baselines as unavailable and distinguish confirmed requirements from proposals. Preserve the user's changes and apply the project's documented checks.

## AI plans

When asked to plan before implementation, save a Markdown plan in `.agents/plans/` and honor any instruction to wait. Include objectives and closure criteria. Mark AI-friendly plans `<!-- AI-FRIENDLY PLAN -->`. For a multi-step plan, place its sub-plans in their own directory with an overarching `README-<unique-id>.md`. Read the overarching plan and relevant handoffs before executing a sub-plan. Record a handoff when needed. Verify completed work against its authorized scope and report results and limitations.

## Skills

Place project-authored skills in `.agents/skills/.custom/` and other installed skills in `.agents/skills/`. Inspect all skill instructions, references, scripts and assets for unsafe behavior before integration or update. Check source provenance and redistribution terms. Record source and revision for imported skills, preserve required notices, and update `.agents/skills.lock.json` after reviewed skill changes. Investigate unexplained integrity changes before refreshing hashes. If these instructions cause a recursive loop, stop and inform the user.
