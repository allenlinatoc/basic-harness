"""Shared validation for the existing-project harness package."""

import argparse
import difflib
import hashlib
import json
import os
import posixpath
import re
import shutil
import stat
import tempfile
import sys
import tomllib
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _portable_path(value):
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        return False
    parts = value.split("/")
    if any(part in ("", ".", "..") or part.endswith((" ", ".")) for part in parts):
        return False
    reserved = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", re.I)
    return all(not reserved.match(part) and not any(ord(c) < 32 or c in '<>"|?*' for c in part)
               for part in parts) and not PurePosixPath(value).is_absolute()


def validate_manifest(data, expected_digest):
    """Validate manifest bytes and return its parsed component inventory."""
    if not isinstance(expected_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_digest):
        raise ValueError("Expected manifest digest must be lowercase SHA-256")
    if hashlib.sha256(data).hexdigest() != expected_digest:
        raise ValueError("Manifest digest mismatch")
    manifest = json.loads(data, object_pairs_hook=_unique_pairs)
    if not isinstance(manifest, dict) or manifest.get("formatVersion") != 1:
        raise ValueError("Unsupported manifest format")
    if manifest.get("package") != "basic-harness":
        raise ValueError("Unexpected package identity")
    if not isinstance(manifest.get("version"), str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", manifest["version"]):
        raise ValueError("Invalid package version")
    files = manifest.get("files")
    components = manifest.get("components")
    if not isinstance(files, dict) or not files or not isinstance(components, dict) or not components:
        raise ValueError("Manifest needs files and components")
    names = set()
    path_spellings = {}
    for path, sha in files.items():
        if not _portable_path(path) or path.casefold() in names:
            raise ValueError(f"Invalid or conflicting file path: {path!r}")
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise ValueError(f"Invalid file digest: {path!r}")
        names.add(path.casefold())
        parts = path.split("/")
        for i in range(1, len(parts) + 1):
            prefix = "/".join(parts[:i])
            previous = path_spellings.setdefault(prefix.casefold(), prefix)
            if previous != prefix:
                raise ValueError(f"Conflicting path spelling: {prefix!r} and {previous!r}")
    for path in files:
        parts = path.split("/")
        if any("/".join(parts[:i]).casefold() in names for i in range(1, len(parts))):
            raise ValueError(f"File path overlaps a directory: {path!r}")
    for name, component in components.items():
        if not re.fullmatch(r"basic-harness/[a-z0-9]+(?:-[a-z0-9]+)*", name) or not isinstance(component, dict):
            raise ValueError(f"Invalid component: {name!r}")
        paths = component.get("files")
        deps = component.get("requires")
        executables = component.get("executables", [])
        if (not isinstance(component.get("kind"), str) or not component["kind"]
                or not isinstance(paths, list) or not paths or any(not isinstance(p, str) for p in paths)
                or len(paths) != len(set(paths)) or not set(paths).issubset(files)
                or component.get("entry") not in paths
                or not isinstance(executables, list) or any(not isinstance(p, str) for p in executables)
                or len(executables) != len(set(executables)) or not set(executables).issubset(paths)
                or not isinstance(deps, list) or any(not isinstance(d, str) for d in deps)
                or len(deps) != len(set(deps)) or not set(deps).issubset(components)):
            raise ValueError(f"Invalid component inventory: {name!r}")
    visited = set()
    visiting = set()

    def visit(name):
        if name in visiting:
            raise ValueError(f"Cyclic component dependency: {name!r}")
        if name in visited:
            return
        visiting.add(name)
        for dependency in components[name]["requires"]:
            visit(dependency)
        visiting.remove(name)
        visited.add(name)

    for name in components:
        visit(name)
    return manifest


def component_closure(manifest, selected):
    """Return selected component IDs and their transitive dependencies."""
    components = manifest["components"]
    if len(selected) != len(set(selected)) or any(name not in components for name in selected):
        raise ValueError("Selection contains duplicate or unknown components")
    pending = list(selected)
    result = set()
    while pending:
        name = pending.pop()
        if name not in result:
            result.add(name)
            pending.extend(components[name]["requires"])
    return sorted(result)


def preview_package(path, expected_digest, selected):
    """Describe the verified package and its proposed project activation."""
    manifest, _, _ = read_archive(path, expected_digest)
    enabled = component_closure(manifest, selected)
    if not enabled:
        raise ValueError("Select at least one component")
    entries = {name: manifest["components"][name]["entry"] for name in enabled}
    activation = {
        "package": manifest["package"],
        "version": manifest["version"],
        "manifestSha256": expected_digest,
        "components": enabled,
    }
    kinds = {name: manifest["components"][name]["kind"] for name in enabled}
    files = {name: manifest["components"][name]["files"] for name in enabled}
    executables = {name: manifest["components"][name].get("executables", []) for name in enabled}
    return {"activation": activation, "entries": entries, "kinds": kinds,
            "files": files, "executables": executables}


def project_collisions(root, preview):
    """Report selected package names already used by local skills or roles."""
    selected = preview["activation"]["components"]
    skills = {name.split("/", 1)[1]: name for name in selected if preview["kinds"][name] == "skill"}
    roles = {name.split("/", 1)[1][len("role-"):]: name for name in selected
             if name.split("/", 1)[1].startswith("role-")}
    collisions = []
    for folder, pattern, expected in (("skills", "SKILL.md", skills), ("agents", "*.toml", roles)):
        if not expected:
            continue
        directory = root / ".agents" / folder
        if directory.is_symlink() or (hasattr(directory, "is_junction") and directory.is_junction()):
            raise ValueError(f"Linked project {folder} directory cannot be inspected")
        if not directory.is_dir():
            continue
        for path in directory.rglob(pattern):
            if path.is_symlink() or any(parent.is_symlink() or (hasattr(parent, "is_junction") and parent.is_junction())
                                        for parent in path.parents if parent != root and parent != root.parent):
                continue
            if folder == "skills":
                content = path.read_text(encoding="utf-8")
                header = re.match(r"\A---[ \t]*\r?\n(.*?)^---[ \t]*\r?$", content, re.M | re.S)
                match = re.search(r"^name:[ \t]*['\"]?([^\s'\"]+)", header.group(1), re.M) if header else None
                local_name = match.group(1) if match else path.parent.name
            else:
                with path.open("rb") as stream:
                    local_name = tomllib.load(stream).get("name", path.stem)
            if isinstance(local_name, str):
                for candidate, component in expected.items():
                    if local_name.casefold() == candidate.casefold():
                        collisions.append({"component": component, "local": path.relative_to(root).as_posix()})
    return sorted(collisions, key=lambda item: (item["component"], item["local"]))


def compare_components(old_manifest, old_selected, new_manifest, new_selected):
    """Summarize component and file changes between two verified manifests."""
    before = set(component_closure(old_manifest, old_selected))
    after = set(component_closure(new_manifest, new_selected))
    changes = {}
    for name in sorted(before | after):
        if name not in before:
            changes[name] = {"status": "added"}
            continue
        if name not in after:
            changes[name] = {"status": "removed"}
            continue
        old = old_manifest["components"][name]
        new = new_manifest["components"][name]
        paths = set(old["files"]) | set(new["files"])
        changed_files = sorted(path for path in paths
                               if old_manifest["files"].get(path) != new_manifest["files"].get(path)
                               or (path in old["files"]) != (path in new["files"]))
        if old != new or changed_files:
            changes[name] = {"status": "changed", "oldRequires": old["requires"],
                             "newRequires": new["requires"], "changedFiles": changed_files,
                             "oldEntry": old["entry"], "newEntry": new["entry"]}
    return changes


def validate_skill_lock(manifest, payload):
    """Verify packaged skill inventory and deterministic folder digests."""
    skill_files = {name for name in payload if name.startswith("content/skills/")}
    if "skills.lock.json" not in payload:
        if skill_files:
            raise ValueError("Package skill lock is missing")
        return
    lock = json.loads(payload["skills.lock.json"], object_pairs_hook=_unique_pairs)
    if not isinstance(lock, dict) or lock.get("formatVersion") != 1 or not isinstance(lock.get("skills"), list):
        raise ValueError("Invalid package skill lock")
    seen = set()
    covered = set()
    covered_files = set()
    for skill in lock["skills"]:
        if not isinstance(skill, dict) or not isinstance(skill.get("source"), dict):
            raise ValueError("Invalid package skill record")
        name = skill.get("name")
        source = skill["source"].get("path")
        records = skill.get("files")
        if (not isinstance(name, str) or name.casefold() in seen or not _portable_path(source)
                or not isinstance(records, list) or not records or not skill.get("origin")):
            raise ValueError("Invalid or duplicate package skill")
        seen.add(name.casefold())
        prefix = "content/skills/" + source + "/"
        expected = {}
        for record in records:
            if not isinstance(record, dict) or not _portable_path(record.get("path")):
                raise ValueError("Invalid package skill file record")
            path = record["path"]
            sha = record.get("sha256")
            if path in expected or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
                raise ValueError("Invalid or duplicate package skill file")
            expected[path] = sha
        actual = {path[len(prefix):]: hashlib.sha256(data).hexdigest()
                  for path, data in payload.items() if path.startswith(prefix)}
        lines = "".join(f"{sha}  {path}\n" for path, sha in sorted(actual.items()))
        component = manifest["components"].get("basic-harness/" + name)
        if (actual != expected or hashlib.sha256(lines.encode()).hexdigest() != skill.get("folderSha256")
                or not component or component["kind"] != "skill"
                or set(component["files"]) != {prefix + path for path in actual}):
            raise ValueError(f"Package skill lock mismatch: {name}")
        covered.add("basic-harness/" + name)
        covered_files.update(prefix + path for path in actual)
    declared = {name for name, entry in manifest["components"].items() if entry["kind"] == "skill"}
    if covered != declared or covered_files != skill_files:
        raise ValueError("Package skill lock inventory differs from components")


def validate_package_links(payload):
    """Check local Markdown link targets in package contents."""
    for name, content in payload.items():
        if not name.endswith(".md"):
            continue
        for link in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", content.decode("utf-8")):
            parsed = urlsplit(link)
            if parsed.scheme in {"https", "http", "mailto"}:
                continue
            if parsed.scheme or parsed.netloc:
                raise ValueError(f"Unsupported package link in {name}: {link}")
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(parsed.path)))
            if not _portable_path(target) or target not in payload:
                raise ValueError(f"Broken or escaping package link in {name}: {link}")


def read_archive(path, expected_digest):
    """Read and verify a package archive before using its contents.

    Archives contain a manifest.json and exactly the files it describes. Return
    verified bytes so a later installer does not have to reopen a mutable archive.
    """
    with zipfile.ZipFile(path) as archive:
        members = archive.infolist()
        names = set()
        for member in members:
            name = member.filename
            mode = member.external_attr >> 16
            if (not _portable_path(name) or name.casefold() in names
                    or member.is_dir() or stat.S_ISLNK(mode)
                    or (stat.S_IFMT(mode) not in (0, stat.S_IFREG))):
                raise ValueError(f"Invalid archive member: {name!r}")
            names.add(name.casefold())
        if "manifest.json" not in {member.filename for member in members}:
            raise ValueError("Archive has no manifest.json")
        manifest_data = archive.read("manifest.json")
        manifest = validate_manifest(manifest_data, expected_digest)
        if "manifest.json" in {name.casefold() for name in manifest["files"]}:
            raise ValueError("Manifest must not include itself")
        if {member.filename for member in members} != set(manifest["files"]) | {"manifest.json"}:
            raise ValueError("Archive contents differ from manifest")
        payload = {}
        for name, expected in manifest["files"].items():
            content = archive.read(name)
            if hashlib.sha256(content).hexdigest() != expected:
                raise ValueError(f"File digest mismatch: {name!r}")
            payload[name] = content
    validate_skill_lock(manifest, payload)
    validate_package_links(payload)
    return manifest, manifest_data, payload


def write_archive(path, manifest, payload):
    """Create a deterministic archive from a manifest and its payload bytes."""
    manifest_data = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode("utf-8")
    digest = hashlib.sha256(manifest_data).hexdigest()
    validated = validate_manifest(manifest_data, digest)
    if set(payload) != set(validated["files"]) or any(
        hashlib.sha256(content).hexdigest() != validated["files"][name]
        for name, content in payload.items()
    ):
        raise ValueError("Payload differs from manifest")
    if "manifest.json" in {name.casefold() for name in payload}:
        raise ValueError("Manifest must not include itself")
    validate_skill_lock(validated, payload)
    validate_package_links(payload)
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_STORED) as archive:
        for name, content in sorted({**payload, "manifest.json": manifest_data}.items()):
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(entry, content)
    return digest


def stage_install(project_root, archive_path, expected_digest):
    """Prepare verified package files within the project's managed package tree.

    Return the staging directory and intended version path. Promotion is a
    separate operation so callers can recheck the reviewed destination state.
    """
    manifest, manifest_data, payload = read_archive(archive_path, expected_digest)
    root = Path(project_root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Project root must be a directory")
    parent = root
    for name in (".agents", "vendor", "basic-harness"):
        parent = parent / name
        if parent.is_symlink() or (hasattr(parent, "is_junction") and parent.is_junction()):
            raise ValueError(f"Linked package directory: {parent}")
        parent.mkdir(exist_ok=True)
        if not parent.is_dir() or not parent.resolve().is_relative_to(root):
            raise ValueError(f"Invalid package directory: {parent}")
    target = parent / manifest["version"]
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"Package version already exists: {target}")
    stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=parent))
    try:
        for name, content in {**payload, "manifest.json": manifest_data}.items():
            destination = stage.joinpath(*name.split("/"))
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as stream:
                stream.write(content)
        return stage, target
    except Exception:
        shutil.rmtree(stage)
        raise


def install_package(project_root, archive_path, expected_digest, reviewed=None):
    """Install verified bytes with a create-only directory promotion."""
    manifest, manifest_data, payload = read_archive(archive_path, expected_digest)
    root = Path(project_root).resolve(strict=True)
    target = root / ".agents" / "vendor" / "basic-harness" / manifest["version"]
    for parent in (root / ".agents", root / ".agents" / "vendor", target.parent, target):
        if parent.is_symlink() or (hasattr(parent, "is_junction") and parent.is_junction()):
            raise ValueError(f"Linked package path: {parent}")
    if target.exists():
        if not target.is_dir():
            raise ValueError("Package destination is not a directory")
        expected = {**payload, "manifest.json": manifest_data}
        actual = {}
        for path in target.rglob("*"):
            if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
                raise ValueError("Installed package contains a linked path")
            if path.is_file():
                actual[path.relative_to(target).as_posix()] = path.read_bytes()
            elif not path.is_dir():
                raise ValueError("Installed package contains a special file")
        if actual != expected:
            raise ValueError("Existing package differs from the reviewed package")
        return target
    stage, target = stage_install(root, archive_path, expected_digest)
    resolved_parent = stage.parent.resolve()
    try:
        if reviewed is not None:
            preview, expected_review = reviewed
            config = root / ".agents" / "basic-harness.json"
            if config.is_symlink() or (hasattr(config, "is_junction") and config.is_junction()):
                raise ValueError("Activation path is linked")
            current = config.read_bytes() if config.exists() else None
            if review_digest(root, preview, current) != expected_review:
                raise ValueError("Project or selection changed during installation")
        if os.name == "nt":
            os.rename(stage, target)
        elif sys.platform.startswith("linux"):
            import ctypes

            libc = ctypes.CDLL(None, use_errno=True)
            rename = libc.renameat2
            rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
            rename.restype = ctypes.c_int
            if rename(-100, os.fsencode(stage), -100, os.fsencode(target), 1) != 0:
                error = ctypes.get_errno()
                raise OSError(error, os.strerror(error), str(target))
        else:
            raise OSError("Create-only directory promotion is unavailable on this platform")
        return target
    finally:
        if (stage.exists() and not stage.is_symlink()
                and not (hasattr(stage, "is_junction") and stage.is_junction())
                and stage.parent.resolve() == resolved_parent):
            shutil.rmtree(stage)


def active_components(project_root):
    """Validate project activation and return enabled component entry paths."""
    root = Path(project_root).resolve(strict=True)
    config = root / ".agents" / "basic-harness.json"
    for path in (config.parent, config):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("Activation path is linked")
    if not config.exists():
        return {}
    activation = json.loads(config.read_text(encoding="utf-8"), object_pairs_hook=_unique_pairs)
    if not isinstance(activation, dict) or set(activation) != {"package", "version", "manifestSha256", "components"}:
        raise ValueError("Invalid activation fields")
    version = activation["version"]
    selected = activation["components"]
    if (activation["package"] != "basic-harness" or not isinstance(version, str)
            or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
            or not isinstance(selected, list) or not selected or any(not isinstance(item, str) for item in selected)):
        raise ValueError("Invalid activation")
    directory = root / ".agents" / "vendor" / "basic-harness" / version
    for path in (directory.parent.parent, directory.parent, directory):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("Installed package path is linked")
    manifest_path = directory / "manifest.json"
    if manifest_path.is_symlink():
        raise ValueError("Installed manifest is linked")
    manifest = validate_manifest(manifest_path.read_bytes(), activation["manifestSha256"])
    if manifest["version"] != version:
        raise ValueError("Activation version differs from manifest")
    closure = component_closure(manifest, selected)
    if set(closure) != set(selected):
        raise ValueError("Activation is missing required components")
    installed_files = set()
    for path in directory.rglob("*"):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError(f"Installed package contains a linked path: {path}")
        if path.is_file():
            installed_files.add(path.relative_to(directory).as_posix())
        elif not path.is_dir():
            raise ValueError(f"Installed package contains a special file: {path}")
    if installed_files != set(manifest["files"]) | {"manifest.json"}:
        raise ValueError("Installed package inventory differs from manifest")
    for name, expected in manifest["files"].items():
        path = directory
        for part in name.split("/"):
            path = path / part
            if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
                raise ValueError(f"Installed package path is linked: {name}")
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Installed package content differs: {name}")
    return {name: directory / manifest["components"][name]["entry"] for name in closure}


def review_digest(root, preview, current):
    """Bind a preview to the project, activation bytes and destination state."""
    target = root / ".agents" / "vendor" / "basic-harness" / preview["activation"]["version"]
    for path in (root / ".agents", root / ".agents" / "vendor", target.parent, target):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError(f"Linked package path: {path}")
    files = None
    if target.exists():
        if not target.is_dir():
            raise ValueError("Package destination is not a directory")
        files = {}
        for path in target.rglob("*"):
            if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
                raise ValueError("Installed package contains a linked path")
            if path.is_file():
                files[path.relative_to(target).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
            elif path.is_dir():
                files[path.relative_to(target).as_posix() + "/"] = None
            else:
                raise ValueError("Installed package contains a special file")
    active_state = None
    if current is not None:
        try:
            active_components(root)
            active_state = "verified"
        except (ValueError, OSError, KeyError, TypeError) as error:
            active_state = f"unverified: {error}"
    state = {"project": str(root), "activation": preview["activation"],
             "currentActivation": hashlib.sha256(current).hexdigest() if current is not None else None,
             "currentPackage": active_state, "destination": files,
             "collisions": project_collisions(root, preview)}
    return hashlib.sha256(json.dumps(state, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description="Review or install a Basic Harness package")
    sub = parser.add_subparsers(dest="command", required=True)
    active = sub.add_parser("active")
    active.add_argument("--project", type=Path, required=True)
    for name in ("preview", "install"):
        command = sub.add_parser(name)
        command.add_argument("--project", type=Path, required=True)
        command.add_argument("--archive", type=Path, required=True)
        command.add_argument("--manifest-sha256", required=True)
        command.add_argument("--component", action="append", required=True)
        if name == "install":
            command.add_argument("--review-sha256", required=True)
    args = parser.parse_args()
    root = args.project.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Project root must be a directory")
    if args.command == "active":
        entries = active_components(root)
        for name, path in entries.items():
            print(f"{name}: {path}")
        if not entries:
            print("No active package components.")
        return
    preview = preview_package(args.archive, args.manifest_sha256, args.component)
    activation_path = root / ".agents" / "basic-harness.json"
    for path in (activation_path.parent, activation_path):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("Activation path is linked")
    current_bytes = activation_path.read_bytes() if activation_path.exists() else None
    current = current_bytes.decode("utf-8") if current_bytes is not None else ""
    proposed = json.dumps(preview["activation"], indent=2) + "\n"
    print("Component entry points:")
    for name, entry in preview["entries"].items():
        print(f"  {name}: {entry}")
        for path in preview["files"][name]:
            qualifier = " (executable helper)" if path in preview["executables"][name] else ""
            print(f"    {path}{qualifier}")
    collisions = project_collisions(root, preview)
    if collisions:
        print("Local name collisions:")
        for collision in collisions:
            print(f"  {collision['component']}: {collision['local']}")
    if current_bytes is not None:
        try:
            active_components(root)
            old_activation = json.loads(current, object_pairs_hook=_unique_pairs)
            old_path = root / ".agents" / "vendor" / "basic-harness" / old_activation["version"] / "manifest.json"
            old_manifest = validate_manifest(old_path.read_bytes(), old_activation["manifestSha256"])
            new_manifest, _, _ = read_archive(args.archive, args.manifest_sha256)
            changes = compare_components(old_manifest, old_activation["components"],
                                         new_manifest, preview["activation"]["components"])
            print("Component changes:")
            print(json.dumps(changes, indent=2))
        except (ValueError, OSError, KeyError, TypeError) as error:
            print(f"Current activation could not be compared: {error}")
    print("Proposed activation JSON:")
    print(proposed, end="")
    print("Proposed activation change:")
    print("".join(difflib.unified_diff(current.splitlines(keepends=True), proposed.splitlines(keepends=True),
                                       fromfile="current", tofile="proposed")), end="")
    review = review_digest(root, preview, current_bytes)
    print(f"Review SHA-256: {review}")
    if args.command == "install":
        if args.review_sha256 != review:
            raise ValueError("Project or selection changed since preview")
        target = install_package(root, args.archive, args.manifest_sha256, (preview, review))
        print(f"Installed package at {target}")
        print("Apply the proposed activation through the project's own workflow.")


if __name__ == "__main__":
    main()
