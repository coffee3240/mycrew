#!/usr/bin/env bash
# Launcher adapter: Orca (https://github.com/stablyai/orca).
#
#   launch <issue_key>
#
# Creates (or reuses) one Orca worktree for the issue and opens a terminal in it that runs
# the harness worker loop. Env from harness.py: HARNESS_ROOT, HARNESS_BRANCH, HARNESS_RAW_ISSUE,
# HARNESS_TRACKER, HARNESS_WORKER_CMD, HARNESS_EXISTING_WORKTREE, HARNESS_ORCA_REPO (optional).
#
# Uses the documented Orca CLI: `orca status`, `orca open`, `orca worktree create`,
# `orca worktree show`, `orca terminal create`. Flags follow orca.dev/docs/cli/reference;
# if your Orca version differs, this file is the only place to change.
set -euo pipefail

action="${1:?action}"; key="${2:?issue key}"
[ "$action" = "launch" ] || { echo "unknown action: $action" >&2; exit 2; }

command -v orca >/dev/null 2>&1 || {
  echo "Orca CLI(orca)를 찾을 수 없습니다. Orca 앱 Settings에서 'Orca CLI'를 등록하세요." >&2; exit 3; }

if ! orca status --json >/dev/null 2>&1; then
  orca open --json >/dev/null 2>&1 || true
  for _ in $(seq 1 20); do orca status --json >/dev/null 2>&1 && break; sleep 1; done
  orca status --json >/dev/null 2>&1 || { echo "Orca 런타임에 연결할 수 없습니다." >&2; exit 3; }
fi

json_path() {  # find a worktree path in Orca's JSON output
  python3 -c '
import json, sys
def walk(o):
    if isinstance(o, dict):
        for k in ("path", "worktreePath", "worktree_path", "cwd", "root"):
            v = o.get(k)
            if isinstance(v, str) and v.startswith("/"):
                return v
        for v in o.values():
            r = walk(v)
            if r: return r
    elif isinstance(o, list):
        for v in o:
            r = walk(v)
            if r: return r
try:
    print(walk(json.load(sys.stdin)) or "")
except Exception:
    print("")
'
}

name="harness-${key}"
wt="${HARNESS_EXISTING_WORKTREE:-}"
if [ -z "$wt" ] || [ ! -d "$wt" ]; then
  repo_sel="${HARNESS_ORCA_REPO:-path:${HARNESS_ROOT}}"
  create=(orca worktree create --repo "$repo_sel" --name "$name" --branch "$HARNESS_BRANCH" --setup skip --json)
  # Link the GitHub issue to the Orca card when the tracker is GitHub.
  if [ "${HARNESS_TRACKER:-}" = "github" ] && [[ "${HARNESS_RAW_ISSUE:-}" =~ ^[0-9]+$ ]]; then
    create+=(--issue "$HARNESS_RAW_ISSUE")
  fi
  out="$("${create[@]}")"
  wt="$(printf '%s' "$out" | json_path)"
  # Orca creates worktrees in the background; poll `worktree show` until the path exists.
  for _ in $(seq 1 30); do
    [ -n "$wt" ] && [ -d "$wt" ] && break
    sleep 1
    wt="$(orca worktree show --worktree "name:$name" --json 2>/dev/null | json_path)"
  done
  [ -n "$wt" ] && [ -d "$wt" ] || { echo "Orca worktree 경로를 확인하지 못했습니다: $out" >&2; exit 4; }
fi

orca terminal create --worktree "path:$wt" --title "harness $key" \
  --command "$HARNESS_WORKER_CMD --worktree '$wt'" --json >/dev/null

echo "started $key in Orca worktree: $wt"
