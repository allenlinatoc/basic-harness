# Adopt Basic Harness in an existing project

Python 3.11 or newer is required. The package commands have been exercised on Windows. Linux promotion and active coding-agent behavior have not been verified for this release. Codex CLI `0.178.0-alpha.5` did not list the inactive vendor package as a skill in the tested Windows fixture. Confirm discovery and precedence for your client and project.

## Verify the archive

Obtain the archive SHA-256 and manifest SHA-256 from a trusted release channel. Compare the archive's complete SHA-256 with the trusted value before executing it. For example, use `Get-FileHash -Algorithm SHA256 -LiteralPath <archive>` on PowerShell or `sha256sum <archive>` on a system that provides it. A digest from the same untrusted source as the archive does not establish its origin.

## Preview and install

Replace the placeholder arguments below with the archive path, project root and trusted manifest digest. Quote paths that contain spaces.

```text
python <archive> preview --project <project-root> --archive <archive> --manifest-sha256 <digest> --component basic-harness/verify-change
python <archive> install --project <project-root> --archive <archive> --manifest-sha256 <digest> --component basic-harness/verify-change --review-sha256 <review-digest>
```

The preview lists selected components, required dependencies and their files, flags executable helpers, shows a proposed activation diff, and prints the review digest used by the install command. It reports name collisions in the project's `.agents/skills/` and `.agents/agents/` directories. Review the package contents, component behavior and any overlap with the project's rules. If the destination or activation changes, run preview again. The installer adds a version directory under `.agents/vendor/basic-harness/` and displays the proposed activation. The project maintainer applies the activation through the project's normal process.

Create `.agents/basic-harness.json` using the complete proposed activation JSON printed by the preview. For the single `verify-change` selection, the shape is shown below. Substitute the actual version and digest from the reviewed preview.

```json
{
  "package": "basic-harness",
  "version": "0.5.0",
  "manifestSha256": "replace-with-the-reviewed-manifest-sha256",
  "components": ["basic-harness/verify-change"]
}
```

Add an instruction to the project's existing instruction chain telling agents to run `python <archive> active --project <project-root>` and read the listed components when relevant. Keep the verified archive available at a project-approved location. The project controls this instruction and its activation file. Validate discovery and precedence in a fresh session for each client used by the project.

## Authority and updates

Host permissions and applicable project instructions govern bundled guidance. A project can choose components and replace bundled defaults with its own plan formats, storage paths, commands and policies. Scripts are invoked only when the project authorizes their use. The package lock covers bundled skills. The receiving project's skill lock covers its own skills.

For an upgrade, verify the new archive and its manifest digest, then preview the selected components. The preview compares enabled components, entry points, dependencies and changed file hashes with the installed activation. Review the actual changed contents and release notes as well. Install the new version, review and apply the resulting activation diff, then run `active` and the project's checks. To roll back, restore the previous reviewed activation and run `active` against the retained previous archive. Remove the activation file to deactivate the package, and update the project instruction chain accordingly.

If verification reports a digest mismatch, obtain the expected value and package again through the trusted release channel. If an existing version differs, inspect the local files and choose a new version or a separately identified fork. If `active` reports missing dependencies, use the dependency list from the preview. If it reports changed installed content, investigate before restoring the reviewed package or changing the project's pin.
