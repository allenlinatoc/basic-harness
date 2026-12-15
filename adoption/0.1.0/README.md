# Release 0.1.0 adoption proposal

Manifest SHA-256 `38a93c39f94a42249dcbc82abd183c9e6bd72d00904bb319f2a35cbd303c409c`.

The [review snapshot](review-snapshot.json) records the selected paths and their existing and proposed hashes. Its SHA-256 is `15890c252ffd8df4faa758e37526755405c0e9fcb15f15c7e104de4a4fcf1367`. The proposal uses the three merged files in this directory and release files for the other selected paths. Check it with `python tools/harness_release.py verify-snapshot adoption/0.1.0/review-snapshot.json` immediately before applying approved changes.

Add the four roles, three new instruction files, skill lock and five templates from the release. Keep the existing verification skill and client wrappers. Preserve this repository's root README. Replace the live instruction index with the accompanying proposed index. Retain the existing project workflow and add the release review instructions described below. Retain `AGENTS.md` and add pointers to the role, skill, plan, source and release locations.

Before applying any approved changes, compare the current live files to their reviewed contents and confirm the release digest. Preserve intervening user changes. Validate the installed skill against the release lock and inspect the final instruction chain. The live `verify-change` file has different byte formatting from the release copy, so adopting the release's equivalent copy and lock must be reviewed together.

Add the following to the live project workflow:

> For every published release, use `tools/harness_release.py preview <version>` to show the changes, manifest digest and affected live files. Present a concrete merge and ask the user to adopt all eligible changes, select changes, defer or decline. Record the decision and adopted paths for that release. Keep project-specific instructions and user changes, and confirm the reviewed live files have not changed before applying the approved proposal. Feed portable improvements back into `src/` and publish them through the same review cycle.

The current tooling records pending release reviews, release-specific decisions with approved paths, and applied-path baselines. It can apply one approved path at a time with a saved pre-change recovery record. Multi-file transactions and automatic rollback are still in development.
