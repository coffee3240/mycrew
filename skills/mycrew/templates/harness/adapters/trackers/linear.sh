#!/usr/bin/env bash
# Tracker adapter: Linear (GraphQL API with a personal API key).
#   fetch   <ENG-123>          print the issue as Markdown
#   comment <ENG-123> <file>   add a comment
#   link-pr <ENG-123> <url>    add a comment with the PR link
# Env: LINEAR_API_KEY
set -euo pipefail
action="${1:?action}"; id="${2:?issue}"
: "${LINEAR_API_KEY:?export LINEAR_API_KEY}"

gql() {  # gql <query> <variables-json>
  python3 -c 'import json,sys; print(json.dumps({"query": sys.argv[1], "variables": json.loads(sys.argv[2])}))' "$1" "$2" |
    curl -fsS https://api.linear.app/graphql -H "Authorization: $LINEAR_API_KEY" -H "Content-Type: application/json" -d @-
}
Q_ISSUE='query($id:String!){issue(id:$id){id identifier title description url state{name} labels{nodes{name}} comments{nodes{body user{name}}}}}'
M_COMMENT='mutation($issueId:String!,$body:String!){commentCreate(input:{issueId:$issueId,body:$body}){success}}'

issue_uuid() { gql "$Q_ISSUE" "{\"id\":\"$id\"}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"]["issue"]["id"])'; }
post() {
  local uuid body; uuid="$(issue_uuid)"; body="$1"
  gql "$M_COMMENT" "$(python3 -c 'import json,sys; print(json.dumps({"issueId": sys.argv[1], "body": sys.argv[2]}))' "$uuid" "$body")" >/dev/null
}

case "$action" in
  fetch)
    gql "$Q_ISSUE" "{\"id\":\"$id\"}" | python3 -c '
import json, sys
d = json.load(sys.stdin)
if d.get("errors"): sys.exit("linear: " + json.dumps(d["errors"]))
i = d["data"]["issue"]
print("# {}\n".format(i["title"]))
print("- Tracker: Linear {} ({}), state: {}".format(i["identifier"], i["url"], i["state"]["name"]))
labels = ", ".join(l["name"] for l in i["labels"]["nodes"])
if labels: print(f"- Labels: {labels}")
print("\n## Description\n\n" + (i.get("description") or "(empty)"))
cs = i["comments"]["nodes"]
if cs:
    print("\n## Comments")
    for c in cs:
        print("\n**{}**: {}".format((c.get("user") or {}).get("name", "?"), c["body"]))
' ;;
  comment) post "$(cat "${3:?file}")" ;;
  link-pr) post "mycrew opened a PR: ${3:?url}" ;;
  *) echo "unknown action $action" >&2; exit 2 ;;
esac
