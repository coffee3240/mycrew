#!/usr/bin/env bash
# Tracker adapter: GitHub Issues (uses the gh CLI and its login).
#   fetch   <number>          print the issue as Markdown
#   comment <number> <file>   add a comment with the file's contents
#   link-pr <number> <url>    note the PR on the issue
# Env: HARNESS_GITHUB_REPO (owner/name; empty = the current repo)
set -euo pipefail
action="${1:?action}"; id="${2:?issue}"
repo=(); [ -n "${HARNESS_GITHUB_REPO:-}" ] && repo=(--repo "$HARNESS_GITHUB_REPO")

case "$action" in
  fetch)
    gh issue view "$id" "${repo[@]}" --json number,title,body,url,labels,comments | python3 -c '
import json, sys
d = json.load(sys.stdin)
print("# {}\n".format(d["title"]))
print("- Tracker: GitHub #{} ({})".format(d["number"], d["url"]))
labels = ", ".join(l["name"] for l in d.get("labels", []))
if labels: print(f"- Labels: {labels}")
print("\n## Description\n\n" + (d.get("body") or "(empty)"))
cs = d.get("comments") or []
if cs:
    print("\n## Comments")
    for c in cs:
        print("\n**{}**: {}".format((c.get("author") or {}).get("login", "?"), c.get("body", "")))
' ;;
  comment) gh issue comment "$id" "${repo[@]}" --body-file "${3:?file}" >/dev/null ;;
  link-pr) gh issue comment "$id" "${repo[@]}" --body "mycrew opened a PR: ${3:?url}" >/dev/null ;;
  *) echo "unknown action $action" >&2; exit 2 ;;
esac
