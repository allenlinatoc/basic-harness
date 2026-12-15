# Release 0.3.0 adoption proposal

Release manifest SHA-256 is `731a1c2ff1623b86d35637a276a2d8a789901d8f1402ff1c531fe3463705f8f1`. The [review snapshot](review-snapshot.json) has SHA-256 `0d96392e0d3b1b3807004dca84a3acd76b4337dc9faf10806e17c50079e11fd9`.

This proposal can be adopted directly from the current live harness. It includes the roles, instructions, skills and templates in `0.2.0`, and moves the existing `verify-change` skill into `.agents/skills/.custom/`. The [release changelog](../../dist/0.3.0/CHANGELOG.md) records the changes since `0.2.0`.

The snapshot includes the new skill path, skill lock and the removal of `.agents/skills/verify-change/SKILL.md`. Its `AGENTS.md` merge updates the verification skill reference to the new path. The other two merged files retain the existing project workflow and replace the outdated instruction index. The current client wrappers and root contributor README are retained.

Before applying approved paths, verify the snapshot against the live files and release, record the user's selected paths and snapshot digest, then follow the application and recovery procedure in the root README. Apply the skill, its updated instruction reference, the removal and the lock as a coherent set. Review the complete harness and skill lock afterward. Multi-file rollback and concurrent edits from other programs remain limitations.
