# 03 Verify

The harness runs these commands in order in your working tree. A failure sends you back to
implement with the log path. The same failure twice stops the run (`repeated_failure`).

{{VERIFY_COMMANDS}}

## Must also pass

{{VERIFY_MUST_PASS}}

## Checked by a human, not by you

You cannot tick these. They go into the PR body as an unchecked checklist and onto the dashboard.

{{HUMAN_CHECKS}}

When you fix a verify failure, fix the cause, not the test. Never skip, disable or loosen a test
to get green.
