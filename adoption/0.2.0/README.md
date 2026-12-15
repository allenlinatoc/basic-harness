# Release 0.2.0 adoption proposal

Release manifest SHA-256 is `d34337f71eb7a19873e6ae95f9bd13102b9cc51b89aff3837fc8f1f0c6762e46`. The [review snapshot](review-snapshot.json) has SHA-256 `771a7fc10089c1a8c7210abe6d63e63cb5d770fa6c56cbd2f882932838b65f49`.

This proposal can be adopted directly from the current live harness. It includes all eligible changes in `0.1.0` and the expanded roles, templates, business-analysis and solution-architecture skills in `0.2.0`. See the [release changelog](../../dist/0.2.0/CHANGELOG.md) for the differences from `0.1.0`.

The snapshot proposes adding the four roles, three new instruction files, two custom skills, skill lock and five templates. It proposes copying the release verification skill so its bytes match the lock. The three proposed merges in this directory retain the existing root `AGENTS.md` and project workflow while replacing the outdated instruction index. The current client wrappers and root contributor README are retained.

Before applying approved paths, verify the snapshot against the current live files and the release, record the user's selected paths and exact snapshot digest, then use the per-path application and recovery procedure in the root README. Review the complete installed harness and skill lock after application. Multi-file rollback and concurrent edits from other programs remain limitations.
