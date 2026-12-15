# Basic AI harness

A small, language-independent starting point for project instructions and reusable coding-agent workflows.

For a new project, use the copy-ready scaffold in `dist/<version>/harness/` and follow its README. For an existing project, use `dist/0.5.0/basic-harness.zip` and the [adoption guide](tools/consumer-guide.md). The release's `manifest.json` records the package archive and manifest SHA-256 values. Establish their provenance before executing the archive.

## Developing the starter

The editable starter lives in `src/`. Published, copy-ready releases live in `dist/<version>/harness/`, accompanied by their manifest and changelog. `AGENTS.md` and `.agents/` at the repository root govern work on this repository. See [the migration inventory](HARNESS-MIGRATION.md) for how the starter was derived.

With Python 3.11 or newer, run `python tools/harness_release.py validate` to validate the starter and `python -m unittest discover -s tools -p "test_*.py" -v` to exercise the release tooling. Run `python tools/harness_release.py publish 1.0.0 --notes "Explain the changes, reason and migration impact" --user-facing-session` in a user-facing session to publish a new version. Use the next version for subsequent releases. Run `python tools/harness_release.py pending` to recover pending reviews or `python tools/harness_release.py preview 1.0.0` to review a specific version against the live files. The output includes the manifest digest, changelog and file-level preview. Record an actual decision with `record-decision <version> <manifest-sha256> <approved|deferred|declined> [approved-path ...]`. For approval, provide `--snapshot <file> --snapshot-sha256 <digest>` and list the reviewed release paths explicitly. Recording a decision does not apply files.

The `publish` command accepts `--consumer-package` to include `basic-harness.zip` alongside the scaffold. The release manifest records the package archive and package manifest SHA-256 values. Windows fixture checks passed for 0.5.0. Active coding-agent behavior and Linux promotion remain unverified.

Each release requires a separate user decision before it is incorporated into this repository's active harness. Report additions, removals, changes and collisions, prepare any necessary merges, and ask the user to approve all, select changes, defer or decline for that release and digest. Keep the release pending when the decision or notification is unavailable. A release does not itself update the live harness. Publication and adoption automation are still under development.

When the user adopts a later proposal that supersedes earlier pending proposals, `supersede-older <version> <manifest-sha256>` records that relationship after the replacement's approved paths are all applied. Earlier release history stays available, and superseded notices no longer appear in the pending queue.

After an approved, reviewed change is applied, `record-applied <version> <manifest-sha256> <path> <installed-sha256>` records the verified installed hash and the upstream baseline for later previews. For an approved upstream removal, use `removed` in place of the installed hash. Verify the reviewed proposal and current file before applying changes. The command records an application that has already happened and does not perform a merge or establish approval.

`apply-approved <version> <manifest-sha256> <path>` applies one path recorded in an approved snapshot. It rejects a stale live file or changed candidate, keeps a pre-change recovery record in `.release-recovery/<version>/`, and records the installed baseline. Retry the same command if application completed but the ledger update was interrupted. The command-line tool serializes its own commands with `.release-command.lock`. Editors and other programs do not participate in that lock, so avoid concurrent edits during application. Review the complete approved set and verify the harness after all selected paths are applied. Multi-file transactions and automatic rollback are not implemented.

`apply-approved-set <version> <manifest-sha256>` preflights every approved path, applies the selected set with the skill lock last, and can be retried after an interruption. It records each path as it completes. A failure may leave a partial set applied, so retry or review the saved recovery records before continuing.

`restore-applied <version> <manifest-sha256> <path>` restores one recorded path from its saved original and restores its prior adoption baseline. `restore-applied-set <version> <manifest-sha256>` preflights and restores all currently applied paths for the release, with the skill lock last. Both reject later local changes and newer baselines. Set restoration is resumable rather than atomic. Verify the affected harness after restoring paths and avoid concurrent editors.

To bind a review to the proposed contents and current files, create a snapshot with `snapshot <version> <output.json> <path>...`. Add `--merged <path>` for each selected file whose reviewed merge is stored at `adoption/<version>/<path>`. The output is create-only. Record its printed SHA-256, share the snapshot with the user, and run `verify-snapshot <output.json>` immediately before applying the approved changes. A snapshot check identifies changed files; approval and application are separate steps.

## Layout

- `AGENTS.md` contains shared repository instructions and a place for project commands.
- `.agents/skills/` contains the canonical Agent Skills. `verify-change` is a starter workflow.
- A `.claude/` directory symlink may be configured when a client requires that skill discovery path.
- `CLAUDE.md` and `GEMINI.md` import the shared instructions for their respective clients.

The harness consists of instructions and skills consumed by a coding agent. Install and configure the coding clients and models you want to use separately.

## Adopt it for a project

1. Update `AGENTS.md` with the project purpose, important paths, setup, and actual build, test, and lint commands. Add directory-specific `AGENTS.md` files when needed.
2. Add narrowly scoped workflows under `.agents/skills/<skill-name>/SKILL.md`. Each skill needs YAML frontmatter with `name` and `description`. Add scripts, references, or assets inside its folder only when useful.
3. Configure your clients and verify both instruction and skill discovery in a new session. Client versions, settings, and cloud environments can affect discovery and precedence.
4. Run the checks relevant to your project in its normal development workflow and CI.

## Client compatibility

Codex, Gemini CLI, OpenCode, Cursor's Agents Window, and GitHub Copilot CLI and cloud agent document `.agents/skills/` discovery. Other surfaces may use different paths. Claude Code documents `.claude/skills/` for project skills. An optional `.claude` symlink can expose `.agents/skills/` at that path. Writes through either path affect the same files, including any client-specific settings. Check for duplicate skill names in clients that scan both locations.

On Windows, creating directory symlinks requires Developer Mode or suitable privileges. Git checkouts also need symlink support enabled, such as `core.symlinks=true`, for the link to remain usable. Verify the link after copying or cloning the starter.

Claude Code loads the root `CLAUDE.md` import. Gemini CLI loads the root `GEMINI.md` import by default. For Aider, use `aider --read AGENTS.md`. Other clients can read `AGENTS.md` directly or include it through their own configuration. Nested instruction discovery varies by client, so verify it when using a monorepo.

Skills are selected when relevant or invoked by the user. Put rules that apply to every task in `AGENTS.md`, and enforce required checks through your project's tooling and CI. Review skill scripts and MCP server configuration before enabling them, and keep credentials out of shared files.

See the [Agent Skills specification](https://agentskills.io/specification), [Codex instructions](https://developers.openai.com/codex/guides/agents-md), [Claude Code instructions](https://code.claude.com/docs/en/memory), and [Gemini CLI instructions](https://geminicli.com/docs/cli/gemini-md/).
