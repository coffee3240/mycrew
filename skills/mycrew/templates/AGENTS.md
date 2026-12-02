# AGENTS.md

This repository uses **mycrew**, an AI team harness: a Worker agent takes one issue from plan to
pull request, and a separate Reviewer agent reviews it without the Worker's context. Humans step in
only when a stop condition fires and to merge.

Read only the file for your current stage. Do not read the other stage files.

| Stage | Read | You produce |
|---|---|---|
| plan | `.harness/rules/01-plan.md` | `plan.md` in the run directory, or questions and a stop |
| implement | `.harness/rules/02-implement.md` | commits on the issue branch |
| verify | `.harness/rules/03-verify.md` | (run by the harness; fix what it reports) |
| review | `.harness/rules/04-review.md` | `review-<round>-<perspective>.md` (Reviewer only) |
| pr, ci | `.harness/rules/05-pr.md` | a pull request, then CI fixes |
| retro | `.harness/rules/06-retro.md` | `retro.md` with rule change proposals |

Shared rules for every stage:

- The harness tells you the issue, the stage, the working tree and the run directory in the prompt.
  Rule files are copied into the run directory's `context/`; read them from there.
- Work only inside your working tree and the run directory. Your shell starts in the working tree:
  run commands in their plain form (no `cd ... &&`, no `git -C`, no pipes), or they are denied.
- Commands, protected paths and limits are in `.harness/config.yml` (copied as `context/config.json`).
- Never touch a protected path, never merge, never force-push, never deploy to production.
- Finish every stage by writing `stage-result.json` in the run directory as the prompt describes.
- Stop and hand over to a human (outcome `needs_human`) only for the stop conditions in your stage file.
