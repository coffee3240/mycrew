# 06 Retro

Write `retro.md` in the run directory after the run stops (merge wait or any stop condition).

1. **Outcome**: final stage, stop reason, turns, review rounds, verify attempts.
2. **Where it got stuck**: each point where work was redone or a human was needed, with the cause.
3. **Rule changes**: concrete proposals, each naming the rule file and the exact lines to add or
   change. Only propose changes that would have prevented a real problem in this run.
4. **Config changes**: commands, protected paths, or limits that should change.

Do not edit rule files yourself. A human collects retros (`.harness/bin/retro.sh`) and approves rule
changes as a separate PR.
