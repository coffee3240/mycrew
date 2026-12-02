#!/usr/bin/env bash
# Agent adapter: Claude Code.
#
# Contract (any agent adapter implements these two actions):
#   run    <stage>       <worktree>   do the stage's work, write $HARNESS_RUN_DIR/stage-result.json
#   review <perspective> <worktree>   write the review file named in the prompt
# Inputs come from env (set by harness.py):
#   HARNESS_PROMPT_FILE, HARNESS_MAX_TURNS, HARNESS_RUN_DIR, HARNESS_LOG_PREFIX,
#   HARNESS_ALLOWED_TOOLS / HARNESS_DISALLOWED_TOOLS (newline separated), HARNESS_MODEL, HARNESS_MAX_USD
# Output: last stdout line is one JSON object:
#   {"exit": <code>, "turns": <n>, "cost_usd": <x>, "session_id": "...", "error": null|"usage_limit"|"agent_error", "message": "..."}
set -uo pipefail

action="${1:?action}"; arg="${2:?stage or perspective}"; wt="${3:?worktree}"
cd "$wt" || { echo '{"exit":2,"error":"agent_error","message":"worktree missing"}'; exit 2; }

args=(-p --output-format json --max-turns "${HARNESS_MAX_TURNS:-40}" --add-dir "$HARNESS_RUN_DIR")
[ -n "${HARNESS_MODEL:-}" ] && args+=(--model "$HARNESS_MODEL")
[ -n "${HARNESS_MAX_USD:-}" ] && args+=(--max-budget-usd "$HARNESS_MAX_USD")

allowed=(); disallowed=()
if [ "$action" = "review" ]; then
  # Reviewer: fresh session, no history from the writer, read-only except its output file.
  allowed=(Read Glob Grep Write "Bash(git diff:*)" "Bash(git log:*)" "Bash(git show:*)")
  disallowed=(Edit "Bash(git commit:*)" "Bash(git push:*)" WebFetch WebSearch)
else
  while IFS= read -r t; do [ -n "$t" ] && allowed+=("$t"); done <<< "${HARNESS_ALLOWED_TOOLS:-}"
  while IFS= read -r t; do [ -n "$t" ] && disallowed+=("$t"); done <<< "${HARNESS_DISALLOWED_TOOLS:-}"
fi
[ ${#allowed[@]} -gt 0 ] && args+=(--allowedTools "${allowed[@]}")
[ ${#disallowed[@]} -gt 0 ] && args+=(--disallowedTools "${disallowed[@]}")

out_json="${HARNESS_LOG_PREFIX:-/tmp/harness}.json"
err_log="${HARNESS_LOG_PREFIX:-/tmp/harness}.stderr"
claude "${args[@]}" < "$HARNESS_PROMPT_FILE" > "$out_json" 2> "$err_log"
code=$?

python3 - "$out_json" "$code" "$err_log" <<'PY'
import json, re, sys
path, code, err = sys.argv[1], int(sys.argv[2]), sys.argv[3]
raw = open(path, encoding="utf-8", errors="replace").read().strip()
try:
    d = json.loads(raw.splitlines()[-1]) if raw else {}
except (json.JSONDecodeError, IndexError):
    d = {}
msg = str(d.get("result") or "") or open(err, encoding="utf-8", errors="replace").read()[-1000:]
error = None
limit_pat = re.compile(r"usage limit|limit reached|rate.?limit|resets? at|credits?_required|requires usage credits", re.I)
if d.get("is_error") or code != 0:
    if limit_pat.search(msg) or d.get("api_error_status") == 429:
        error = "usage_limit"
    elif d.get("subtype") == "error_max_turns":
        error = None  # ran out of stage turns; the harness decides from stage-result.json
    else:
        error = "agent_error"
reset = None
m = re.search(r"resets? (?:at )?([^.\n]+)", msg, re.I)
if m:
    reset = m.group(1).strip()
print(json.dumps({
    "exit": code,
    "turns": d.get("num_turns", 0),
    "cost_usd": d.get("total_cost_usd", 0.0),
    "session_id": d.get("session_id"),
    "error": error,
    "message": msg[:1000],
    "reset_at": reset,
}))
PY
