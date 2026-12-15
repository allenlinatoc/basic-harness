# Consumer package source inventory

This inventory records the initial mapping for the existing-project package. Component boundaries and paths remain subject to implementation and discovery verification.

| Source under `src/` | Planned treatment |
| --- | --- |
| `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `README.md` | Scaffold entry points. The package needs its own adoption guide. |
| `.agents/instructions/README.md` | Scaffold instruction index. Create a separate package entry point that respects selected components. |
| `.agents/instructions/project-workflow.md`, `artifact-storage.md`, `agent-routing.md`, `code-navigation.md` | Selectable guidance. Adapt root-relative paths and mandatory language to the receiving project's policy and component selection. |
| `.agents/agents/*.toml` | Selectable role guidance. Direct-read first, with registration as a separate opt-in integration. Preserve host delegation rules. |
| `.agents/skills/.custom/verify-change/` | Selectable verification workflow. Use the receiving project's commands and policy. |
| `.agents/skills/.custom/business-analysis/`, `.agents/skills/.custom/solution-architecture/` | Selectable workflows. Declare dependencies on the referenced role and other required resources or adapt the links. |
| `.agents/skills/.custom/codex-role-config/` | Selectable workflow. Review its canonical paths and external documentation references for receiving projects. |
| `.agents/skills/.custom/file-checksums/` | Selectable workflow and optional PowerShell helper. Distinguish the receiving project's skill lock from the package lock. |
| `.agents/skills/.custom/web-caching/` | Selectable workflow and optional PowerShell helpers. Respect the receiving project's cache location and policies. |
| `.agents/skills.lock.json` | Derive a separate package lock from final packaged bytes. Preserve source provenance. |
| `.agents/templates/*.md` | Selectable reference templates. Project-owned specifications and approval rules govern their use. |

Package files must use a layout verified against client discovery. Check relative links and helper paths after adaptation. The installed manifest must enumerate the actual packaged files and component dependencies.
