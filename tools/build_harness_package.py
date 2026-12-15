"""Assemble the reusable source inventory into a consumer package candidate."""

import hashlib
import json
from pathlib import Path

from harness_package import write_archive
from harness_release import validate


def build_candidate(source, version, output):
    """Build a package candidate from the validated scaffold sources."""
    source = Path(source)
    source_files = validate(source)
    payload = {
        "harness_package.py": Path(__file__).with_name("harness_package.py").read_bytes(),
        "__main__.py": b"from harness_package import main\n\nmain()\n",
        "ADOPTION.md": Path(__file__).with_name("consumer-guide.md").read_bytes(),
    }
    for name in source_files:
        if not name.startswith(".agents/") or name == ".agents/skills.lock.json":
            continue
        target = "content/" + name[len(".agents/"):]
        if target.endswith("/SKILL.md"):
            target = target[:-len("SKILL.md")] + "workflow.md"
        content = (source / name).read_bytes()
        if name.endswith(".md"):
            content = content.replace(b"SKILL.md", b"workflow.md")
            if name == ".agents/instructions/README.md":
                content = (b"# Harness guidance\n\nFollow the receiving project's instructions and "
                           b"host rules. Read only components enabled by the project.\n")
            if name == ".agents/instructions/agent-routing.md":
                content = content.replace(b"use `../agents/", b"may use enabled definitions in `../agents/")
            if name == ".agents/skills/.custom/solution-architecture/SKILL.md":
                content = content.replace(
                    b"[project instruction index](../../../instructions/README.md)",
                    b"receiving project's applicable instructions",
                )
            if name.startswith(".agents/instructions/"):
                content = (b"> Apply this guidance only when enabled and subject to the receiving project's instructions and host rules.\n\n" + content)
        payload[target] = content

    source_lock = json.loads((source / ".agents/skills.lock.json").read_text(encoding="utf-8"))
    package_lock = {"formatVersion": 1, "folderSha256Format": source_lock["folderSha256Format"], "skills": []}
    components = {}
    for skill in source_lock["skills"]:
        skill_name = skill["name"]
        prefix = "content/skills/" + skill["source"]["path"] + "/"
        files = sorted(path for path in payload if path.startswith(prefix))
        records = [{"path": name[len(prefix):], "sha256": hashlib.sha256(payload[name]).hexdigest()}
                   for name in files]
        lines = "".join(f"{item['sha256']}  {item['path']}\n" for item in records)
        package_lock["skills"].append({"name": skill_name, "origin": skill["origin"],
                                      "source": skill["source"], "files": records,
                                      "folderSha256": hashlib.sha256(lines.encode()).hexdigest()})
        components["basic-harness/" + skill_name] = {
            "kind": "skill", "entry": prefix + "workflow.md", "files": files, "requires": [],
            "executables": [path for path in files if path.endswith((".ps1", ".py", ".sh"))],
        }

    payload["skills.lock.json"] = (json.dumps(package_lock, indent=2) + "\n").encode()
    for path in sorted(payload):
        if path.startswith("content/agents/"):
            name = "role-" + Path(path).stem
        elif path.startswith("content/instructions/"):
            name = "instruction-" + Path(path).stem.lower()
        elif path.startswith("content/templates/"):
            name = "template-" + Path(path).stem
        else:
            continue
        components["basic-harness/" + name] = {
            "kind": "guidance", "entry": path, "files": [path], "requires": [],
        }
    components["basic-harness/business-analysis"]["requires"] = [
        "basic-harness/role-business-analyst", "basic-harness/solution-architecture"]
    components["basic-harness/solution-architecture"]["requires"] = [
        "basic-harness/role-solution-architect",
        "basic-harness/template-design", "basic-harness/template-adr"]
    manifest = {"formatVersion": 1, "package": "basic-harness", "version": version,
                "files": {name: hashlib.sha256(content).hexdigest() for name, content in payload.items()},
                "components": components}
    return write_archive(output, manifest, payload)
