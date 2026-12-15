# Release 0.3.0

Move the project-authored verify-change skill into .agents/skills/.custom/ so the published starter follows its own custom-skill governance. Its instructions are unchanged. Update the skill lock and remove the old skill path only after reviewing the migration; clients that do not discover custom skills can read the skill directly.

## Files

- added: `.agents/skills/.custom/verify-change/SKILL.md`
- changed: `.agents/skills.lock.json`
- removed: `.agents/skills/verify-change/SKILL.md`
