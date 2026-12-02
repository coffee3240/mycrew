# 02 Implement

- Work on branch `{{BRANCH_PREFIX}}<issue>` in your working tree; it is already checked out.
- Stay inside the plan's scope. If the plan turns out wrong, update `plan.md` first and say why.
- Commit in small, reviewable steps. Message format: `<type>: <summary> (<issue>)`, for example
  `fix: retry failed payment once (GH-123)`. Types: feat, fix, refactor, test, docs, chore.
- Add or update tests for each acceptance criterion.
- Protected paths (never edit; stop with reason `protected_path` if the work needs them):
{{PROTECTED_PATHS}}
- If the prompt includes feedback (a failing verify log or review findings), fix that first and
  touch nothing else.
- Leave the tree clean: everything committed, no stray debug files.
