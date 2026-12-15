# Harness migration inventory

This inventory records the transfer of Motion's harness into the project-neutral starter. The reference is read-only. The Basic Harness root remains the live project harness until a release is approved for adoption.

[The file-level reference inventory](HARNESS-REFERENCE-INVENTORY.md) records the decision and target for each inventoried artifact, including supporting files and the reference role-config symlink.

| Source | Decision | Destination and reason |
| --- | --- | --- |
| Basic `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` | Generalize | `src/` entry points preserve direct `.agents/` use and shared client instructions. The live `AGENTS.md` retains this repository's purpose, project commands and working rules. |
| Basic `.agents/instructions/project-workflow.md` | Generalize | `src/.agents/instructions/project-workflow.md` retains planning, full-plan execution, skill review and lock maintenance. The live file remains an overlay and must be merged carefully. |
| Basic `.agents/skills/verify-change/SKILL.md` | Keep | `src/.agents/skills/.custom/verify-change/SKILL.md` preserves the existing verification workflow, follows the project-authored skill convention and is recorded in the skill lock. |
| Motion `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.agents/instructions/README.md` | Generalize | `src/AGENTS.md`, client entry points and instruction index use portable, shared instructions. |
| Motion `.agents/instructions/project-workflow.md` | Generalize | The starter preserves planning, skill management, and evidence principles without product-specific approval rules or build steps. |
| Motion `.agents/instructions/artifact-storage.md` and `.agents/spec/design/README.md` | Generalize | The starter provides draft and publication paths and index maintenance. Existing product decisions and designs are excluded. |
| Motion `.agents/instructions/agent-routing.md`, `business-analyst-skills.md`, `solution-architect-skills.md` | Generalize | `src/.agents/instructions/agent-routing.md` and generic role definitions provide portable responsibilities and direct-read fallback. |
| Motion `.agents/instructions/code-navigation.md` | Generalize | `src/.agents/instructions/code-navigation.md` supports indexed tools and direct reads according to host availability. |
| Motion `.agents/agents/business-analyst.toml`, `solution-architect.toml`, `qa-engineer.toml` | Generalize | Generic roles under `src/.agents/agents/` retain requirements, design and verification duties. |
| Motion `.agents/agents/flutter-rust-developer.toml`, `flutter-ui-designer.toml` | Generalize | The generic developer role covers implementation. Stack-specific development and UI duties are chosen by the adopter. |
| Motion `.agents/skills/.custom/motion-business-analysis`, `motion-solution-architecture` | Generalize | Requirements, prioritization, evidence and handoff principles are incorporated into generic roles, templates and project-authored skills in `src/.agents/skills/.custom/`. The two starter skills contain instructions only and no executable scripts. Their local links and hashes are validated. Project-specific references and tool configurations are excluded. |
| Motion `.agents/skills/.custom/file-checksums`, `codex-role-config`, `web-caching` | Exclude | These workflows and executable helpers are not prerequisites for the portable starter. Skill integrity is recorded with SHA-256 and validated by project release tooling. |
| Motion `.agents/skills/.custom/motion-*` remaining skills, `quillbase-windows-sandbox` | Exclude | The remaining skills and support files encode its product, stack, platform, delivery or security assumptions. |
| Motion imported `architecture-designer`, `rust-engineer`, Dart and Flutter skills | Exclude | Third-party and stack-specific skill bundles are not needed for the baseline. |
| Motion `.agents/skills.lock.json` | Generalize | `src/.agents/skills.lock.json` records the reviewed starter skill and deterministic hashes. Source pins and notices are required for future imports. |
| Motion `.agents/instructions/branding.md`, `dart-n-flutter.instructions.md` | Exclude | Branding and stack rules are product-specific. |
| Motion `.agents/spec/`, `.agents/plans/`, `.agents/docs/` | Generalize | `src/.agents/templates/` provides blank requirements, architecture, design, decision and plan formats. Reference product facts, assets, plans and evidence are excluded. |
| Motion `.agents/config.toml`, `.agents/hooks.json`, `ai_tools/agent-harness/` | Exclude | Machine-specific registrations, hooks and helper implementations are optional host integrations. The starter supports direct reads. |
| Motion `.agents/.local/`, `.agents/.webcache/` | Exclude | Local drafts, caches, SDKs and execution evidence are not distributable starter content. |

Release-managed candidates are the starter payload paths. The Basic Harness root README, release tooling, active plans and project-specific workflow are local overlays. Existing file collisions require a reviewed merge. Local files absent from the starter are preserved.

## 2026-12-14 custom skill integration

The earlier exclusion of file-checksums, codex-role-config and web-caching is superseded for the next starter release. The project-authored Motion skills are transferred with project-neutral role and checksum guidance and a corrected seven-day cache lookup. Their PowerShell helpers remain optional.
