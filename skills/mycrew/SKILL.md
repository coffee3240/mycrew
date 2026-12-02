---
name: mycrew
description: Set up and run "mycrew", an AI team harness where a Claude Code worker takes one issue from plan to pull request and a separate reviewer session reviews it, with humans only at stop conditions and merge. Use when the user wants to install the harness in a repository (init), run an issue through it (run), see the status board (status), or turn retros into rule changes (retro). Requires Orca on the local machine.
---

# mycrew

**Requirement: local machine with Orca installed** (https://github.com/stablyai/orca, CLI registered in
Orca Settings). The harness also needs `claude`, `git`, `gh` (logged in) and `python3`.
It does not run in cloud sessions.

The skill is an installer plus a thin front door. All real work is done by files it writes into the
repository (`AGENTS.md`, `CLAUDE.md`, `.harness/`), so the repository keeps working without the skill.

Talk to the user in their language (Korean if they write Korean). Agent-facing rule files stay in English.

`$SKILL` below means this skill's directory (the folder containing this file).

Pick the action from the user's request: `init`, `run <issue>`, `status`, or `retro`.
If unclear, ask with one short question.

---

## init

Goal: install the harness into the current repository after a short, skippable interview.

1. **Prerequisites.** Run `bash $SKILL/templates/harness/bin/doctor.sh --tracker github` from the repo root
   (use the tracker the user names, if they already said one). If it exits non-zero, show the output,
   explain what to install, and **stop without writing anything**.
2. **Detect.** Run `python3 $SKILL/scripts/detect.py .` and read the JSON. If `existing.harness` is true,
   tell the user mycrew is already installed and ask whether to regenerate config and rules
   (`--force`; status/ and runs/ are kept). Stop if they say no.
3. **Interview.** Ask these in order, as few messages as possible. Every question can be skipped
   ("skip", "기본값", empty). Always show the pre-filled draft from detection so the user only confirms
   or edits. Use the AskUserQuestion tool when it is available.
   - **Tracker**: GitHub Issues, Jira, or Linear (default: `tracker_guess`). Jira needs base URL and
     project key; Linear needs the team key. GitHub needs `owner/name` (default `github_repo`).
   - **Plan**: subscription (Pro or Max) or API key. Default from `plan_guess` (API key if
     `ANTHROPIC_API_KEY` is set). Confirm it. Subscription uses turn caps only; API adds dollar caps.
   - **Commands**: build / lint / test from `commands`. Show them; the user corrects.
   - **01-plan, when to stop and ask** (e.g. API change, data schema, user-visible behavior). Default:
     only when acceptance criteria cannot be written. Pre-fill from `suggested.plan_stop_when`.
   - **03-verify, must-pass commands and things the human checks personally** (e.g. UI screenshot,
     performance numbers). Pre-fill from `suggested.verify_must_pass` (CI commands) and
     `suggested.human_checks` (PR template checkboxes).
   - **04-review, perspectives that matter** (e.g. performance, backward compatibility, naming, error
     handling). Default: correctness, security, tests, simplicity.
   - **05-pr, what every PR must contain** (e.g. screenshots, migration notes, rollback). Pre-fill from
     the PR template headings (`suggested.pr_must_include`); default: plan summary, test results,
     review summary, issue link.
   - **Protected paths**: show the defaults from `$SKILL/scripts/install.py` (`DEFAULT_PROTECTED`) and
     ask for additions or removals. Say these will be tuned at the pilot.
4. **Write answers** to a temp file as JSON in the shape documented at the top of
   `$SKILL/scripts/install.py`. Include `pr_template_path` when detection found one.
   Skipped answers are simply left out.
5. **Install.** Run `python3 $SKILL/scripts/install.py . --answers <file>` (add `--force` only if the user
   agreed in step 2). It prints every file it wrote.
6. **Review with the user.** Show `git status` and `git diff --stat`, then summarize: tracker, plan and
   budget caps, verify commands, human checks, review perspectives, protected paths. Point to
   `.harness/README.md` (Korean guide). Ask the user to review, then offer to commit
   (`chore: install mycrew harness`). Do not commit without their OK.
7. Tell them the next steps: `.harness/bin/new-worker.sh <issue>` to start, `.harness/bin/board.sh`
   for the dashboard.

## run <issue>

1. Check `.harness/config.yml` exists; if not, offer `init`.
2. Run `.harness/bin/new-worker.sh <issue>` (it runs doctor first). For a blocked issue the user wants to
   continue, add `--resume` (after they answered in `.harness/runs/<issue>/answers.md`, if the stop was
   `ambiguous_requirements`).
3. Report where it started (the Orca worktree) and how to watch it: the Orca card's terminal, or
   `.harness/bin/board.sh`. Do not drive the worker yourself; the harness runs it in Orca.

## status

Run `.harness/bin/status.sh` and summarize it as: merge now / review requested / answer needed /
on hold / running, with PR links and stop reasons. Mention `.harness/bin/board.sh` for the live board.

## retro

1. Run `.harness/bin/retro.sh`; it writes `.harness/runs/_retro/summary.md` with stop-reason counts and
   every run's `retro.md`.
2. Read it and draft rule changes: only changes that would have prevented a real problem in a run.
   Group them per rule file (`.harness/rules/0X-*.md`) or `config.yml`.
3. Show the drafts to the user. With their OK, apply them on a new branch `harness/retro-<date>` and open
   a PR. Never apply rule changes without approval.

## Notes

- Never merge PRs, never enable auto-merge, never deploy to production.
- The dashboard is read-only in phase 1.
- Other agents: add `.harness/adapters/agents/<name>.sh` implementing `run <stage> <worktree>` and
  `review <perspective> <worktree>` (see `claude-code.sh`), then set `agents.writer` / `agents.reviewer`.
