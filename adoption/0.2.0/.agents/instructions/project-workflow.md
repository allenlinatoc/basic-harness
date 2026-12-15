# Project workflow


## AI Plans

- When asked to plan (or create an AI plan) before doing anything, create `.agents/plans` if needed and save a Markdown plan there before implementation. Follow any request to stop after planning or wait for approval.
- When drafting/creating an AI plan, ensure the plan includes detailed goals/objectives and detailed closure criteria. If not sure, confirm with me and don't hallucinate and assume.
- When asked to draft an "AI-friendly plan", then draft the plan (.markdown/MD) using syntax/formatting/writing style that is extremely easiest/most optimal/shortest for AI to understand with no regard to whether human can read it or not, but in case you need to communicate to me through chat/conversation, translate to human-understandable format. AI-friendly plans MUST have a flag/marker at the plan's header to identify as AI-friendly.
- Drafting an AI plan:
    - If asked to create multi-step plan, make sure to put each AI sub-plan in a subdirectory of its own, with a README-{random-unique-identifier}.md file to serve as the "overarching AI plan" (placed in the same subdirectory).
- After drafting/creating an AI plan and telling me that you are done, always tell include in your response a high-level list of goals/objectives (based on detailed goals/objectives) that is brief but well-written so that it's easier for humans to understand.
- When asked to execute a plan, check its actions and affected files against the scope the user authorized. Carry out the actions covered by that scope and resolve any material conflict before acting on the disputed steps.
- When asked to execute an AI sub-plan:
    - Before execution: Always consider the "overarching AI plan" (see "Drafting an AI plan" in this same document; such file is usually in the same subdirectory as the current AI sub-plan) and any hand-off notes from prior AI sub-plan (unless it's the first AI sub-plan in the order).
    - After execution: Document hand-off at the end of the current sub-plan for continuation of the next sub-plan (per file name's numeric order), but only if necessary.
- Before reporting completion, compare the deliverable and files changed with the authorized scope. Report earlier changes that remain relevant to a user correction.


## AI Skills management

Only consider below when dealing with AI Skills:

- standard AI skills (not custom AI skills, which we made) are stored in `.agents/skills`.
- Custom skills (not sourced from the internet) should be stored in `.agents/skills/.custom` and should serve as Custom AI skills directory. Whenever you intend to use a custom AI skill(s) in `.agents/skills`, move the AI skill's folder first to custom AI skills directory before using it.
- If you need to import an AI Skill from the internet, make sure to only get AI skills from community-trusted and reliable sites. You can update this instruction file to add sub-list (sub bulleted items) to this bullet containing list of top 20 reliable sites to source trustworthy AI skills and keep maintaining that sublist as you see fit.
- Always scan for malicious intents and details whenever a new AI skill is being integrated (or updated) to `.agents/skills`. If you need to source an AI skill to be more intelligent to do this, feel create to create a custom skill (and call it "ai-skill-security-scanner") or import one. Either way, 
- Maintain the `skills.lock.json` whenever changes are made to any AI skills `.agents/skills` and its subfolder. If possible, include a combined checksum of the entire AI skill folder and use that as basis of AI skill's integrity.
- If any of these AI skills management pointers may result to recursive loop/thinking, interrupt and tell me.

## Harness release review

For every published release, use `tools/harness_release.py preview <version>` to show the changes, manifest digest and affected live files. Present a concrete merge and ask the user to adopt all eligible changes, select changes, defer or decline. Record the decision and adopted paths for that release. Keep project-specific instructions and user changes, and confirm the reviewed live files have not changed before applying the approved proposal. Feed portable improvements back into `src/` and publish them through the same review cycle.
