import hashlib
import contextlib
import io
import json
import os
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from harness_package import active_components, compare_components, component_closure, install_package, preview_package, project_collisions, read_archive, review_digest, stage_install, validate_manifest, write_archive
from build_harness_package import build_candidate
import harness_release
import harness_package


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.manifest = {
            "formatVersion": 1,
            "package": "basic-harness",
            "version": "1.0.0",
            "files": {"guidance/verify.md": "a" * 64, "guidance/common.md": "b" * 64},
            "components": {
                "basic-harness/verify-change": {
                    "kind": "skill", "entry": "guidance/verify.md",
                    "files": ["guidance/verify.md"], "requires": ["basic-harness/common"],
                },
                "basic-harness/common": {
                    "kind": "guidance", "entry": "guidance/common.md",
                    "files": ["guidance/common.md"], "requires": [],
                },
            },
        }

    def validate(self):
        data = json.dumps(self.manifest).encode()
        return validate_manifest(data, hashlib.sha256(data).hexdigest())

    def test_dependency_closure_and_digest(self):
        parsed = self.validate()
        self.assertEqual(component_closure(parsed, ["basic-harness/verify-change"]),
                         ["basic-harness/common", "basic-harness/verify-change"])
        with self.assertRaises(ValueError):
            validate_manifest(b"{}", "0" * 64)

    def test_cycles_and_unknown_dependencies_are_rejected(self):
        self.manifest["components"]["basic-harness/common"]["requires"] = ["basic-harness/verify-change"]
        with self.assertRaises(ValueError):
            self.validate()
        self.manifest["components"]["basic-harness/common"]["requires"] = ["basic-harness/missing"]
        with self.assertRaises(ValueError):
            self.validate()

    def test_unsafe_and_colliding_paths_are_rejected(self):
        for name in ("../escape", "guidance/VERIFY.md", "guidance/verify.md/child", "Guidance/new.md", "CON.txt", "a//b"):
            with self.subTest(path=name):
                self.manifest["files"][name] = "c" * 64
                with self.assertRaises(ValueError):
                    self.validate()
                del self.manifest["files"][name]

    def test_duplicate_json_keys_are_rejected(self):
        data = b'{"formatVersion": 1, "formatVersion": 1}'
        with self.assertRaises(ValueError):
            validate_manifest(data, hashlib.sha256(data).hexdigest())

    def test_archive_contents_are_checked_against_the_manifest(self):
        payload = {"guidance/verify.md": b"verify", "guidance/common.md": b"common"}
        self.manifest["files"] = {name: hashlib.sha256(data).hexdigest() for name, data in payload.items()}
        manifest_data = json.dumps(self.manifest).encode()
        manifest_digest = hashlib.sha256(manifest_data).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "package.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("manifest.json", manifest_data)
                for name, data in payload.items():
                    archive.writestr(name, data)
            manifest, original, files = read_archive(archive_path, manifest_digest)
            self.assertEqual(manifest["version"], "1.0.0")
            self.assertEqual(original, manifest_data)
            self.assertEqual(files, payload)
            with zipfile.ZipFile(archive_path, "a") as archive:
                archive.writestr("extra.md", b"extra")
            with self.assertRaises(ValueError):
                read_archive(archive_path, manifest_digest)

    def test_archive_rejects_changed_content_and_unsafe_names(self):
        self.manifest["files"] = {"guidance/verify.md": hashlib.sha256(b"expected").hexdigest()}
        del self.manifest["components"]["basic-harness/common"]
        self.manifest["components"]["basic-harness/verify-change"]["requires"] = []
        manifest_data = json.dumps(self.manifest).encode()
        digest = hashlib.sha256(manifest_data).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "package.zip"
            for name, contents in (("guidance/verify.md", b"changed"), ("../escape", b"data")):
                with self.subTest(name=name):
                    with zipfile.ZipFile(archive_path, "w") as archive:
                        archive.writestr("manifest.json", manifest_data)
                        archive.writestr(name, contents)
                    with self.assertRaises(ValueError):
                        read_archive(archive_path, digest)

    def test_archive_rejects_symbolic_link_entries(self):
        payload = {"guidance/verify.md": b"target", "guidance/common.md": b"common"}
        self.manifest["files"] = {name: hashlib.sha256(data).hexdigest() for name, data in payload.items()}
        manifest_data = json.dumps(self.manifest).encode()
        digest = hashlib.sha256(manifest_data).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            archive_path = Path(directory) / "linked.zip"
            link = zipfile.ZipInfo("guidance/verify.md")
            link.create_system = 3
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            with zipfile.ZipFile(archive_path, "w") as archive:
                archive.writestr("manifest.json", manifest_data)
                archive.writestr(link, payload["guidance/verify.md"])
                archive.writestr("guidance/common.md", payload["guidance/common.md"])
            with self.assertRaisesRegex(ValueError, "Invalid archive member"):
                read_archive(archive_path, digest)

    def test_archive_build_is_reproducible_and_create_only(self):
        payload = {"guidance/verify.md": b"verify", "guidance/common.md": b"common"}
        self.manifest["files"] = {name: hashlib.sha256(data).hexdigest() for name, data in payload.items()}
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first.zip"
            second = Path(directory) / "second.zip"
            digest = write_archive(first, self.manifest, payload)
            self.assertEqual(digest, write_archive(second, self.manifest, payload))
            self.assertEqual(first.read_bytes(), second.read_bytes())
            self.assertEqual(read_archive(first, digest)[2], payload)
            with self.assertRaises(FileExistsError):
                write_archive(first, self.manifest, payload)

    def test_preview_reports_dependencies_and_pinned_activation(self):
        payload = {"guidance/verify.md": b"verify", "guidance/common.md": b"common"}
        self.manifest["files"] = {name: hashlib.sha256(data).hexdigest() for name, data in payload.items()}
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "package.zip"
            digest = write_archive(archive, self.manifest, payload)
            preview = preview_package(archive, digest, ["basic-harness/verify-change"])
            self.assertEqual(preview["activation"]["manifestSha256"], digest)
            self.assertEqual(preview["activation"]["components"],
                             ["basic-harness/common", "basic-harness/verify-change"])
            self.assertEqual(preview["entries"]["basic-harness/verify-change"], "guidance/verify.md")
            with self.assertRaises(ValueError):
                preview_package(archive, digest, [])

    def test_stage_confines_package_and_preserves_project_files(self):
        payload = {"guidance/verify.md": b"verify", "guidance/common.md": b"common"}
        self.manifest["files"] = {name: hashlib.sha256(data).hexdigest() for name, data in payload.items()}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "package.zip"
            digest = write_archive(archive, self.manifest, payload)
            instructions = root / "AGENTS.md"
            instructions.write_text("Project instructions", encoding="utf-8")
            stage, target = stage_install(root, archive, digest)
            self.assertEqual(stage.parent, root / ".agents" / "vendor" / "basic-harness")
            self.assertEqual(target, stage.parent / "1.0.0")
            self.assertEqual((stage / "guidance" / "verify.md").read_bytes(), b"verify")
            self.assertEqual(instructions.read_text(encoding="utf-8"), "Project instructions")
            target.mkdir()
            with self.assertRaises(FileExistsError):
                stage_install(root, archive, digest)

    def test_source_candidate_is_reproducible_and_contains_all_skills(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first.zip"
            second = Path(directory) / "second.zip"
            digest = build_candidate(source, "0.5.0", first)
            self.assertEqual(digest, build_candidate(source, "0.5.0", second))
            self.assertEqual(first.read_bytes(), second.read_bytes())
            manifest, _, files = read_archive(first, digest)
            self.assertIn("basic-harness/verify-change", manifest["components"])
            self.assertIn("content/skills/.custom/verify-change/workflow.md", files)
            self.assertFalse(any(name.endswith("/SKILL.md") for name in files))
            for name, data in files.items():
                if not name.endswith(".md"):
                    continue
                for link in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", data.decode("utf-8")):
                    if "://" in link or link.startswith("mailto:"):
                        continue
                    target = posixpath.normpath(posixpath.join(posixpath.dirname(name), link))
                    self.assertIn(target, files, f"Broken package link {name}: {link}")
            lock = json.loads(files["skills.lock.json"])
            self.assertEqual(len(lock["skills"]), 6)
            for skill in lock["skills"]:
                prefix = "content/skills/" + skill["source"]["path"] + "/"
                for entry in skill["files"]:
                    self.assertEqual(hashlib.sha256(files[prefix + entry["path"]]).hexdigest(), entry["sha256"])
            lock["skills"][0]["folderSha256"] = "0" * 64
            files["skills.lock.json"] = json.dumps(lock).encode()
            manifest["files"]["skills.lock.json"] = hashlib.sha256(files["skills.lock.json"]).hexdigest()
            with self.assertRaisesRegex(ValueError, "skill lock mismatch"):
                write_archive(Path(directory) / "invalid.zip", manifest, files)

    def test_skill_files_outside_the_lock_are_rejected(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            archive = Path(directory) / "candidate.zip"
            digest = build_candidate(source, "0.5.0", archive)
            manifest, _, payload = read_archive(archive, digest)
            orphan = "content/skills/unlisted/workflow.md"
            payload[orphan] = b"unexpected"
            manifest["files"][orphan] = hashlib.sha256(payload[orphan]).hexdigest()
            with self.assertRaisesRegex(ValueError, "inventory differs"):
                write_archive(Path(directory) / "orphan.zip", manifest, payload)
            del payload["skills.lock.json"]
            del manifest["files"]["skills.lock.json"]
            with self.assertRaisesRegex(ValueError, "lock is missing"):
                write_archive(Path(directory) / "missing.zip", manifest, payload)

    def test_package_build_rejects_broken_and_escaping_links(self):
        payload = {"guidance/verify.md": b"[missing](missing.md)", "guidance/common.md": b"common"}
        with tempfile.TemporaryDirectory() as directory:
            for content in (b"[missing](missing.md)", b"[escape](../../outside.md)"):
                payload["guidance/verify.md"] = content
                self.manifest["files"] = {name: hashlib.sha256(data).hexdigest() for name, data in payload.items()}
                with self.assertRaisesRegex(ValueError, "Broken or escaping package link"):
                    write_archive(Path(directory) / "invalid.zip", self.manifest, payload)

    def test_install_is_repeatable_and_rejects_changed_version(self):
        payload = {"guidance/verify.md": b"verify", "guidance/common.md": b"common"}
        self.manifest["files"] = {name: hashlib.sha256(data).hexdigest() for name, data in payload.items()}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "package.zip"
            digest = write_archive(archive, self.manifest, payload)
            target = install_package(root, archive, digest)
            self.assertEqual(install_package(root, archive, digest), target)
            (target / "guidance" / "verify.md").write_bytes(b"local edit")
            with self.assertRaises(ValueError):
                install_package(root, archive, digest)
            self.assertEqual((target / "guidance" / "verify.md").read_bytes(), b"local edit")

    def test_same_version_with_different_manifest_is_rejected(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "first.zip"
            first_digest = build_candidate(source, "0.5.0", first)
            target = install_package(root, first, first_digest)
            original = (target / "manifest.json").read_bytes()
            manifest, _, payload = read_archive(first, first_digest)
            manifest["components"]["basic-harness/verify-change"]["requires"] = ["basic-harness/role-developer"]
            second = root / "second.zip"
            second_digest = write_archive(second, manifest, payload)
            self.assertNotEqual(first_digest, second_digest)
            with self.assertRaisesRegex(ValueError, "Existing package differs"):
                install_package(root, second, second_digest)
            self.assertEqual((target / "manifest.json").read_bytes(), original)

    def test_candidate_runs_from_archive_in_populated_project(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "package.zip"
            digest = build_candidate(source, "0.5.0", archive)
            project = root / "existing project"
            project.mkdir()
            instructions = project / "AGENTS.md"
            instructions.write_text("Existing instructions\n", encoding="utf-8")
            args = [sys.executable, str(archive), "preview", "--project", str(project),
                    "--archive", str(archive), "--manifest-sha256", digest,
                    "--component", "basic-harness/verify-change"]
            preview = subprocess.run(args, capture_output=True, text=True, check=True)
            self.assertIn("basic-harness/verify-change", preview.stdout)
            activation_json = preview.stdout.split("Proposed activation JSON:\n", 1)[1].split("Proposed activation change:", 1)[0]
            self.assertEqual(json.loads(activation_json)["manifestSha256"], digest)
            self.assertFalse((project / ".agents").exists())
            review = preview.stdout.split("Review SHA-256: ")[1].strip()
            args[2] = "install"
            args.extend(["--review-sha256", review])
            (project / ".agents").mkdir()
            (project / ".agents" / "basic-harness.json").write_text("{}", encoding="utf-8")
            stale = subprocess.run(args, capture_output=True, text=True)
            self.assertNotEqual(stale.returncode, 0)
            self.assertIn("changed since preview", stale.stderr)
            (project / ".agents" / "basic-harness.json").unlink()
            installed = subprocess.run(args, capture_output=True, text=True, check=True)
            self.assertIn("Installed package", installed.stdout)
            self.assertEqual(instructions.read_text(encoding="utf-8"), "Existing instructions\n")
            self.assertFalse((project / ".agents" / "basic-harness.json").exists())
            active = subprocess.run([sys.executable, str(archive), "active", "--project", str(project)],
                                    capture_output=True, text=True, check=True)
            self.assertIn("No active package components", active.stdout)
            activation = preview_package(archive, digest, ["basic-harness/verify-change"])["activation"]
            (project / ".agents" / "basic-harness.json").write_text(json.dumps(activation), encoding="utf-8")
            active = subprocess.run([sys.executable, str(archive), "active", "--project", str(project)],
                                    capture_output=True, text=True, check=True)
            self.assertIn("basic-harness/verify-change", active.stdout)
            self.assertNotIn("basic-harness/business-analysis", active.stdout)

    def test_activation_validates_pin_dependencies_and_installed_content(self):
        payload = {"guidance/verify.md": b"verify", "guidance/common.md": b"common"}
        self.manifest["files"] = {name: hashlib.sha256(data).hexdigest() for name, data in payload.items()}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "package.zip"
            digest = write_archive(archive, self.manifest, payload)
            self.assertEqual(active_components(root), {})
            target = install_package(root, archive, digest)
            activation = preview_package(archive, digest, ["basic-harness/verify-change"])["activation"]
            path = root / ".agents" / "basic-harness.json"
            path.write_text(json.dumps(activation), encoding="utf-8")
            active = active_components(root)
            self.assertEqual(active["basic-harness/verify-change"], target / "guidance" / "verify.md")
            extra = target / "unexpected.txt"
            extra.write_text("unexpected", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "inventory differs"):
                active_components(root)
            extra.unlink()
            activation["components"].remove("basic-harness/common")
            path.write_text(json.dumps(activation), encoding="utf-8")
            with self.assertRaises(ValueError):
                active_components(root)
            activation["components"].append("basic-harness/common")
            path.write_text(json.dumps(activation), encoding="utf-8")
            (target / "guidance" / "verify.md").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                active_components(root)

    def test_published_release_includes_and_verifies_package(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.multiple(harness_release, ROOT=root, SOURCE=source, DIST=root / "dist",
                                STATE=root / ".release-review.json"):
                with contextlib.redirect_stdout(io.StringIO()):
                    harness_release.publish("1.0.0", "Package release", consumer_package=True)
                    harness_release.publish("1.0.0", "Package release", consumer_package=True)
                release = root / "dist" / "1.0.0"
                manifest = harness_release.read_release(release)
                self.assertIn("consumerPackage", manifest)
                self.assertTrue((release / "basic-harness.zip").is_file())
                changelog = (release / "CHANGELOG.md").read_text(encoding="utf-8")
                self.assertIn("## Consumer package", changelog)
                self.assertIn(manifest["consumerPackage"]["archiveSha256"], changelog)
                self.assertIn("added: `basic-harness/verify-change`", changelog)
                (release / "basic-harness.zip").write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    harness_release.read_release(release)

    def test_release_cli_creates_independently_usable_package(self):
        repository = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree(repository / "src", root / "src")
            (root / "tools").mkdir()
            for name in ("harness_release.py", "build_harness_package.py", "harness_package.py", "consumer-guide.md"):
                shutil.copy2(repository / "tools" / name, root / "tools" / name)
            command = [sys.executable, "-B", str(root / "tools" / "harness_release.py"), "publish", "0.5.0",
                       "--notes", "Fixture release", "--consumer-package", "--user-facing-session"]
            published = subprocess.run(command, cwd=root, capture_output=True, text=True, check=True)
            release = root / "dist" / "0.5.0"
            record = json.loads((release / "manifest.json").read_text(encoding="utf-8"))["consumerPackage"]
            self.assertIn(record["manifestSha256"], published.stdout)
            archive = release / "basic-harness.zip"
            self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), record["archiveSha256"])
            project = root / "independent project"
            project.mkdir()
            result = subprocess.run([sys.executable, str(archive), "preview", "--project", str(project),
                                     "--archive", str(archive), "--manifest-sha256", record["manifestSha256"],
                                     "--component", "basic-harness/verify-change"],
                                    cwd=project, capture_output=True, text=True, check=True)
            self.assertIn("basic-harness/verify-change", result.stdout)

    def test_upgrade_and_rollback_preserve_project_configuration(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            project.mkdir()
            (project / ".agents").mkdir()
            protected = {"AGENTS.md": b"Project instructions\n",
                         ".agents/skills.lock.json": b'{"local": true}\n'}
            for name, content in protected.items():
                (project / name).write_bytes(content)
            first = root / "first.zip"
            first_digest = build_candidate(source, "0.5.0", first)
            old_pin = preview_package(first, first_digest, ["basic-harness/verify-change"])["activation"]
            install_package(project, first, first_digest)
            pin = project / ".agents" / "basic-harness.json"
            pin.write_text(json.dumps(old_pin), encoding="utf-8")
            self.assertEqual(list(active_components(project)), ["basic-harness/verify-change"])
            manifest, _, payload = read_archive(first, first_digest)
            manifest["version"] = "0.6.0"
            manifest["components"]["basic-harness/verify-change"]["requires"] = ["basic-harness/role-developer"]
            second = root / "second.zip"
            second_digest = write_archive(second, manifest, payload)
            new_pin = preview_package(second, second_digest, ["basic-harness/verify-change"])["activation"]
            self.assertIn("basic-harness/role-developer", new_pin["components"])
            new_preview = preview_package(second, second_digest, ["basic-harness/verify-change"])
            reviewed = review_digest(project, new_preview, pin.read_bytes())
            old_file = project / ".agents" / "vendor" / "basic-harness" / "0.5.0" / "content" / "skills" / ".custom" / "verify-change" / "workflow.md"
            original = old_file.read_bytes()
            old_file.write_bytes(b"changed")
            self.assertNotEqual(reviewed, review_digest(project, new_preview, pin.read_bytes()))
            old_file.write_bytes(original)
            self.assertEqual(reviewed, review_digest(project, new_preview, pin.read_bytes()))
            old_manifest, _, _ = read_archive(first, first_digest)
            changes = compare_components(old_manifest, old_pin["components"], manifest, new_pin["components"])
            self.assertEqual(changes["basic-harness/role-developer"]["status"], "added")
            self.assertEqual(changes["basic-harness/verify-change"]["newRequires"], ["basic-harness/role-developer"])
            install_package(project, second, second_digest)
            self.assertEqual(json.loads(pin.read_text(encoding="utf-8")), old_pin)
            pin.write_text(json.dumps(new_pin), encoding="utf-8")
            self.assertEqual(set(active_components(project)), set(new_pin["components"]))
            pin.write_text(json.dumps(old_pin), encoding="utf-8")
            self.assertEqual(list(active_components(project)), ["basic-harness/verify-change"])
            for name, content in protected.items():
                self.assertEqual((project / name).read_bytes(), content)

    def test_local_skill_and_role_collisions_affect_review(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "candidate.zip"
            digest = build_candidate(source, "0.5.0", archive)
            preview = preview_package(archive, digest, ["basic-harness/verify-change", "basic-harness/role-developer"])
            before = review_digest(root, preview, None)
            skill = root / ".agents" / "skills" / "my-skill" / "SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("---\nname: verify-change\ndescription: local\n---\n", encoding="utf-8")
            role = root / ".agents" / "agents" / "local.toml"
            role.parent.mkdir(parents=True)
            role.write_text('name = "developer"\n', encoding="utf-8")
            collisions = project_collisions(root, preview)
            self.assertEqual({item["component"] for item in collisions},
                             {"basic-harness/verify-change", "basic-harness/role-developer"})
            self.assertNotEqual(before, review_digest(root, preview, None))

    def test_skill_collision_name_must_come_from_frontmatter(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "candidate.zip"
            digest = build_candidate(source, "0.5.0", archive)
            preview = preview_package(archive, digest, ["basic-harness/verify-change"])
            skill = root / ".agents" / "skills" / "different" / "SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text("---\ndescription: local\n---\nname: verify-change\n", encoding="utf-8")
            self.assertEqual(project_collisions(root, preview), [])
            skill.write_text("---\nname: 'verify-change'\n---\n", encoding="utf-8")
            self.assertEqual(len(project_collisions(root, preview)), 1)

    def test_cli_preserves_populated_project_and_reports_collisions(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            project.mkdir()
            protected = {
                "AGENTS.md": b"Root rules\n",
                "sub/AGENTS.md": b"Nested rules\n",
                ".agents/skills.lock.json": b'{"skills": []}\n',
                ".agents/plans/local.md": b"Local plan\n",
                ".agents/skills/local/SKILL.md": b"---\nname: verify-change\n---\n",
                ".agents/agents/local.toml": b'name = "developer"\n',
                ".claude/settings.json": b'{"local": true}\n',
            }
            for name, content in protected.items():
                path = project / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            archive = root / "candidate.zip"
            digest = build_candidate(source, "0.5.0", archive)
            args = [sys.executable, str(archive), "preview", "--project", str(project),
                    "--archive", str(archive), "--manifest-sha256", digest,
                    "--component", "basic-harness/verify-change", "--component", "basic-harness/role-developer"]
            review = subprocess.run(args, capture_output=True, text=True, check=True)
            self.assertIn(".agents/skills/local/SKILL.md", review.stdout)
            self.assertIn(".agents/agents/local.toml", review.stdout)
            token = review.stdout.split("Review SHA-256: ")[1].strip()
            args[2] = "install"
            subprocess.run(args + ["--review-sha256", token], capture_output=True, text=True, check=True)
            args[2] = "preview"
            repeated = subprocess.run(args, capture_output=True, text=True, check=True)
            args[2] = "install"
            token = repeated.stdout.split("Review SHA-256: ")[1].strip()
            subprocess.run(args + ["--review-sha256", token], capture_output=True, text=True, check=True)
            manifest, _, payload = read_archive(archive, digest)
            manifest["version"] = "0.6.0"
            next_archive = root / "next.zip"
            next_digest = write_archive(next_archive, manifest, payload)
            conflict = project / ".agents" / "vendor" / "basic-harness" / "0.6.0" / "local.txt"
            conflict.parent.mkdir()
            conflict.write_bytes(b"unrelated files")
            next_args = [sys.executable, str(next_archive), "preview", "--project", str(project),
                         "--archive", str(next_archive), "--manifest-sha256", next_digest,
                         "--component", "basic-harness/verify-change", "--component", "basic-harness/role-developer"]
            next_review = subprocess.run(next_args, capture_output=True, text=True, check=True)
            token = next_review.stdout.split("Review SHA-256: ")[1].strip()
            next_args[2] = "install"
            rejected = subprocess.run(next_args + ["--review-sha256", token], capture_output=True, text=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertEqual(conflict.read_bytes(), b"unrelated files")
            for name, content in protected.items():
                self.assertEqual((project / name).read_bytes(), content)
            self.assertFalse((project / ".agents" / "basic-harness.json").exists())

    def test_preview_lists_executable_helpers_and_ignores_unselected_roles(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "candidate.zip"
            digest = build_candidate(source, "0.5.0", archive)
            preview = preview_package(archive, digest, ["basic-harness/file-checksums"])
            helpers = preview["executables"]["basic-harness/file-checksums"]
            self.assertEqual(len(helpers), 1)
            self.assertTrue(helpers[0].endswith("verify-skill-lock.ps1"))
            role = root / ".agents" / "agents" / "unrelated.toml"
            role.parent.mkdir(parents=True)
            role.write_text("not valid = [", encoding="utf-8")
            self.assertEqual(project_collisions(root, preview), [])

    def test_documented_cli_upgrade_rollback_and_deactivation(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project with spaces"
            project.mkdir()
            (project / "AGENTS.md").write_text("Existing rules\n", encoding="utf-8")
            first = root / "first.zip"
            first_digest = build_candidate(source, "0.5.0", first)
            manifest, _, payload = read_archive(first, first_digest)
            manifest["version"] = "0.6.0"
            manifest["components"]["basic-harness/verify-change"]["requires"] = ["basic-harness/role-developer"]
            second = root / "second.zip"
            second_digest = write_archive(second, manifest, payload)

            def commands(archive, digest):
                return [sys.executable, str(archive), "preview", "--project", str(project),
                        "--archive", str(archive), "--manifest-sha256", digest,
                        "--component", "basic-harness/verify-change"]

            first_command = commands(first, first_digest)
            first_preview = subprocess.run(first_command, capture_output=True, text=True, check=True)
            first_command[2] = "install"
            token = first_preview.stdout.split("Review SHA-256: ")[1].strip()
            subprocess.run(first_command + ["--review-sha256", token], capture_output=True, text=True, check=True)
            pin = project / ".agents" / "basic-harness.json"
            old_activation = preview_package(first, first_digest, ["basic-harness/verify-change"])["activation"]
            pin.write_text(json.dumps(old_activation), encoding="utf-8")
            second_command = commands(second, second_digest)
            second_preview = subprocess.run(second_command, capture_output=True, text=True, check=True)
            self.assertIn('"basic-harness/role-developer"', second_preview.stdout)
            self.assertIn("Component changes:", second_preview.stdout)
            token = second_preview.stdout.split("Review SHA-256: ")[1].strip()
            second_command[2] = "install"
            subprocess.run(second_command + ["--review-sha256", token], capture_output=True, text=True, check=True)
            new_activation = preview_package(second, second_digest, ["basic-harness/verify-change"])["activation"]
            pin.write_text(json.dumps(new_activation), encoding="utf-8")
            active_args = [sys.executable, str(second), "active", "--project", str(project)]
            active = subprocess.run(active_args, capture_output=True, text=True, check=True)
            self.assertIn("basic-harness/role-developer", active.stdout)
            pin.write_text(json.dumps(old_activation), encoding="utf-8")
            active_args[1] = str(first)
            rolled_back = subprocess.run(active_args, capture_output=True, text=True, check=True)
            self.assertIn("basic-harness/verify-change", rolled_back.stdout)
            self.assertNotIn("basic-harness/role-developer", rolled_back.stdout)
            pin.unlink()
            inactive = subprocess.run(active_args, capture_output=True, text=True, check=True)
            self.assertIn("No active package components", inactive.stdout)
            self.assertEqual((project / "AGENTS.md").read_text(encoding="utf-8"), "Existing rules\n")

    @unittest.skipUnless(os.name == "nt", "Windows rename failure fixture")
    def test_interrupted_promotion_leaves_previous_version_usable_and_retries(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "old.zip"
            old_digest = build_candidate(source, "0.5.0", old)
            old_target = install_package(root, old, old_digest)
            new = root / "new.zip"
            new_digest = build_candidate(source, "0.6.0", new)
            with patch("harness_package.os.rename", side_effect=OSError("interrupted")):
                with self.assertRaises(OSError):
                    install_package(root, new, new_digest)
            self.assertTrue((old_target / "manifest.json").is_file())
            self.assertFalse((old_target.parent / "0.6.0").exists())
            self.assertFalse(list(old_target.parent.glob(".stage-*")))
            self.assertTrue(install_package(root, new, new_digest).is_dir())

    def test_unrelated_existing_version_is_preserved(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "package.zip"
            digest = build_candidate(source, "0.5.0", archive)
            target = root / ".agents" / "vendor" / "basic-harness" / "0.5.0"
            target.mkdir(parents=True)
            local = target / "local.txt"
            local.write_bytes(b"local")
            with self.assertRaises(ValueError):
                install_package(root, archive, digest)
            self.assertEqual(local.read_bytes(), b"local")

    def test_review_is_rechecked_after_staging(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "candidate.zip"
            digest = build_candidate(source, "0.5.0", archive)
            preview = preview_package(archive, digest, ["basic-harness/verify-change"])
            reviewed = review_digest(root, preview, None)
            real_stage = harness_package.stage_install

            def change_activation(*args):
                stage, target = real_stage(*args)
                (root / ".agents" / "basic-harness.json").write_text("{}", encoding="utf-8")
                return stage, target

            with patch("harness_package.stage_install", side_effect=change_activation):
                with self.assertRaisesRegex(ValueError, "changed during installation"):
                    install_package(root, archive, digest, (preview, reviewed))
            parent = root / ".agents" / "vendor" / "basic-harness"
            self.assertFalse((parent / "0.5.0").exists())
            self.assertFalse(list(parent.glob(".stage-*")))

    def test_retry_after_process_exit_leaves_prior_activation_usable(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "first.zip"
            digest = build_candidate(source, "0.5.0", first)
            old_target = install_package(root, first, digest)
            pin = root / ".agents" / "basic-harness.json"
            pin.write_text(json.dumps(preview_package(first, digest, ["basic-harness/verify-change"])["activation"]),
                           encoding="utf-8")
            second = root / "second.zip"
            next_digest = build_candidate(source, "0.6.0", second)
            code = ("import os,sys; sys.path.insert(0,sys.argv[1]); "
                    "from harness_package import stage_install; "
                    "stage_install(sys.argv[2],sys.argv[3],sys.argv[4]); os._exit(42)")
            child = subprocess.run([sys.executable, "-B", "-c", code, str(Path(__file__).resolve().parent),
                                    str(root), str(second), next_digest], capture_output=True)
            self.assertEqual(child.returncode, 42)
            self.assertEqual(list(active_components(root)), ["basic-harness/verify-change"])
            self.assertTrue(old_target.is_dir())
            parent = old_target.parent
            self.assertFalse((parent / "0.6.0").exists())
            self.assertEqual(len(list(parent.glob(".stage-*"))), 1)
            self.assertTrue(install_package(root, second, next_digest).is_dir())
            self.assertEqual(list(active_components(root)), ["basic-harness/verify-change"])

    @unittest.skipUnless(os.name == "nt", "Windows junction fixture")
    def test_install_rejects_junction_in_package_path(self):
        source = Path(__file__).resolve().parent.parent / "src"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            (project / ".agents").mkdir(parents=True)
            outside = root / "outside"
            outside.mkdir()
            junction = project / ".agents" / "vendor"
            environment = os.environ.copy()
            environment["HARNESS_TEST_JUNCTION"] = str(junction)
            environment["HARNESS_TEST_TARGET"] = str(outside)
            create = ["powershell", "-NoProfile", "-Command",
                      "New-Item -ItemType Junction -Path $env:HARNESS_TEST_JUNCTION -Target $env:HARNESS_TEST_TARGET -ErrorAction Stop | Out-Null"]
            subprocess.run(create, env=environment, capture_output=True, text=True, check=True)
            try:
                archive = root / "candidate.zip"
                digest = build_candidate(source, "0.5.0", archive)
                with self.assertRaisesRegex(ValueError, "Linked package path"):
                    install_package(project, archive, digest)
                self.assertEqual(list(outside.iterdir()), [])
            finally:
                junction.rmdir()


if __name__ == "__main__":
    unittest.main()
