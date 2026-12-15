# Project harness starter

For a new project, copy this directory's contents, including `.agents/`, to the project root. Describe the project and its actual commands in `AGENTS.md`. Review the instructions, roles, templates, and skills for your project. Fill in baselines only when supported by project decisions and evidence.

Configure each coding client separately. Confirm instruction and skill discovery in a fresh session. If the host does not discover `.agents/skills/` or `.agents/skills/.custom/`, read the relevant `SKILL.md` directly. If named roles are unavailable, read the applicable role TOML and apply its instructions subject to host rules. Client adapters and symlinks are optional and host-dependent.

Use `.agents/.local/` for local drafts and temporary files and add it to the project's ignore rules. Keep credentials and machine-specific configuration outside shared artifacts.
