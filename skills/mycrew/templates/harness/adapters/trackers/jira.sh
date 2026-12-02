#!/usr/bin/env bash
# Tracker adapter: Jira Cloud (REST v3, basic auth with an API token).
#   fetch   <KEY-123>          print the issue as Markdown
#   comment <KEY-123> <file>   add a comment
#   link-pr <KEY-123> <url>    add a comment with the PR link
# Env: HARNESS_JIRA_BASE_URL (https://your.atlassian.net), JIRA_EMAIL, JIRA_API_TOKEN
set -euo pipefail
action="${1:?action}"; id="${2:?issue}"
base="${HARNESS_JIRA_BASE_URL:?set tracker.jira.base_url in .harness/config.yml}"
: "${JIRA_EMAIL:?export JIRA_EMAIL}"; : "${JIRA_API_TOKEN:?export JIRA_API_TOKEN}"
api() { curl -fsS -u "$JIRA_EMAIL:$JIRA_API_TOKEN" -H "Accept: application/json" -H "Content-Type: application/json" "$@"; }

adf_comment() {  # wrap plain text into an Atlassian Document Format body
  python3 -c '
import json, sys
text = sys.stdin.read()
paras = [{"type": "paragraph", "content": [{"type": "text", "text": p}]} for p in text.split("\n\n") if p.strip()]
print(json.dumps({"body": {"type": "doc", "version": 1, "content": paras}}))'
}

case "$action" in
  fetch)
    api "$base/rest/api/3/issue/$id?fields=summary,description,comment,labels,status" | python3 -c '
import json, sys
d = json.load(sys.stdin); f = d["fields"]
def text(node):
    if not node: return ""
    if isinstance(node, str): return node
    t = node.get("text", "")
    kids = "".join(text(c) for c in node.get("content", []))
    sep = "\n\n" if node.get("type") in ("paragraph", "heading", "listItem", "codeBlock") else ""
    return t + kids + sep
print("# {}\n".format(f["summary"]))
print("- Tracker: Jira {} (status: {})".format(d["key"], (f.get("status") or {}).get("name", "?")))
if f.get("labels"): print("- Labels: " + ", ".join(f["labels"]))
print("\n## Description\n\n" + (text(f.get("description")).strip() or "(empty)"))
cs = (f.get("comment") or {}).get("comments", [])
if cs:
    print("\n## Comments")
    for c in cs:
        print("\n**{}**: {}".format((c.get("author") or {}).get("displayName", "?"), text(c.get("body")).strip()))
' ;;
  comment) adf_comment < "${3:?file}" | api -X POST "$base/rest/api/3/issue/$id/comment" -d @- >/dev/null ;;
  link-pr) echo "mycrew opened a PR: ${3:?url}" | adf_comment | api -X POST "$base/rest/api/3/issue/$id/comment" -d @- >/dev/null ;;
  *) echo "unknown action $action" >&2; exit 2 ;;
esac
