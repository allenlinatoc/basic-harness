"""Exercise publication with isolated copies of the starter."""

import contextlib
import base64
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import shutil

import harness_release as release


def restore_review_fixture(root, snapshot):
    """Reconstruct the reviewed pre-adoption files inside an isolated fixture."""
    for item in snapshot["entries"]:
        target = root / item["path"]
        if item["beforeSha256"] is None:
            if target.is_file():
                target.unlink()
            continue
        if target.is_file() and release.digest(target.read_bytes()) == item["beforeSha256"]:
            continue
        journal = release.ROOT / ".release-recovery/0.3.0" / (release.digest(item["path"].encode("utf-8")) + ".json")
        if not journal.is_file():
            raise ValueError(f"Reviewed fixture original is unavailable: {item['path']}")
        saved = json.loads(journal.read_text(encoding="utf-8"))
        original = base64.b64decode(saved["beforeBase64"], validate=True)
        if release.digest(original) != item["beforeSha256"]:
            raise ValueError(f"Reviewed fixture original does not match: {item['path']}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(original)


class ReleaseTests(unittest.TestCase):
    def test_superseding_requires_completed_approval_and_preserves_history(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(release.SOURCE, source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json"):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("1.0.0", "First release")
                    release.publish("1.0.1", "Replacement release")
                manifest_hash = release.digest((root / "dist/1.0.1/manifest.json").read_bytes())
                with self.assertRaisesRegex(ValueError, "approved and fully applied"):
                    release.supersede_older("1.0.1", manifest_hash)
                snapshot = root / "review.json"
                snapshot_hash = release.create_snapshot("1.0.1", ["AGENTS.md"], [], snapshot)
                release.record_decision("1.0.1", manifest_hash, "approved", ["AGENTS.md"], snapshot, snapshot_hash)
                with self.assertRaisesRegex(ValueError, "approved and fully applied"):
                    release.supersede_older("1.0.1", manifest_hash)
                release.apply_approved_set("1.0.1", manifest_hash)
                release.supersede_older("1.0.1", manifest_hash)
                older = release.reconcile()["releases"]["1.0.0"]
                self.assertEqual(older["decision"], "superseded")
                self.assertEqual(older["supersededBy"], "1.0.1")
                self.assertEqual(older["decisionHistory"][-1]["replacement"], "1.0.1")

    def test_approved_set_restoration_resumes_after_interruption(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(release.SOURCE, source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json"):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("1.0.0", "Initial release")
                manifest_hash = release.digest((root / "dist/1.0.0/manifest.json").read_bytes())
                paths = ["AGENTS.md", "GEMINI.md"]
                snapshot = root / "review.json"
                snapshot_hash = release.create_snapshot("1.0.0", paths, [], snapshot)
                release.record_decision("1.0.0", manifest_hash, "approved", paths, snapshot, snapshot_hash)
                release.apply_approved_set("1.0.0", manifest_hash)
                original_restore = release.restore_applied

                def interrupt_second(version, manifest, path):
                    if path == "GEMINI.md":
                        raise OSError("simulated rollback interruption")
                    original_restore(version, manifest, path)

                with patch.object(release, "restore_applied", side_effect=interrupt_second):
                    with self.assertRaisesRegex(OSError, "simulated rollback interruption"):
                        release.restore_applied_set("1.0.0", manifest_hash)
                self.assertFalse((root / "AGENTS.md").exists())
                self.assertTrue((root / "GEMINI.md").exists())
                release.restore_applied_set("1.0.0", manifest_hash)
                self.assertFalse((root / "GEMINI.md").exists())
                self.assertEqual(release.reconcile()["releases"]["1.0.0"]["appliedPaths"], [])

    def test_release_030_reproduces_and_copies_to_clean_projects(self):
        published = release.DIST / "0.3.0"
        if not published.is_dir():
            self.skipTest("Release 0.3.0 is not available")
        manifest = release.read_release(published)
        original = (published / "manifest.json").read_bytes()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(published / "harness", source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json", ALLOWED=set(manifest["files"])):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("0.3.0", "Reproducibility check")
                self.assertEqual(original, (root / "dist/0.3.0/manifest.json").read_bytes())
            for project_type in ("application", "web"):
                project = root / project_type
                shutil.copytree(published / "harness", project)
                self.assertEqual(release.validate(project, set(manifest["files"])), manifest["files"])
                skill = project / ".agents/skills/.custom/verify-change/SKILL.md"
                self.assertIn("Verify a change", skill.read_text(encoding="utf-8"))
                self.assertFalse((project / ".agents/skills/verify-change/SKILL.md").exists())
                (project / "check_project.py").write_text("print('fixture check passed')\n", encoding="utf-8")
                with (project / "AGENTS.md").open("a", encoding="utf-8") as agent:
                    agent.write("\n## Project checks\n\nRun `python check_project.py`.\n")
                result = subprocess.run([sys.executable, "check_project.py"], cwd=project,
                                        check=True, capture_output=True, text=True)
                self.assertIn("fixture check passed", result.stdout)

    def test_release_030_migration_in_isolated_live_harness(self):
        published = release.DIST / "0.3.0"
        proposal = release.ROOT / "adoption/0.3.0"
        if not published.is_dir() or not (proposal / "review-snapshot.json").is_file():
            self.skipTest("Release 0.3.0 proposal is not available")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copytree(release.ROOT / ".agents", root / ".agents")
            shutil.copytree(release.DIST / "0.2.0", root / "dist/0.2.0")
            shutil.copytree(published, root / "dist/0.3.0")
            shutil.copytree(proposal, root / "adoption/0.3.0")
            for name in ("AGENTS.md", "CLAUDE.md", "GEMINI.md", "README.md"):
                shutil.copy2(release.ROOT / name, root / name)
            snapshot = root / "adoption/0.3.0/review-snapshot.json"
            reviewed = json.loads(snapshot.read_text(encoding="utf-8"))
            restore_review_fixture(root, reviewed)
            paths = [item["path"] for item in reviewed["entries"]]
            with patch.multiple(release, ROOT=root, DIST=root / "dist", STATE=root / ".release-review.json"):
                release.record_decision("0.3.0", reviewed["manifestSha256"], "approved", paths,
                                        snapshot, release.digest(snapshot.read_bytes()))
                release.apply_approved_set("0.3.0", reviewed["manifestSha256"])
                self.assertFalse((root / ".agents/skills/verify-change/SKILL.md").exists())
                self.assertTrue((root / ".agents/skills/.custom/verify-change/SKILL.md").is_file())
                self.assertIn(".agents/skills/.custom/verify-change/SKILL.md",
                              (root / "AGENTS.md").read_text(encoding="utf-8"))
                installed = root / "installed-check"
                shutil.copytree(root / "dist/0.3.0/harness", installed)
                for item in reviewed["entries"]:
                    if item["afterSha256"] is not None:
                        shutil.copy2(root / item["path"], installed / item["path"])
                manifest = release.read_release(root / "dist/0.3.0")
                self.assertEqual(len(release.validate(installed, set(manifest["files"]))), 22)

    def test_recovery_rejects_newer_baseline_and_retries_ledger_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(release.SOURCE, source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json"):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("1.0.0", "Initial release")
                manifest_hash = release.digest((root / "dist/1.0.0/manifest.json").read_bytes())
                target = root / "AGENTS.md"
                target.write_text("Original\n", encoding="utf-8")
                snapshot = root / "review.json"
                snapshot_hash = release.create_snapshot("1.0.0", ["AGENTS.md"], [], snapshot)
                release.record_decision("1.0.0", manifest_hash, "approved", ["AGENTS.md"], snapshot, snapshot_hash)
                release.apply_approved("1.0.0", manifest_hash, "AGENTS.md")
                state = release.reconcile()
                original_baseline = state["baselines"]["AGENTS.md"].copy()
                state["baselines"]["AGENTS.md"]["version"] = "2.0.0"
                (root / ".release-review.json").write_text(json.dumps(state), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "later adoption"):
                    release.restore_applied("1.0.0", manifest_hash, "AGENTS.md")
                state["baselines"]["AGENTS.md"] = original_baseline
                (root / ".release-review.json").write_text(json.dumps(state), encoding="utf-8")
                replace = release.os.replace
                state_writes = 0

                def interrupted_replace(source_path, destination_path):
                    nonlocal state_writes
                    if Path(destination_path) == root / ".release-review.json":
                        state_writes += 1
                        if state_writes == 2:
                            raise OSError("interrupted recovery ledger")
                    replace(source_path, destination_path)

                with patch.object(release.os, "replace", side_effect=interrupted_replace):
                    with self.assertRaisesRegex(OSError, "interrupted recovery ledger"):
                        release.restore_applied("1.0.0", manifest_hash, "AGENTS.md")
                self.assertEqual(target.read_text(encoding="utf-8"), "Original\n")
                release.restore_applied("1.0.0", manifest_hash, "AGENTS.md")
                self.assertEqual(release.reconcile()["releases"]["1.0.0"]["appliedPaths"], [])

    def test_approved_set_resumes_after_partial_application(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(release.SOURCE, source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json"):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("1.0.0", "Initial release")
                manifest_hash = release.digest((root / "dist/1.0.0/manifest.json").read_bytes())
                paths = ["AGENTS.md", "GEMINI.md"]
                snapshot = root / "review.json"
                snapshot_hash = release.create_snapshot("1.0.0", paths, [], snapshot)
                release.record_decision("1.0.0", manifest_hash, "approved", paths, snapshot, snapshot_hash)
                original_apply = release.apply_approved

                def fail_second(version, manifest, path):
                    if path == "GEMINI.md":
                        raise OSError("simulated interruption")
                    original_apply(version, manifest, path)

                with patch.object(release, "apply_approved", side_effect=fail_second):
                    with self.assertRaisesRegex(OSError, "simulated interruption"):
                        release.apply_approved_set("1.0.0", manifest_hash)
                self.assertTrue((root / "AGENTS.md").is_file())
                self.assertFalse((root / "GEMINI.md").exists())
                release.apply_approved_set("1.0.0", manifest_hash)
                self.assertEqual(release.reconcile()["releases"]["1.0.0"]["appliedPaths"], paths)
                release.apply_approved_set("1.0.0", manifest_hash)

    def test_latest_proposal_applies_in_an_isolated_live_harness(self):
        published = release.DIST / "0.2.0"
        proposal = release.ROOT / "adoption/0.2.0"
        if not published.is_dir() or not (proposal / "review-snapshot.json").is_file():
            self.skipTest("Release 0.2.0 proposal is not available")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copytree(release.ROOT / ".agents", root / ".agents")
            shutil.copytree(published, root / "dist/0.2.0")
            shutil.copytree(proposal, root / "adoption/0.2.0")
            for name in ("AGENTS.md", "CLAUDE.md", "GEMINI.md", "README.md"):
                shutil.copy2(release.ROOT / name, root / name)
            original_readme = (root / "README.md").read_bytes()
            snapshot = root / "adoption/0.2.0/review-snapshot.json"
            reviewed = json.loads(snapshot.read_text(encoding="utf-8"))
            restore_review_fixture(root, reviewed)
            snapshot_hash = release.digest(snapshot.read_bytes())
            paths = [item["path"] for item in reviewed["entries"]]
            with patch.multiple(release, ROOT=root, DIST=root / "dist", STATE=root / ".release-review.json"):
                release.verify_snapshot(snapshot)
                release.record_decision("0.2.0", reviewed["manifestSha256"], "approved", paths,
                                        snapshot, snapshot_hash)
                with patch.object(release, "apply_approved", wraps=release.apply_approved) as apply:
                    release.apply_approved_set("0.2.0", reviewed["manifestSha256"])
                applied_order = [call.args[2] for call in apply.call_args_list]
                self.assertEqual(applied_order[-1], ".agents/skills.lock.json")
                self.assertEqual(set(applied_order), set(paths))
                state = release.reconcile()
                self.assertEqual(state["releases"]["0.2.0"]["appliedPaths"], sorted(paths))
                for item in reviewed["entries"]:
                    self.assertEqual(release.digest((root / item["path"]).read_bytes()), item["afterSha256"])
                self.assertIn("Harness release review", (root / ".agents/instructions/project-workflow.md").read_text(encoding="utf-8"))
                self.assertIn("AI Skills management", (root / ".agents/instructions/project-workflow.md").read_text(encoding="utf-8"))
                self.assertTrue((root / ".agents/plans/2026-12-14-harness-boilerplate-plan.md").is_file())
                self.assertEqual((root / "README.md").read_bytes(), original_readme)
                installed = root / "installed-check"
                shutil.copytree(root / "dist/0.2.0/harness", installed)
                for name in paths:
                    shutil.copy2(root / name, installed / name)
                release_files = release.read_release(root / "dist/0.2.0")["files"]
                self.assertEqual(len(release.validate(installed, set(release_files))), 22)

    def test_latest_published_release_reproduces_and_runs_in_clean_projects(self):
        published = release.DIST / "0.2.0"
        if not published.is_dir():
            self.skipTest("Release 0.2.0 is not available")
        manifest = release.read_release(published)
        original = (published / "manifest.json").read_bytes()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(published / "harness", source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json", ALLOWED=set(manifest["files"])):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("0.2.0", "Reproducibility check")
                self.assertEqual(original, (root / "dist/0.2.0/manifest.json").read_bytes())
            for project_type in ("application", "web"):
                project = root / project_type
                shutil.copytree(published / "harness", project)
                index = (project / ".agents/instructions/README.md").read_text(encoding="utf-8")
                for link in re.findall(r"\]\(([^)]+)\)", index):
                    self.assertTrue((project / ".agents/instructions" / link).is_file())
                for skill in ("business-analysis", "solution-architecture"):
                    self.assertTrue((project / ".agents/skills/.custom" / skill / "SKILL.md").is_file())
                check = project / "check_project.py"
                check.write_text("print('fixture check passed')\n", encoding="utf-8")
                with (project / "AGENTS.md").open("a", encoding="utf-8") as agent:
                    agent.write("\n## Project checks\n\nRun `python check_project.py`.\n")
                result = subprocess.run([sys.executable, "check_project.py"], cwd=project,
                                        check=True, capture_output=True, text=True)
                self.assertIn("fixture check passed", result.stdout)

    def test_release_command_lock_blocks_concurrent_commands(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(release, "ROOT", Path(temp)):
                with release.command_lock():
                    with self.assertRaisesRegex(RuntimeError, "Another release command"):
                        with release.command_lock():
                            self.fail("Concurrent lock was granted")
                with release.command_lock():
                    pass

    def test_apply_approved_retries_after_interrupted_recording(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(release.SOURCE, source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json"):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("1.0.0", "Initial release")
                manifest_hash = release.digest((root / "dist/1.0.0/manifest.json").read_bytes())
                target = root / "AGENTS.md"
                target.write_text("Original\n", encoding="utf-8")
                original_hash = release.digest(target.read_bytes())
                merge = root / "adoption/1.0.0/AGENTS.md"
                merge.parent.mkdir(parents=True)
                merge.write_text("Reviewed merge\n", encoding="utf-8")
                snapshot = root / "review.json"
                snapshot_hash = release.create_snapshot("1.0.0", ["AGENTS.md", "GEMINI.md"], ["AGENTS.md"], snapshot)
                release.record_decision("1.0.0", manifest_hash, "approved", ["AGENTS.md"], snapshot, snapshot_hash)
                with self.assertRaisesRegex(ValueError, "not approved"):
                    release.apply_approved("1.0.0", manifest_hash, "GEMINI.md")
                with patch.object(release, "record_applied", side_effect=OSError("interrupted")):
                    with self.assertRaisesRegex(OSError, "interrupted"):
                        release.apply_approved("1.0.0", manifest_hash, "AGENTS.md")
                self.assertEqual(target.read_text(encoding="utf-8"), "Reviewed merge\n")
                journal = next((root / ".release-recovery/1.0.0").glob("*.json"))
                saved = json.loads(journal.read_text(encoding="utf-8"))
                self.assertEqual(saved["change"]["beforeSha256"], original_hash)
                original_journal = journal.read_bytes()
                saved["beforeBase64"] = base64.b64encode(b"different").decode("ascii")
                journal.write_text(json.dumps(saved), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Recovery record"):
                    release.apply_approved("1.0.0", manifest_hash, "AGENTS.md")
                journal.write_bytes(original_journal)
                release.apply_approved("1.0.0", manifest_hash, "AGENTS.md")
                self.assertEqual(release.reconcile()["releases"]["1.0.0"]["appliedPaths"], ["AGENTS.md"])
                self.assertFalse((root / "GEMINI.md").exists())
                target.write_text("Later edit\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "changed since application"):
                    release.restore_applied("1.0.0", manifest_hash, "AGENTS.md")
                target.write_text("Reviewed merge\n", encoding="utf-8")
                release.restore_applied("1.0.0", manifest_hash, "AGENTS.md")
                self.assertEqual(target.read_text(encoding="utf-8"), "Original\n")
                state = release.reconcile()
                self.assertEqual(state["releases"]["1.0.0"]["appliedPaths"], [])
                self.assertNotIn("AGENTS.md", state["baselines"])

    def test_apply_approved_rejects_stale_file_and_installs_addition(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(release.SOURCE, source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json"):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("1.0.0", "Initial release")
                manifest_hash = release.digest((root / "dist/1.0.0/manifest.json").read_bytes())
                snapshot = root / "review.json"
                snapshot_hash = release.create_snapshot("1.0.0", ["AGENTS.md", "GEMINI.md"], [], snapshot)
                release.record_decision("1.0.0", manifest_hash, "approved", ["AGENTS.md", "GEMINI.md"], snapshot, snapshot_hash)
                (root / "AGENTS.md").write_text("User edit\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "changed after review"):
                    release.apply_approved("1.0.0", manifest_hash, "AGENTS.md")
                release.apply_approved("1.0.0", manifest_hash, "GEMINI.md")
                self.assertEqual((root / "AGENTS.md").read_text(encoding="utf-8"), "User edit\n")
                self.assertEqual((root / "GEMINI.md").read_bytes(), (root / "dist/1.0.0/harness/GEMINI.md").read_bytes())
                self.assertEqual(release.reconcile()["releases"]["1.0.0"]["appliedPaths"], ["GEMINI.md"])

    def test_decline_defer_and_selective_approval_leave_files_untouched(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(release.SOURCE, source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json"):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("1.0.0", "Initial release")
                targets = {"AGENTS.md": b"Local rules\n", "GEMINI.md": b"Local wrapper\n"}
                for name, content in targets.items():
                    (root / name).write_bytes(content)
                manifest_hash = release.digest((root / "dist/1.0.0/manifest.json").read_bytes())
                release.record_decision("1.0.0", manifest_hash, "declined", [])
                release.record_decision("1.0.0", manifest_hash, "deferred", [])
                self.assertEqual({name: (root / name).read_bytes() for name in targets}, targets)
                snapshot = root / "selective.json"
                snapshot_hash = release.create_snapshot("1.0.0", list(targets), [], snapshot)
                release.record_decision("1.0.0", manifest_hash, "approved", ["AGENTS.md"], snapshot, snapshot_hash)
                with self.assertRaisesRegex(ValueError, "not approved"):
                    release.record_applied("1.0.0", manifest_hash, "GEMINI.md", release.digest(targets["GEMINI.md"]))
                self.assertEqual({name: (root / name).read_bytes() for name in targets}, targets)
                state = release.reconcile()
                self.assertEqual(state["releases"]["1.0.0"]["approvedPaths"], ["AGENTS.md"])
                self.assertNotIn("baselines", state)

    def test_validation_rejects_escaping_links_and_duplicate_lock_records(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(release.SOURCE, source)
            (root / "outside.md").write_text("outside", encoding="utf-8")
            readme = source / "README.md"
            original = readme.read_bytes()
            readme.write_text("[outside](../outside.md)\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "escapes payload"):
                release.validate(source)
            readme.write_bytes(original)
            lock_path = source / ".agents/skills.lock.json"
            lock = json.loads(lock_path.read_text(encoding="utf-8"))
            lock["skills"].append(lock["skills"][0])
            lock_path.write_text(json.dumps(lock), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unique"):
                release.validate(source)
            lock_path.write_text('{"skills": [], "skills": []}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate JSON key"):
                release.validate(source)
            with self.assertRaisesRegex(ValueError, "portable"):
                release.inventory(source, {"../outside.md"})

    def test_failed_promotion_and_interrupted_ledger_reconcile(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(release.SOURCE, source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json"):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("1.0.0", "Initial release")
                old_manifest = (root / "dist/1.0.0/manifest.json").read_bytes()
                with patch.object(release.os, "rename", side_effect=OSError("promotion failed")):
                    with self.assertRaisesRegex(OSError, "promotion failed"):
                        release.publish("1.0.1", "Failure fixture")
                self.assertFalse((root / "dist/1.0.1").exists())
                self.assertEqual(old_manifest, (root / "dist/1.0.0/manifest.json").read_bytes())
                original_reconcile = release.reconcile
                calls = 0

                def interrupted_reconcile():
                    nonlocal calls
                    calls += 1
                    if calls == 2:
                        raise OSError("ledger interrupted")
                    return original_reconcile()

                with patch.object(release, "reconcile", side_effect=interrupted_reconcile):
                    with self.assertRaisesRegex(OSError, "ledger interrupted"):
                        release.publish("1.0.1", "Recovery fixture")
                self.assertTrue((root / "dist/1.0.1/manifest.json").is_file())
                state = release.reconcile()
                self.assertEqual(state["releases"]["1.0.1"]["decision"], "pending")
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("1.0.1", "Recovery fixture")
                self.assertEqual(old_manifest, (root / "dist/1.0.0/manifest.json").read_bytes())

    def test_independent_builds_produce_the_same_manifest(self):
        manifests = []
        payloads = []
        with tempfile.TemporaryDirectory() as temp:
            for name in ("first", "second"):
                root = Path(temp) / name
                root.mkdir()
                source = root / "src"
                shutil.copytree(release.SOURCE, source)
                with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                    STATE=root / ".release-review.json"):
                    with contextlib.redirect_stdout(io.StringIO()):
                        release.publish("1.0.0", "Identical source")
                    published = root / "dist/1.0.0"
                    manifests.append((published / "manifest.json").read_bytes())
                    payloads.append(release.read_release(published)["files"])
            self.assertEqual(manifests[0], manifests[1])
            self.assertEqual(payloads[0], payloads[1])

    def test_published_release_manifest_is_reproducible(self):
        published = release.DIST / "0.1.0"
        if not published.is_dir():
            self.skipTest("Release 0.1.0 is not available")
        original = (published / "manifest.json").read_bytes()
        release.read_release(published)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(published / "harness", source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json", ALLOWED=set(json.loads(original)["files"])):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("0.1.0", "Reproducibility check")
                self.assertEqual(original, (root / "dist/0.1.0/manifest.json").read_bytes())

    def test_published_payload_in_clean_projects(self):
        published = release.DIST / "0.1.0"
        if not published.is_dir():
            self.skipTest("Release 0.1.0 is not available")
        release.read_release(published)
        with tempfile.TemporaryDirectory() as temp:
            for project_type in ("application", "web"):
                project = Path(temp) / project_type
                shutil.copytree(published / "harness", project)
                entry = project / "AGENTS.md"
                entry.write_text(entry.read_text(encoding="utf-8") +
                                 "\n## Project checks\n\nRun `python check_project.py`.\n", encoding="utf-8")
                (project / "check_project.py").write_text("print('fixture check passed')\n", encoding="utf-8")
                self.assertIn(".agents/instructions/README.md", entry.read_text(encoding="utf-8"))
                index = (project / ".agents/instructions/README.md").read_text(encoding="utf-8")
                for link in re.findall(r"\]\(([^)]+)\)", index):
                    self.assertTrue((project / ".agents/instructions" / link).is_file())
                self.assertTrue((project / ".agents/skills/verify-change/SKILL.md").is_file())
                result = subprocess.run([sys.executable, "check_project.py"], cwd=project,
                                        check=True, capture_output=True, text=True)
                self.assertIn("fixture check passed", result.stdout)

    def test_clean_projects_follow_instruction_chain(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(release.SOURCE, source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json"):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("1.0.0", "Initial release")
                for project_type in ("application", "web"):
                    project = root / project_type
                    shutil.copytree(root / "dist/1.0.0/harness", project)
                    agent_file = project / "AGENTS.md"
                    agent_file.write_text(agent_file.read_text(encoding="utf-8") +
                                          "\n## Project checks\n\nRun `python check_project.py`.\n",
                                          encoding="utf-8")
                    (project / "check_project.py").write_text("print('fixture check passed')\n", encoding="utf-8")
                    result = subprocess.run([sys.executable, "check_project.py"], cwd=project,
                                            capture_output=True, text=True, check=True)
                    self.assertIn("fixture check passed", result.stdout)
                    instructions = (project / ".agents/instructions/README.md").read_text(encoding="utf-8")
                    self.assertIn(".agents/instructions/README.md", agent_file.read_text(encoding="utf-8"))
                    for relative in re.findall(r"\]\(([^)]+)\)", instructions):
                        self.assertTrue((project / ".agents/instructions" / relative).is_file())
                    routing = (project / ".agents/instructions/agent-routing.md").read_text(encoding="utf-8")
                    for role in ("business-analyst", "solution-architect", "developer", "qa-engineer"):
                        self.assertIn(role, routing)
                        self.assertTrue((project / ".agents/agents" / f"{role}.toml").is_file())
                    self.assertTrue((project / ".agents/skills/.custom/verify-change/SKILL.md").is_file())
                    self.assertEqual((project / "CLAUDE.md").read_text(encoding="utf-8").strip(), "@AGENTS.md")
                    self.assertEqual((project / "GEMINI.md").read_text(encoding="utf-8").strip(), "@./AGENTS.md")

    def test_snapshot_detects_stale_live_and_merge_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(release.SOURCE, source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json"):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("1.0.0", "Initial release")
                target = root / "AGENTS.md"
                target.write_text("Original\n", encoding="utf-8")
                merge = root / "adoption/1.0.0/AGENTS.md"
                merge.parent.mkdir(parents=True)
                merge.write_text("Reviewed merge\n", encoding="utf-8")
                snapshot = root / "review.json"
                release.create_snapshot("1.0.0", ["AGENTS.md", "GEMINI.md"], ["AGENTS.md"], snapshot)
                release.verify_snapshot(snapshot)
                target.write_text("Intervening change\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Live file changed"):
                    release.verify_snapshot(snapshot)
                target.write_text("Original\n", encoding="utf-8")
                merge.write_text("Different merge\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Proposed merge changed"):
                    release.verify_snapshot(snapshot)

    def test_invalid_role_and_broken_link_reject_publication(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(release.SOURCE, source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json"):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("1.0.0", "Initial release")
                role = source / ".agents/agents/developer.toml"
                original = role.read_bytes()
                role.write_text('name = "unterminated\n', encoding="utf-8")
                with self.assertRaises(ValueError):
                    release.publish("1.0.1", "Invalid role")
                role.write_bytes(original)
                instruction = source / ".agents/instructions/README.md"
                instruction.write_text("[missing](missing.md)\n", encoding="utf-8")
                with self.assertRaises(ValueError):
                    release.publish("1.0.1", "Broken link")
                self.assertFalse((root / "dist/1.0.1").exists())
                self.assertEqual(release.read_release(root / "dist/1.0.0")["version"], "1.0.0")

    def test_decisions_are_bound_to_manifest_and_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(release.SOURCE, source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json"):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("1.0.0", "Initial release")
                manifest_hash = release.digest((root / "dist/1.0.0/manifest.json").read_bytes())
                with self.assertRaises(ValueError):
                    release.record_decision("1.0.0", "0" * 64, "approved", ["AGENTS.md"])
                with self.assertRaises(ValueError):
                    release.record_decision("1.0.0", manifest_hash, "approved", ["../outside"])
                self.assertEqual(release.reconcile()["releases"]["1.0.0"]["decision"], "pending")
                release.record_decision("1.0.0", manifest_hash, "deferred", [])
                target = root / "AGENTS.md"
                target.write_text("Original\n", encoding="utf-8")
                merge = root / "adoption/1.0.0/AGENTS.md"
                merge.parent.mkdir(parents=True)
                merge.write_text("A reviewed local merge.\n", encoding="utf-8")
                snapshot = root / "review.json"
                snapshot_hash = release.create_snapshot("1.0.0", ["AGENTS.md"], ["AGENTS.md"], snapshot)
                with self.assertRaises(ValueError):
                    release.record_decision("1.0.0", manifest_hash, "approved", ["AGENTS.md"], snapshot, "0" * 64)
                release.record_decision("1.0.0", manifest_hash, "approved", ["AGENTS.md"], snapshot, snapshot_hash)
                entry = release.reconcile()["releases"]["1.0.0"]
                self.assertEqual(entry["approvedPaths"], ["AGENTS.md"])
                self.assertEqual([item["decision"] for item in entry["decisionHistory"]],
                                 ["deferred", "approved"])
                target.write_text("A reviewed local merge.\n", encoding="utf-8")
                with self.assertRaises(ValueError):
                    release.record_applied("1.0.0", manifest_hash, "AGENTS.md", "0" * 64)
                installed_hash = release.digest(target.read_bytes())
                release.record_applied("1.0.0", manifest_hash, "AGENTS.md", installed_hash)
                state = release.reconcile()
                self.assertEqual(state["baselines"]["AGENTS.md"]["installedSha256"], installed_hash)
                self.assertEqual(state["releases"]["1.0.0"]["appliedPaths"], ["AGENTS.md"])
                target.write_text("Later local edit.\n", encoding="utf-8")
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    release.preview("1.0.0")
                self.assertIn("local changes; review merge: AGENTS.md", output.getvalue())

    def test_release_retry_and_reject_changed_skill(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(release.SOURCE, source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json"):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("1.0.0", "Initial release")
                    first = (root / "dist/1.0.0/manifest.json").read_bytes()
                    release.publish("1.0.0", "Initial release")
                self.assertEqual(first, (root / "dist/1.0.0/manifest.json").read_bytes())
                self.assertEqual(release.reconcile()["releases"]["1.0.0"]["decision"], "pending")
                skill = source / ".agents/skills/.custom/verify-change/SKILL.md"
                skill.write_text(skill.read_text(encoding="utf-8") + "unexpected\n", encoding="utf-8")
                with self.assertRaises(ValueError):
                    release.publish("1.0.1", "Modified skill")
                self.assertFalse((root / "dist/1.0.1").exists())
                self.assertEqual(first, (root / "dist/1.0.0/manifest.json").read_bytes())

    def test_new_release_tracks_payload_changes_and_retains_old_release(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "src"
            shutil.copytree(release.SOURCE, source)
            with patch.multiple(release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json"):
                with contextlib.redirect_stdout(io.StringIO()):
                    release.publish("1.0.0", "Initial release")
                (source / "README.md").write_text("Changed guidance.\n", encoding="utf-8")
                (source / ".agents/templates/requirements.md").unlink()
                (source / ".agents/templates/new.md").write_text("New template.\n", encoding="utf-8")
                allowed = release.ALLOWED - {".agents/templates/requirements.md"} | {".agents/templates/new.md"}
                with patch.object(release, "ALLOWED", allowed):
                    # The default is captured at definition time; pass the current allowlist explicitly.
                    original_validate = release.validate

                    def validate_current(path, expected=None):
                        return original_validate(path, allowed if expected is None else expected)

                    with patch.object(release, "validate", side_effect=validate_current):
                        with contextlib.redirect_stdout(io.StringIO()):
                            release.publish("1.0.1", "Updated templates and guidance")
                changelog = (root / "dist/1.0.1/CHANGELOG.md").read_text(encoding="utf-8")
                self.assertIn("changed: `README.md`", changelog)
                self.assertIn("removed: `.agents/templates/requirements.md`", changelog)
                self.assertIn("added: `.agents/templates/new.md`", changelog)
                self.assertEqual(release.read_release(root / "dist/1.0.0")["version"], "1.0.0")
                state = json.loads((root / ".release-review.json").read_text(encoding="utf-8"))
                self.assertEqual(set(state["releases"]), {"1.0.0", "1.0.1"})
                state["baselines"] = {".agents/templates/requirements.md": {
                    "version": "1.0.0", "upstreamSha256": "example",
                    "installedSha256": "example",
                }}
                (root / ".release-review.json").write_text(json.dumps(state), encoding="utf-8")
                manifest_hash = release.digest((root / "dist/1.0.1/manifest.json").read_bytes())
                (root / ".agents/templates").mkdir(parents=True)
                target = root / ".agents/templates/requirements.md"
                target.write_text("Local version", encoding="utf-8")
                snapshot = root / "removal.json"
                snapshot_hash = release.create_snapshot("1.0.1", [".agents/templates/requirements.md"], [], snapshot)
                release.record_decision("1.0.1", manifest_hash, "approved", [".agents/templates/requirements.md"], snapshot, snapshot_hash)
                with self.assertRaises(ValueError):
                    release.record_applied("1.0.1", manifest_hash, ".agents/templates/requirements.md", "removed")
                original = target.read_bytes()
                release.apply_approved("1.0.1", manifest_hash, ".agents/templates/requirements.md")
                self.assertFalse(target.exists())
                journal = next((root / ".release-recovery/1.0.1").glob("*.json"))
                saved = json.loads(journal.read_text(encoding="utf-8"))
                self.assertEqual(base64.b64decode(saved["beforeBase64"]), original)
                release.apply_approved("1.0.1", manifest_hash, ".agents/templates/requirements.md")
                state = release.reconcile()
                self.assertIsNone(state["baselines"][".agents/templates/requirements.md"]["installedSha256"])


if __name__ == "__main__":
    unittest.main()
