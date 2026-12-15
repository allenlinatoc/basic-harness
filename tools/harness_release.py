"""Validate and publish a copy-ready harness using Python 3.11 or later."""

import argparse
import base64
from contextlib import contextmanager
import hashlib
import json
import os
import re
import shutil
import tempfile
import tomllib
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "src"
DIST = ROOT / "dist"
STATE = ROOT / ".release-review.json"
ALLOWED = {
    "AGENTS.md", "CLAUDE.md", "GEMINI.md", "README.md",
    ".agents/instructions/README.md", ".agents/instructions/project-workflow.md",
    ".agents/instructions/artifact-storage.md", ".agents/instructions/agent-routing.md",
    ".agents/instructions/code-navigation.md", ".agents/agents/business-analyst.toml",
    ".agents/agents/solution-architect.toml", ".agents/agents/developer.toml",
    ".agents/agents/qa-engineer.toml", ".agents/skills/.custom/verify-change/SKILL.md",
    ".agents/skills/.custom/business-analysis/SKILL.md",
    ".agents/skills/.custom/solution-architecture/SKILL.md",
    ".agents/skills/.custom/codex-role-config/SKILL.md",
    ".agents/skills/.custom/file-checksums/SKILL.md",
    ".agents/skills/.custom/file-checksums/tools/verify-skill-lock.ps1",
    ".agents/skills/.custom/web-caching/SKILL.md",
    ".agents/skills/.custom/web-caching/tools/cache-common.ps1",
    ".agents/skills/.custom/web-caching/tools/find-cached-page.ps1",
    ".agents/skills/.custom/web-caching/tools/remove-obsolete-cache.ps1",
    ".agents/skills.lock.json", ".agents/templates/plan.md",
    ".agents/templates/requirements.md", ".agents/templates/architecture.md",
    ".agents/templates/design.md", ".agents/templates/adr.md",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@contextmanager
def command_lock():
    lock_path = ROOT / ".release-command.lock"
    with lock_path.open("a+b") as stream:
        if stream.seek(0, os.SEEK_END) == 0:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise RuntimeError("Another release command is running") from error
        else:
            import fcntl
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise RuntimeError("Another release command is running") from error
        try:
            yield
        finally:
            if os.name == "nt":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def read_json(path: Path) -> dict:
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key in {path}: {key}")
            result[key] = value
        return result

    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)


def relative_path(value: str) -> bool:
    path = PurePosixPath(value)
    return bool(value) and not path.is_absolute() and ".." not in path.parts and "\\" not in value and ":" not in value


def inventory(root: Path, allowed: set[str]) -> dict[str, str]:
    if any(not relative_path(name) for name in allowed) or len({name.casefold() for name in allowed}) != len(allowed):
        raise ValueError("Payload paths must be unique, relative, and portable")
    files = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"Links are not supported in the payload: {path}")
        if path.is_file():
            relative = path.relative_to(root).as_posix()
            files[relative] = digest(path.read_bytes())
    if set(files) != allowed:
        raise ValueError(f"Payload differs from allowlist: {sorted(set(files) ^ allowed)}")
    return dict(sorted(files.items()))


def validate(root: Path, allowed: set[str] | None = None) -> dict[str, str]:
    if allowed is None:
        allowed = ALLOWED
    files = inventory(root, allowed)
    for path in (root / ".agents/agents").glob("*.toml"):
        with path.open("rb") as stream:
            role = tomllib.load(stream)
        for field in ("name", "description", "developer_instructions"):
            if not isinstance(role.get(field), str) or not role[field].strip():
                raise ValueError(f"Invalid {field} in {path}")
        if role["name"] != path.stem:
            raise ValueError(f"Role name differs from filename: {path}")
    lock = read_json(root / ".agents/skills.lock.json")
    skill_names = set()
    skill_paths = set()
    for skill in lock["skills"]:
        skill_path = skill["source"]["path"]
        if not relative_path(skill_path) or skill_path.casefold() in skill_paths or skill["name"].casefold() in skill_names:
            raise ValueError("Skill names and paths must be unique and confined to the skills directory")
        skill_paths.add(skill_path.casefold())
        skill_names.add(skill["name"].casefold())
        skill_root = root / ".agents/skills" / skill_path
        actual = {p.relative_to(skill_root).as_posix(): digest(p.read_bytes())
                  for p in skill_root.rglob("*") if p.is_file()}
        expected = {item["path"]: item["sha256"] for item in skill["files"]}
        if len(expected) != len(skill["files"]) or any(not relative_path(name) for name in expected):
            raise ValueError(f"Duplicate or invalid skill file path: {skill['name']}")
        lines = "".join(f"{value}  {name}\n" for name, value in sorted(actual.items()))
        if actual != expected or digest(lines.encode()) != skill["folderSha256"]:
            raise ValueError(f"Skill lock mismatch: {skill['name']}")
        content = (skill_root / "SKILL.md").read_text(encoding="utf-8")
        if not content.startswith("---\n") or f"name: {skill['name']}\n" not in content:
            raise ValueError(f"Invalid skill frontmatter: {skill['name']}")
    installed = {p.parent.relative_to(root / ".agents/skills").as_posix()
                 for p in (root / ".agents/skills").rglob("SKILL.md")}
    if installed != {item["source"]["path"] for item in lock["skills"]}:
        raise ValueError("Skill inventory differs from lock")
    for path in root.rglob("*.md"):
        content = path.read_text(encoding="utf-8")
        for link in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", content):
            parsed = urlsplit(link)
            if parsed.scheme in {"https", "http", "mailto"}:
                continue
            if parsed.scheme or parsed.netloc:
                raise ValueError(f"Unsupported link in {path}: {link}")
            target = (path.parent / unquote(parsed.path)).resolve()
            if not target.is_relative_to(root.resolve()):
                raise ValueError(f"Link escapes payload in {path}: {link}")
            if not target.exists():
                raise ValueError(f"Broken link in {path}: {link}")
    return files


def read_release(path: Path) -> dict:
    manifest = read_json(path / "manifest.json")
    if manifest.get("version") != path.name or manifest.get("formatVersion") != 1:
        raise ValueError(f"Invalid release manifest: {path}")
    if manifest["files"] != validate(path / "harness", set(manifest["files"])):
        raise ValueError(f"Release manifest mismatch: {path}")
    package = manifest.get("consumerPackage")
    if package is not None:
        from harness_package import read_archive

        archive = path / "basic-harness.zip"
        if not isinstance(package, dict) or set(package) != {"archiveSha256", "manifestSha256"}:
            raise ValueError(f"Invalid consumer package record: {path}")
        if archive.is_symlink() or digest(archive.read_bytes()) != package["archiveSha256"]:
            raise ValueError(f"Consumer package archive mismatch: {path}")
        package_manifest, _, _ = read_archive(archive, package["manifestSha256"])
        if package_manifest["version"] != path.name:
            raise ValueError(f"Consumer package version mismatch: {path}")
    return manifest


def reconcile() -> dict:
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"releases": {}}
    DIST.mkdir(exist_ok=True)
    for path in DIST.iterdir():
        if not path.is_dir() or not re.fullmatch(r"\d+\.\d+\.\d+", path.name):
            continue
        read_release(path)
        manifest_hash = digest((path / "manifest.json").read_bytes())
        previous = state["releases"].get(path.name)
        if previous and previous["manifestSha256"] != manifest_hash:
            raise ValueError(f"Published manifest changed: {path.name}")
        if not previous:
            state["releases"][path.name] = {"manifestSha256": manifest_hash, "decision": "pending"}
    data = json.dumps(state, indent=2) + "\n"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=ROOT, delete=False) as stream:
        stream.write(data)
        temporary = stream.name
    os.replace(temporary, STATE)
    return state


def publish(version: str, notes: str, consumer_package: bool = False) -> None:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Version must be numeric major.minor.patch")
    if not notes.strip():
        raise ValueError("Release notes are required")
    reconcile()
    files = validate(SOURCE)
    DIST.mkdir(exist_ok=True)
    destination = DIST / version
    if destination.exists():
        existing = read_release(destination)
        if existing["files"] != files or consumer_package != ("consumerPackage" in existing):
            raise ValueError("Version already exists with different content")
        if consumer_package:
            from build_harness_package import build_candidate

            with tempfile.TemporaryDirectory(prefix=".package-check-", dir=DIST) as temporary:
                package_path = Path(temporary) / "candidate.zip"
                package_digest = build_candidate(SOURCE, version, package_path)
                if (package_digest != existing["consumerPackage"]["manifestSha256"]
                        or digest(package_path.read_bytes()) != existing["consumerPackage"]["archiveSha256"]):
                    raise ValueError("Version already exists with different package content")
        print(f"Existing release {version} is unchanged; review remains pending.")
        preview(version)
        return
    releases = [p for p in DIST.iterdir() if p.is_dir() and re.fullmatch(r"\d+\.\d+\.\d+", p.name)]
    previous = max(releases, key=lambda p: tuple(map(int, p.name.split('.')))) if releases else None
    if previous and tuple(map(int, version.split('.'))) <= tuple(map(int, previous.name.split('.'))):
        raise ValueError("New version must be greater than the latest release")
    old = read_release(previous)["files"] if previous else {}
    changes = [("added", name) for name in files.keys() - old.keys()]
    changes += [("changed", name) for name in files.keys() & old.keys() if files[name] != old[name]]
    changes += [("removed", name) for name in old.keys() - files.keys()]
    manifest = {"formatVersion": 1, "version": version, "files": files}
    with tempfile.TemporaryDirectory(prefix=".release-", dir=DIST) as temp:
        candidate = Path(temp) / version
        shutil.copytree(SOURCE, candidate / "harness")
        if validate(candidate / "harness") != files:
            raise ValueError("Source changed while building release")
        if consumer_package:
            from build_harness_package import build_candidate

            archive = candidate / "basic-harness.zip"
            package_digest = build_candidate(candidate / "harness", version, archive)
            manifest["consumerPackage"] = {"archiveSha256": digest(archive.read_bytes()),
                                           "manifestSha256": package_digest}
        (candidate / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        changelog = f"# Release {version}\n\n{notes.strip()}\n\n## Files\n\n"
        changelog += "".join(f"- {kind}: `{name}`\n" for kind, name in sorted(changes))
        if consumer_package:
            from harness_package import compare_components, read_archive

            current_package, _, _ = read_archive(archive, package_digest)
            prior_package = None
            for prior in sorted(releases, key=lambda p: tuple(map(int, p.name.split('.'))), reverse=True):
                prior_record = read_release(prior).get("consumerPackage")
                if prior_record:
                    prior_package, _, _ = read_archive(prior / "basic-harness.zip", prior_record["manifestSha256"])
                    break
            changelog += "\n## Consumer package\n\n"
            changelog += f"Archive SHA-256: `{manifest['consumerPackage']['archiveSha256']}`\n\n"
            changelog += f"Manifest SHA-256: `{package_digest}`\n\n"
            if prior_package is None:
                for name in sorted(current_package["components"]):
                    changelog += f"- added: `{name}`\n"
            else:
                component_changes = compare_components(prior_package, list(prior_package["components"]),
                                                       current_package, list(current_package["components"]))
                for name, change in component_changes.items():
                    changelog += f"- {change['status']}: `{name}`\n"
                    if change.get("oldRequires") != change.get("newRequires"):
                        changelog += f"  - dependencies: `{change['oldRequires']}` -> `{change['newRequires']}`\n"
                    if change.get("oldEntry") != change.get("newEntry"):
                        changelog += f"  - entry: `{change['oldEntry']}` -> `{change['newEntry']}`\n"
                    for file in change.get("changedFiles", []):
                        changelog += f"  - changed file: `{file}`\n"
                if not component_changes:
                    changelog += "No component changes.\n"
        (candidate / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
        os.rename(candidate, destination)
    reconcile()
    preview(version)


def preview(version: str) -> None:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Version must be numeric major.minor.patch")
    state = reconcile()
    release = DIST / version
    manifest = read_release(release)
    manifest_hash = digest((release / "manifest.json").read_bytes())
    print(f"Release {version}, manifest SHA-256 {manifest_hash}")
    if "consumerPackage" in manifest:
        print(f"Consumer package archive SHA-256: {manifest['consumerPackage']['archiveSha256']}")
        print(f"Consumer package manifest SHA-256: {manifest['consumerPackage']['manifestSha256']}")
    print(f"Review decision: {state['releases'][version]['decision']}")
    print((release / "CHANGELOG.md").read_text(encoding="utf-8"))
    print("Live harness preview (existing files require review):")
    for name, sha in manifest["files"].items():
        target = ROOT / name
        current = digest(target.read_bytes()) if target.is_file() and not target.is_symlink() else None
        baseline = state.get("baselines", {}).get(name)
        if not target.exists():
            status = "add" if not baseline else "locally removed; review"
        elif current == sha:
            status = "unchanged"
        elif baseline and current == baseline["installedSha256"]:
            status = "upstream change; review"
        elif baseline:
            status = "local changes; review merge"
        else:
            status = "review existing"
        if name == "README.md":
            status = "local contributor documentation; preserve"
        print(f"  {status}: {name}")
    for name in sorted(removed_paths(version, manifest, state)):
        print(f"  review upstream removal: {name}")
    print("Request a decision on this manifest: adopt all eligible changes, select changes, defer, or decline.")
    print("Review and merge existing files individually before applying changes to the live harness.")


def removed_paths(version: str, manifest: dict, state: dict | None = None) -> set[str]:
    current = tuple(map(int, version.split(".")))
    previously_adopted = set()
    if state is not None:
        previously_adopted = {name for name, baseline in state.get("baselines", {}).items()
                              if baseline.get("upstreamSha256") is not None}
    older = [p for p in DIST.iterdir() if p.is_dir()
             and re.fullmatch(r"\d+\.\d+\.\d+", p.name)
             and tuple(map(int, p.name.split("."))) < current]
    previous_files = set()
    if older:
        previous = max(older, key=lambda p: tuple(map(int, p.name.split("."))))
        previous_files = set(read_release(previous)["files"])
    return (previous_files | previously_adopted) - set(manifest["files"])


def record_decision(version: str, manifest_hash: str, decision: str, paths: list[str],
                    snapshot_path: Path | None = None, snapshot_hash: str | None = None) -> None:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Version must be numeric major.minor.patch")
    state = reconcile()
    entry = state["releases"][version]
    if entry["manifestSha256"] != manifest_hash:
        raise ValueError("Decision does not match the published manifest")
    if decision not in {"approved", "deferred", "declined"}:
        raise ValueError("Invalid decision")
    manifest = read_release(DIST / version)
    eligible = set(manifest["files"]) | removed_paths(version, manifest, state)
    if len(paths) != len(set(paths)) or not set(paths).issubset(eligible):
        raise ValueError("Selected paths must be distinct release payload or removed paths")
    if decision == "approved" and not paths:
        raise ValueError("Approval requires an explicit list of reviewed paths")
    if decision != "approved" and paths:
        raise ValueError("Deferred or declined decisions cannot select paths")
    approved_entries = {}
    if decision == "approved":
        if snapshot_path is None or snapshot_hash is None or digest(snapshot_path.read_bytes()) != snapshot_hash:
            raise ValueError("Approval requires the reviewed snapshot and its SHA-256")
        verify_snapshot(snapshot_path)
        snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        if snapshot["version"] != version or snapshot["manifestSha256"] != manifest_hash:
            raise ValueError("Snapshot does not match the release")
        approved_entries = {item["path"]: item for item in snapshot["entries"] if item["path"] in paths}
        if set(approved_entries) != set(paths):
            raise ValueError("Selected paths must be present in the reviewed snapshot")
    elif snapshot_path is not None or snapshot_hash is not None:
        raise ValueError("Snapshots apply only to approval decisions")
    entry["decision"] = decision
    entry["approvedPaths"] = sorted(paths)
    entry["approvedSnapshotSha256"] = snapshot_hash
    entry["approvedEntries"] = approved_entries
    entry.setdefault("appliedPaths", [])
    entry.setdefault("decisionHistory", []).append({"decision": decision, "paths": sorted(paths),
                                                    "snapshotSha256": snapshot_hash})
    data = json.dumps(state, indent=2) + "\n"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=ROOT, delete=False) as stream:
        stream.write(data)
        temporary = stream.name
    os.replace(temporary, STATE)


def record_applied(version: str, manifest_hash: str, path: str, installed_hash: str) -> None:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Version must be numeric major.minor.patch")
    state = reconcile()
    entry = state["releases"][version]
    if entry["manifestSha256"] != manifest_hash or entry["decision"] != "approved":
        raise ValueError("The release and manifest must have an approved decision")
    if path not in entry["approvedPaths"]:
        raise ValueError("This path was not approved")
    approved = entry.get("approvedEntries", {}).get(path)
    if approved is None or approved["afterSha256"] != (None if installed_hash == "removed" else installed_hash):
        raise ValueError("Installed content differs from the approved snapshot")
    manifest = read_release(DIST / version)
    target = ROOT / path
    if target.is_symlink() or any(parent.is_symlink() for parent in target.parents if parent != ROOT.parent):
        raise ValueError("Cannot record adoption through a link")
    if installed_hash == "removed":
        if path not in removed_paths(version, manifest, state) or target.exists():
            raise ValueError("Removal must be an approved upstream removal and absent locally")
        installed = None
    else:
        if not target.is_file() or digest(target.read_bytes()) != installed_hash:
            raise ValueError("Installed file does not match the reviewed hash")
        installed = installed_hash
    entry["appliedPaths"] = sorted(set(entry.get("appliedPaths", [])) | {path})
    state.setdefault("baselines", {})[path] = {
        "version": version, "upstreamSha256": manifest["files"].get(path),
        "installedSha256": installed,
    }
    data = json.dumps(state, indent=2) + "\n"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=ROOT, delete=False) as stream:
        stream.write(data)
        temporary = stream.name
    os.replace(temporary, STATE)


def supersede_older(version: str, manifest_hash: str) -> None:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Version must be numeric major.minor.patch")
    state = reconcile()
    replacement = state["releases"][version]
    if (replacement["manifestSha256"] != manifest_hash or replacement["decision"] != "approved"
            or not replacement.get("approvedPaths")
            or set(replacement["approvedPaths"]) != set(replacement.get("appliedPaths", []))):
        raise ValueError("The replacement release must be approved and fully applied")
    current = tuple(map(int, version.split(".")))
    for older, entry in state["releases"].items():
        if tuple(map(int, older.split("."))) < current and entry["decision"] == "pending":
            entry["decision"] = "superseded"
            entry["supersededBy"] = version
            entry.setdefault("decisionHistory", []).append({"decision": "superseded", "replacement": version})
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=ROOT, delete=False) as stream:
        json.dump(state, stream, indent=2)
        stream.write("\n")
        temporary = stream.name
    os.replace(temporary, STATE)


def apply_approved(version: str, manifest_hash: str, path: str) -> None:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Version must be numeric major.minor.patch")
    state = reconcile()
    entry = state["releases"][version]
    if entry["decision"] != "approved" or entry["manifestSha256"] != manifest_hash:
        raise ValueError("The release and manifest must have an approved decision")
    change = entry.get("approvedEntries", {}).get(path)
    if path not in entry["approvedPaths"] or change is None:
        raise ValueError("This path was not approved")
    manifest = read_release(DIST / version)
    if path not in set(manifest["files"]) | removed_paths(version, manifest, state):
        raise ValueError("Path is not in the release or its removals")
    target = ROOT / path
    if target.is_symlink() or any(parent.is_symlink() for parent in target.parents if parent != ROOT.parent):
        raise ValueError("Cannot apply through a link")
    if target.exists() and not target.is_file():
        raise ValueError("Target is not a regular file")
    before = target.read_bytes() if target.exists() else None
    current = digest(before) if before is not None else None
    recovery = ROOT / ".release-recovery" / version
    if not recovery.resolve().is_relative_to(ROOT.resolve()):
        raise ValueError("Recovery directory escapes the project")
    recovery.mkdir(parents=True, exist_ok=True)
    journal = recovery / (digest(path.encode("utf-8")) + ".json")
    if journal.exists():
        saved = read_json(journal)
        if saved["path"] != path or saved["manifestSha256"] != manifest_hash or saved["change"] != change:
            raise ValueError("Recovery record differs from approved change")
        encoded = saved["beforeBase64"]
        recovered_hash = digest(base64.b64decode(encoded, validate=True)) if encoded is not None else None
        if recovered_hash != change["beforeSha256"]:
            raise ValueError("Recovery record does not match the reviewed original")
    elif current == change["beforeSha256"]:
        saved = {"path": path, "manifestSha256": manifest_hash, "change": change,
                 "beforeBase64": base64.b64encode(before).decode("ascii") if before is not None else None,
                 "previousBaseline": state.get("baselines", {}).get(path)}
        with journal.open("x", encoding="utf-8") as stream:
            json.dump(saved, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
    else:
        raise ValueError("Live file changed after review")
    if current == change["afterSha256"] and current != change["beforeSha256"]:
        record_applied(version, manifest_hash, path, current if current is not None else "removed")
        return
    if current != change["beforeSha256"]:
        raise ValueError("Live file changed after review")
    if change["origin"] == "remove":
        if target.exists():
            target.unlink()
        installed = "removed"
    else:
        candidate = (ROOT / "adoption" / version / path if change["origin"] == "merge"
                     else DIST / version / "harness" / path)
        if candidate.is_symlink() or not candidate.is_file():
            raise ValueError("Approved content is unavailable")
        content = candidate.read_bytes()
        if digest(content) != change["afterSha256"]:
            raise ValueError("Approved content changed after review")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
            staged = Path(stream.name)
        try:
            if before is None:
                if os.name == "nt":
                    os.rename(staged, target)
                else:
                    os.link(staged, target)
            else:
                if not target.is_file() or digest(target.read_bytes()) != change["beforeSha256"]:
                    raise ValueError("Live file changed during application")
                os.replace(staged, target)
        finally:
            staged.unlink(missing_ok=True)
        installed = change["afterSha256"]
    record_applied(version, manifest_hash, path, installed)


def restore_applied(version: str, manifest_hash: str, path: str) -> None:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Version must be numeric major.minor.patch")
    state = reconcile()
    entry = state["releases"][version]
    if entry["manifestSha256"] != manifest_hash or path not in entry.get("appliedPaths", []):
        raise ValueError("No matching recorded application to restore")
    change = entry["approvedEntries"][path]
    baseline = state.get("baselines", {}).get(path)
    if not baseline or baseline["version"] != version or baseline["installedSha256"] != change["afterSha256"]:
        raise ValueError("A later adoption or changed baseline prevents restoration")
    target = ROOT / path
    if target.is_symlink() or any(parent.is_symlink() for parent in target.parents if parent != ROOT.parent):
        raise ValueError("Cannot restore through a link")
    journal = ROOT / ".release-recovery" / version / (digest(path.encode("utf-8")) + ".json")
    if not journal.resolve().is_relative_to(ROOT.resolve()) or not journal.is_file():
        raise ValueError("Recovery record is unavailable")
    saved = read_json(journal)
    if saved["path"] != path or saved["manifestSha256"] != manifest_hash or saved["change"] != change:
        raise ValueError("Recovery record differs from approved change")
    encoded = saved["beforeBase64"]
    original = base64.b64decode(encoded, validate=True) if encoded is not None else None
    if (digest(original) if original is not None else None) != change["beforeSha256"]:
        raise ValueError("Recovery record does not match the reviewed original")
    current = digest(target.read_bytes()) if target.is_file() else None
    if target.exists() and not target.is_file():
        raise ValueError("Target is not a regular file")
    if current != change["afterSha256"] and current != change["beforeSha256"]:
        raise ValueError("Live file has changed since application")
    if current != change["beforeSha256"]:
        if original is None:
            target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
                stream.write(original)
                stream.flush()
                os.fsync(stream.fileno())
                staged = Path(stream.name)
            try:
                if current is None:
                    if os.name == "nt":
                        os.rename(staged, target)
                    else:
                        os.link(staged, target)
                else:
                    os.replace(staged, target)
            finally:
                staged.unlink(missing_ok=True)
    previous = saved.get("previousBaseline")
    if previous is None:
        state["baselines"].pop(path, None)
    else:
        state["baselines"][path] = previous
    entry["appliedPaths"].remove(path)
    entry.setdefault("restoredPaths", []).append(path)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=ROOT, delete=False) as stream:
        json.dump(state, stream, indent=2)
        stream.write("\n")
        temporary = stream.name
    os.replace(temporary, STATE)


def restore_applied_set(version: str, manifest_hash: str) -> None:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Version must be numeric major.minor.patch")
    state = reconcile()
    entry = state["releases"][version]
    if entry["manifestSha256"] != manifest_hash:
        raise ValueError("Manifest does not match the release")
    paths = entry.get("appliedPaths", [])
    for path in paths:
        change = entry["approvedEntries"][path]
        baseline = state.get("baselines", {}).get(path)
        if not baseline or baseline["version"] != version or baseline["installedSha256"] != change["afterSha256"]:
            raise ValueError(f"A later adoption or changed baseline prevents restoration: {path}")
        target = ROOT / path
        if target.is_symlink() or any(parent.is_symlink() for parent in target.parents if parent != ROOT.parent):
            raise ValueError(f"Cannot restore through a link: {path}")
        if target.exists() and not target.is_file():
            raise ValueError(f"Target is not a regular file: {path}")
        current = digest(target.read_bytes()) if target.exists() else None
        if current not in (change["beforeSha256"], change["afterSha256"]):
            raise ValueError(f"Live file has changed since application: {path}")
        journal = ROOT / ".release-recovery" / version / (digest(path.encode("utf-8")) + ".json")
        if not journal.resolve().is_relative_to(ROOT.resolve()) or not journal.is_file():
            raise ValueError(f"Recovery record is unavailable: {path}")
        saved = read_json(journal)
        encoded = saved["beforeBase64"]
        original_hash = digest(base64.b64decode(encoded, validate=True)) if encoded is not None else None
        if (saved["path"] != path or saved["manifestSha256"] != manifest_hash
                or saved["change"] != change or original_hash != change["beforeSha256"]):
            raise ValueError(f"Invalid recovery record: {path}")
    ordered = sorted(paths, key=lambda name: (name == ".agents/skills.lock.json", name))
    for path in ordered:
        restore_applied(version, manifest_hash, path)


def apply_approved_set(version: str, manifest_hash: str) -> None:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Version must be numeric major.minor.patch")
    state = reconcile()
    entry = state["releases"][version]
    if entry["decision"] != "approved" or entry["manifestSha256"] != manifest_hash:
        raise ValueError("The release and manifest must have an approved decision")
    manifest = read_release(DIST / version)
    paths = entry["approvedPaths"]
    for path in paths:
        change = entry["approvedEntries"][path]
        target = ROOT / path
        if target.is_symlink() or any(parent.is_symlink() for parent in target.parents if parent != ROOT.parent):
            raise ValueError(f"Cannot apply through a link: {path}")
        if target.exists() and not target.is_file():
            raise ValueError(f"Target is not a regular file: {path}")
        current = digest(target.read_bytes()) if target.exists() else None
        journal = ROOT / ".release-recovery" / version / (digest(path.encode("utf-8")) + ".json")
        if not journal.resolve().is_relative_to(ROOT.resolve()):
            raise ValueError(f"Recovery record escapes the project: {path}")
        if journal.exists():
            saved = read_json(journal)
            encoded = saved["beforeBase64"]
            original = digest(base64.b64decode(encoded, validate=True)) if encoded is not None else None
            if (saved["path"] != path or saved["manifestSha256"] != manifest_hash
                    or saved["change"] != change or original != change["beforeSha256"]):
                raise ValueError(f"Invalid recovery record: {path}")
        expected = change["afterSha256"] if path in entry.get("appliedPaths", []) else change["beforeSha256"]
        interrupted = journal.is_file() and current == change["afterSha256"]
        if current != expected and not interrupted:
            raise ValueError(f"Live file changed after review: {path}")
        if change["origin"] != "remove":
            candidate = (ROOT / "adoption" / version / path if change["origin"] == "merge"
                         else DIST / version / "harness" / path)
            if candidate.is_symlink() or not candidate.is_file() or digest(candidate.read_bytes()) != change["afterSha256"]:
                raise ValueError(f"Approved content changed or unavailable: {path}")
        if change["upstreamSha256"] != manifest["files"].get(path):
            raise ValueError(f"Approved source differs from release: {path}")
    ordered = sorted(paths, key=lambda name: (name == ".agents/skills.lock.json", name))
    for path in ordered:
        if path not in entry.get("appliedPaths", []):
            apply_approved(version, manifest_hash, path)


def create_snapshot(version: str, paths: list[str], merged: list[str], output: Path) -> str:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Version must be numeric major.minor.patch")
    state = reconcile()
    manifest = read_release(DIST / version)
    eligible = set(manifest["files"]) | removed_paths(version, manifest, state)
    if not paths or len(paths) != len(set(paths)) or not set(paths).issubset(eligible):
        raise ValueError("Select distinct paths from the release or its removals")
    if len(merged) != len(set(merged)) or not set(merged).issubset(paths):
        raise ValueError("Merged paths must be distinct selected paths")
    entries = []
    for name in sorted(paths):
        target = ROOT / name
        if target.is_symlink() or any(parent.is_symlink() for parent in target.parents if parent != ROOT.parent):
            raise ValueError(f"Cannot review a linked target: {name}")
        if target.exists() and not target.is_file():
            raise ValueError(f"Target is not a file: {name}")
        before = digest(target.read_bytes()) if target.exists() else None
        if name in merged:
            candidate = ROOT / "adoption" / version / name
            if candidate.is_symlink() or not candidate.is_file():
                raise ValueError(f"Missing regular proposed merge: {name}")
            after = digest(candidate.read_bytes())
            origin = "merge"
        elif name in manifest["files"]:
            after = manifest["files"][name]
            origin = "release"
        else:
            after = None
            origin = "remove"
        entries.append({"path": name, "beforeSha256": before, "afterSha256": after,
                        "origin": origin, "upstreamSha256": manifest["files"].get(name)})
    snapshot = {"formatVersion": 1, "version": version,
                "manifestSha256": state["releases"][version]["manifestSha256"], "entries": entries}
    data = (json.dumps(snapshot, indent=2) + "\n").encode("utf-8")
    with output.open("xb") as stream:
        stream.write(data)
    return digest(data)


def verify_snapshot(snapshot_path: Path) -> None:
    snapshot = read_json(snapshot_path)
    version = snapshot["version"]
    if snapshot.get("formatVersion") != 1 or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Invalid snapshot version")
    manifest = read_release(DIST / version)
    if digest((DIST / version / "manifest.json").read_bytes()) != snapshot["manifestSha256"]:
        raise ValueError("Release changed since review")
    names = [entry["path"] for entry in snapshot["entries"]]
    if not names or len(names) != len(set(names)):
        raise ValueError("Snapshot must contain distinct paths")
    state = reconcile()
    eligible = set(manifest["files"]) | removed_paths(version, manifest, state)
    for entry in snapshot["entries"]:
        name = entry["path"]
        if name not in eligible or entry["upstreamSha256"] != manifest["files"].get(name):
            raise ValueError(f"Invalid snapshot path: {name}")
        target = ROOT / name
        if target.is_symlink() or any(parent.is_symlink() for parent in target.parents if parent != ROOT.parent):
            raise ValueError(f"Linked target: {name}")
        current = digest(target.read_bytes()) if target.is_file() else None
        if current != entry["beforeSha256"] or (target.exists() and not target.is_file()):
            raise ValueError(f"Live file changed since review: {name}")
        if entry["origin"] == "merge":
            candidate = ROOT / "adoption" / version / name
            if candidate.is_symlink() or not candidate.is_file() or digest(candidate.read_bytes()) != entry["afterSha256"]:
                raise ValueError(f"Proposed merge changed since review: {name}")
        elif entry["origin"] == "release":
            if manifest["files"].get(name) != entry["afterSha256"]:
                raise ValueError(f"Release content changed: {name}")
        elif entry["origin"] != "remove" or name in manifest["files"] or entry["afterSha256"] is not None:
            raise ValueError(f"Invalid proposed action: {name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("validate")
    release = sub.add_parser("publish")
    release.add_argument("version")
    release.add_argument("--notes", required=True)
    release.add_argument("--consumer-package", action="store_true", help="Include the existing-project package")
    release.add_argument("--user-facing-session", action="store_true", required=True,
                         help="Confirm that the release summary will be delivered to the user in this session")
    show = sub.add_parser("preview")
    show.add_argument("version")
    sub.add_parser("pending")
    decision = sub.add_parser("record-decision")
    decision.add_argument("version")
    decision.add_argument("manifest_sha256")
    decision.add_argument("decision", choices=("approved", "deferred", "declined"))
    decision.add_argument("paths", nargs="*")
    decision.add_argument("--snapshot", type=Path)
    decision.add_argument("--snapshot-sha256")
    supersede = sub.add_parser("supersede-older")
    supersede.add_argument("version")
    supersede.add_argument("manifest_sha256")
    applied = sub.add_parser("record-applied")
    applied.add_argument("version")
    applied.add_argument("manifest_sha256")
    applied.add_argument("path")
    applied.add_argument("installed_sha256", help="Reviewed installed hash, or 'removed' for an approved removal")
    apply = sub.add_parser("apply-approved")
    apply.add_argument("version")
    apply.add_argument("manifest_sha256")
    apply.add_argument("path")
    restore = sub.add_parser("restore-applied")
    restore.add_argument("version")
    restore.add_argument("manifest_sha256")
    restore.add_argument("path")
    restore_set = sub.add_parser("restore-applied-set")
    restore_set.add_argument("version")
    restore_set.add_argument("manifest_sha256")
    apply_set = sub.add_parser("apply-approved-set")
    apply_set.add_argument("version")
    apply_set.add_argument("manifest_sha256")
    snapshot = sub.add_parser("snapshot")
    snapshot.add_argument("version")
    snapshot.add_argument("output", type=Path)
    snapshot.add_argument("paths", nargs="+")
    snapshot.add_argument("--merged", action="append", default=[])
    check = sub.add_parser("verify-snapshot")
    check.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    with command_lock():
        run_command(args)


def run_command(args: argparse.Namespace) -> None:
    if args.command == "validate":
        print(f"Validated {len(validate(SOURCE))} source files")
    elif args.command == "publish":
        publish(args.version, args.notes, args.consumer_package)
    elif args.command == "preview":
        preview(args.version)
    elif args.command == "pending":
        state = reconcile()
        pending = [version for version, entry in state["releases"].items()
                   if entry["decision"] == "pending"]
        for version in sorted(pending):
            preview(version)
        if not pending:
            print("No releases await a decision.")
    elif args.command == "record-decision":
        record_decision(args.version, args.manifest_sha256, args.decision, args.paths,
                        args.snapshot, args.snapshot_sha256)
    elif args.command == "supersede-older":
        supersede_older(args.version, args.manifest_sha256)
    elif args.command == "record-applied":
        record_applied(args.version, args.manifest_sha256, args.path, args.installed_sha256)
    elif args.command == "apply-approved":
        apply_approved(args.version, args.manifest_sha256, args.path)
    elif args.command == "restore-applied":
        restore_applied(args.version, args.manifest_sha256, args.path)
    elif args.command == "restore-applied-set":
        restore_applied_set(args.version, args.manifest_sha256)
    elif args.command == "apply-approved-set":
        apply_approved_set(args.version, args.manifest_sha256)
    elif args.command == "snapshot":
        print(f"Review snapshot SHA-256: {create_snapshot(args.version, args.paths, args.merged, args.output)}")
    else:
        verify_snapshot(args.snapshot)
        print("Snapshot matches release, proposed merges, and current live files")


if __name__ == "__main__":
    main()
