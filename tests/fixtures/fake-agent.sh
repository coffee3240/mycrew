#!/usr/bin/env bash
# Fake agent adapter for tests. Behaviour per scenario in $HARNESS_ROOT/.fake-scenario:
#   happy        plan ok, implement commits, review round 1 has 1 must-fix then 0, pr ok
#   ambiguous    plan asks questions unless answers.md exists
#   verifyfail   implement never fixes the failing test
#   protected    implement edits migrations/
set -euo pipefail
action=$1; arg=$2; wt=$3
cd "$wt"
sc=$(cat "$HARNESS_ROOT/.fake-scenario" 2>/dev/null || echo happy)
rd=$HARNESS_RUN_DIR
res() { printf '%s' "$1" > "$rd/stage-result.json"; }
grep -q "Read these first" "$HARNESS_PROMPT_FILE"
if [ "$action" = review ]; then
  out=$(grep -o "Output: write [^ ]*" "$HARNESS_PROMPT_FILE" | awk '{print $3}' | sed 's/\.$//')
  if [ "$sc" = happy ] && [ "$arg" = correctness ] && ! ls "$rd"/review-1-correctness.md >/dev/null 2>&1; then
    printf 'MUST_FIX: 1\n\n## Must fix\n- add a docstring\n' > "$out"
  else
    printf 'MUST_FIX: 0\n\n## Must fix\n\n## Suggestions\n' > "$out"
  fi
  echo '{"exit":0,"turns":2,"cost_usd":0.05,"error":null}'; exit 0
fi
case "$arg" in
  plan)
    if [ "$sc" = ambiguous ] && [ ! -f "$rd/answers.md" ]; then
      echo "1. Which currency? (default: KRW)" > "$rd/questions.md"
      res '{"outcome":"needs_human","reason":"ambiguous_requirements","summary":"currency unclear"}'
    else
      printf '# Plan\n\n1. add() returns sum\n' > "$rd/plan.md"; res '{"outcome":"ok","summary":"plan ok"}'
    fi ;;
  implement)
    case "$sc" in
      verifyfail) echo "# touched" >> app.py ;;
      protected) mkdir -p migrations && echo "x" > migrations/001.sql ;;
      *) printf 'def add(a, b):\n    """Sum."""\n    return a + b\n' > app.py ;;
    esac
    git add -A && git commit -qm "feat: add (GH-1)" || true
    res '{"outcome":"ok","summary":"implemented"}' ;;
  pr) res '{"outcome":"ok","summary":"pr","pr_url":"https://github.com/example/repo/pull/7"}' ;;
  retro) echo "# Retro" > "$rd/retro.md"; res '{"outcome":"ok","summary":"retro"}' ;;
  *) res '{"outcome":"ok"}' ;;
esac
echo '{"exit":0,"turns":3,"cost_usd":0.1,"error":null}'
