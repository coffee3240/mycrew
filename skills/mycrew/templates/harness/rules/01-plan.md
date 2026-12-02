# 01 Plan

Goal: turn the issue into a plan another engineer could implement without asking you anything.

Write `plan.md` in the run directory with these sections:

1. **Acceptance criteria**: numbered, each one checkable by a test or a command.
2. **Scope**: what changes and, just as important, what stays out of scope.
3. **Files to touch**: expected paths. If any matches a protected path in config, stop (see below).
4. **Test plan**: which tests you add or change, and which config commands must pass.
5. **Risks**: anything a reviewer should look at closely.

If the human answered earlier questions, they are in `answers.md` in the run directory. Use them.

## When to stop and ask

Stop with outcome `needs_human`, reason `ambiguous_requirements`, and write your questions to
`questions.md` (each with your suggested default answer) when:

{{PLAN_STOP_WHEN}}

Do not stop for things you can decide from the code, the issue or existing conventions.
Pick the conservative option and note it under Risks instead.
