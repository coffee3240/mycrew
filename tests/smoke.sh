#!/usr/bin/env bash
# End-to-end smoke test with fake agent/tracker adapters (no Orca, no network, no tokens).
#   bash tests/smoke.sh
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKILL="$ROOT/skills/mycrew"
FIX="$ROOT/tests/fixtures"
export HARNESS_NO_PYYAML="${HARNESS_NO_PYYAML:-1}"   # exercise the built-in YAML parser
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com
T="${KEEP:-$(mktemp -d)}"; mkdir -p "$T"; trap '[ -n "${BOARD_PID:-}" ] && kill "$BOARD_PID" 2>/dev/null; [ -z "${KEEP:-}" ] && rm -rf "$T"; true' EXIT
pass=0
ok() { pass=$((pass + 1)); echo "  ok  $1"; }
fail() { echo "  FAIL $1"; exit 1; }
field() { python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2]))" "$1" "$2"; }

echo "== setup sample repo"
R="$T/repo"; mkdir -p "$R/.github/workflows" "$R/tests"
cd "$R"; git init -q -b main
printf 'def add(a, b):\n    return a - b\n' > app.py
printf 'import unittest\nfrom app import add\n\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(add(1, 2), 3)\n' > test_app.py
printf '[project]\nname = "demo"\n[tool.pytest.ini_options]\n' > pyproject.toml
printf 'jobs:\n  t:\n    steps:\n      - run: python -m unittest -q\n      - run: ruff check .\n' > .github/workflows/ci.yml
printf '## Summary\n\n## Testing\n\n- [ ] Screenshot of the UI change\n- [ ] Tests added\n' > .github/pull_request_template.md
printf '# Existing\n\nKeep me.\n' > CLAUDE.md
git remote add origin https://github.com/example/demo.git
git add -A && git commit -qm init

echo "== detect"
python3 "$SKILL/scripts/detect.py" . > "$T/detect.json"
[ "$(field "$T/detect.json" 'd["github_repo"]')" = "example/demo" ] && ok "github repo detected" || fail "github repo"
[ "$(field "$T/detect.json" 'd["commands"]["test"]')" = "python -m pytest -q" ] && ok "test command guessed" || fail "test cmd"
field "$T/detect.json" 'd["suggested"]["human_checks"]' | grep -q Screenshot && ok "human check from PR template" || fail "human checks"
field "$T/detect.json" 'd["suggested"]["verify_must_pass"]' | grep -q "ruff check" && ok "must-pass from CI" || fail "ci cmds"

echo "== install"
cat > "$T/answers.json" <<'EOF'
{"base_branch": "main",
 "tracker": {"type": "github", "github": {"repo": "example/demo"}},
 "commands": {"test": "python3 -m unittest -q"},
 "budget": {"plan": "subscription", "tier": "max"},
 "protected_paths": ["migrations/**"],
 "interview": {"plan_stop_when": ["The change alters a public API"],
               "human_checks": ["Screenshot of the UI change"],
               "review_perspectives": ["correctness", "tests"],
               "pr_must_include": ["Summary", "Testing"]},
 "pr_template_path": ".github/pull_request_template.md"}
EOF
python3 "$SKILL/scripts/install.py" . --answers "$T/answers.json" > "$T/written.txt"
grep -q ".harness/adapters/trackers/github.sh" "$T/written.txt" && ok "github adapter installed" || fail "adapter"
grep -q "jira.sh" "$T/written.txt" && fail "jira adapter should not be installed" || ok "unused trackers skipped"
grep -q "Keep me." CLAUDE.md && grep -q "mycrew:begin" CLAUDE.md && ok "CLAUDE.md merged" || fail "claude md"
grep -q "The change alters a public API" .harness/rules/01-plan.md && ok "interview -> 01-plan" || fail "01"
grep -q "Screenshot of the UI change" .harness/rules/03-verify.md && ok "interview -> 03-verify" || fail "03"
grep -q "{{" .harness/rules/*.md && fail "unfilled placeholder" || ok "no placeholders left"
grep -q ".harness/runs/" .gitignore && ok "gitignore" || fail "gitignore"
python3 "$SKILL/scripts/install.py" . --answers "$T/answers.json" >/dev/null 2>&1 && fail "reinstall without --force" || ok "reinstall guarded"
python3 "$SKILL/scripts/install.py" . --answers "$T/answers.json" --force >/dev/null && ok "reinstall --force"
[ "$(grep -c 'mycrew:begin' CLAUDE.md)" = 1 ] && ok "block not duplicated" || fail "dup block"

echo "== config parsing (built-in YAML)"
python3 - <<'EOF'
import importlib.util, os, sys
spec = importlib.util.spec_from_file_location("h", ".harness/bin/harness.py"); h = importlib.util.module_from_spec(spec); spec.loader.exec_module(h)
c = h.parse_yaml(open(".harness/config.yml").read())
assert c["commands"]["test"] == "python3 -m unittest -q", c["commands"]
assert c["commands"]["build"] is None
assert c["protected_paths"] == ["migrations/**"], c["protected_paths"]
assert c["verify"]["human_checks"] == ["Screenshot of the UI change"]
assert c["budget"]["max_turns_per_issue"] == 300 and c["budget"]["max_usd_per_issue"] is None
assert c["review"]["perspectives"] == ["correctness", "tests"]
assert c["agents"]["options"]["claude-code"]["model"] is None
assert c["permissions"]["allow"] == []
try:
    import yaml
    assert yaml.safe_load(open(".harness/config.yml").read()) == c, "pyyaml disagrees"
    print("  (matches PyYAML)")
except ImportError:
    pass
EOF
ok "config.yml parses"

echo "== doctor (no Orca here)"
if PATH="/usr/bin:/bin" .harness/bin/doctor.sh > "$T/doctor.txt" 2>&1; then fail "doctor should fail without orca"; fi
grep -q "Orca" "$T/doctor.txt" && ok "doctor stops with Orca guidance" || fail "doctor msg"
if PATH="/usr/bin:/bin" .harness/bin/new-worker.sh 1 >/dev/null 2>&1; then fail "run should stop at doctor"; else ok "run stops at doctor"; fi

echo "== wire fake adapters"
cp "$FIX/fake-agent.sh" .harness/adapters/agents/fake.sh
cp "$FIX/fake-tracker.sh" .harness/adapters/trackers/github.sh
sed -i.bak 's/writer: "claude-code"/writer: "fake"/; s/reviewer: "claude-code"/reviewer: "fake"/' .harness/config.yml
sed -i.bak '/^ci:/,/^$/s/enabled: true/enabled: false/' .harness/config.yml
git add -A && git commit -qm "install harness"
H=".harness/bin/harness.py"
newwt() { git worktree add -q -b "harness/GH-$1" "$T/wt$1" main; }

echo "== happy path"
echo happy > .fake-scenario; newwt 1
python3 $H worker 1 --worktree "$T/wt1" > /dev/null
S=.harness/status/GH-1.json
[ "$(field $S 'd["stage"]')" = merge_wait ] && ok "reached merge_wait" || fail "stage $(field $S 'd["stage"]')"
[ "$(field $S 'd["needs_human"]')" = merge_approval ] && ok "needs merge approval" || fail "needs"
[ "$(field $S 'd["attempts"]["review"]')" = 2 ] && ok "review loop ran 2 rounds" || fail "review rounds"
[ "$(field $S 'd["attempts"]["verify"]')" = 2 ] && ok "verify ran after each implement" || fail "verify $(field $S 'd["attempts"]["verify"]')"
[ "$(field $S 'd["pr"]')" = "https://github.com/example/demo/pull/7" ] || [ "$(field $S 'd["pr"]')" = "https://github.com/example/repo/pull/7" ] && ok "PR recorded" || fail "pr"
[ "$(field $S 'd["metrics"]["turns"] > 0')" = True ] && ok "turns counted" || fail "turns"
[ -f .harness/runs/GH-1/retro.md ] && ok "retro written" || fail "retro"
grep -q "link-pr 1" .harness/tracker-calls.log && ok "tracker linked PR" || fail "link"
[ -f .harness/runs/GH-1/context/rules/04-review.md ] && ok "rules snapshot in run dir" || fail "snapshot"
{ python3 $H run 1 --resume 2>&1 || true; } | grep -q "waiting for a human merge" && ok "resume refused at merge wait" || fail "resume guard"

echo "== ambiguous requirements -> answer -> resume"
echo ambiguous > .fake-scenario; newwt 2
python3 $H worker 2 --worktree "$T/wt2" > /dev/null
S=.harness/status/GH-2.json
[ "$(field $S 'd["needs_human"]')" = ambiguous_requirements ] && ok "stopped on ambiguity" || fail "ambiguous"
[ -f .harness/runs/GH-2/questions.md ] && ok "questions written" || fail "questions"
echo "KRW" > .harness/runs/GH-2/answers.md
python3 - <<'EOF'
import json; p=".harness/status/GH-2.json"; d=json.load(open(p)); d["state"]="running"; d["needs_human"]=None; json.dump(d, open(p,"w"))
EOF
python3 $H worker 2 --worktree "$T/wt2" > /dev/null
[ "$(field $S 'd["stage"]')" = merge_wait ] && ok "continued after answer" || fail "resume $(field $S 'd["stage"]')"
[ "$(field $S 'd["metrics"]["human_interventions"]')" = 2 ] && ok "interventions counted (answer + merge)" || fail "interventions $(field $S 'd["metrics"]["human_interventions"]')"

echo "== same verify failure twice -> repeated_failure"
echo verifyfail > .fake-scenario; newwt 3
python3 $H worker 3 --worktree "$T/wt3" > /dev/null
S=.harness/status/GH-3.json
[ "$(field $S 'd["needs_human"]')" = repeated_failure ] && ok "stopped on repeated failure" || fail "rf $(field $S 'd["needs_human"]')"
[ "$(field $S 'd["attempts"]["verify"]')" = 2 ] && ok "after exactly 2 verify attempts" || fail "attempts"

echo "== protected path"
echo protected > .fake-scenario; newwt 4
python3 $H worker 4 --worktree "$T/wt4" > /dev/null
[ "$(field .harness/status/GH-4.json 'd["needs_human"]')" = protected_path ] && ok "stopped on protected path" || fail "protected"

echo "== budget cap"
sed -i.bak 's/max_turns_per_issue: 300/max_turns_per_issue: 4/' .harness/config.yml
echo happy > .fake-scenario; newwt 5
python3 $H worker 5 --worktree "$T/wt5" > /dev/null
[ "$(field .harness/status/GH-5.json 'd["needs_human"]')" = budget_exceeded ] && ok "stopped on turn cap" || fail "budget"
sed -i.bak 's/max_turns_per_issue: 4/max_turns_per_issue: 300/' .harness/config.yml

echo "== run through the Orca launcher (fake orca CLI)"
echo happy > .fake-scenario
export FAKE_ORCA_LOG="$T/orca.log"
PATH="$FIX/bin:$PATH" python3 $H run 6 > "$T/run6.txt"
grep -q "orca worktree create --repo path:$R --name harness-GH-6 --branch harness/GH-6 --setup skip --json --issue 6" "$FAKE_ORCA_LOG" && ok "orca worktree create flags" || { cat "$FAKE_ORCA_LOG"; fail "orca create"; }
grep -q "orca terminal create --worktree path:" "$FAKE_ORCA_LOG" && ok "orca terminal started worker" || fail "orca terminal"
[ "$(field .harness/status/GH-6.json 'd["stage"]')" = merge_wait ] && ok "worker in Orca terminal reached merge_wait" || { cat "$FAKE_ORCA_LOG.terminal"; fail "run6"; }
{ PATH="$FIX/bin:$PATH" python3 $H run 6 2>&1 || true; } | grep -q "already has a status" && ok "duplicate run refused" || fail "dup run"

echo "== status and retro"
python3 $H status > "$T/status.txt"
grep -q "지금 머지\|리뷰 요청" "$T/status.txt" && grep -q "보류" "$T/status.txt" && ok "status table buckets" || { cat "$T/status.txt"; fail "status"; }
python3 $H retro | grep -q summary.md && grep -q "repeated_failure" .harness/runs/_retro/summary.md && ok "retro summary" || fail "retro"

echo "== dashboard (read-only)"
PORT=$((20000 + RANDOM % 20000))
python3 $H board --port $PORT > /dev/null 2>&1 & BOARD_PID=$!
for _ in $(seq 1 30); do curl -fs "http://127.0.0.1:$PORT/api/status" >/dev/null 2>&1 && break; sleep 0.2; done
curl -fs "http://127.0.0.1:$PORT/" | grep -q "mycrew 보고판" && ok "board page" || fail "board html"
curl -fs "http://127.0.0.1:$PORT/api/status" | python3 -c 'import json,sys; d=json.load(sys.stdin); b={i["issue"]:i["bucket"] for i in d["issues"]}; assert b["GH-1"]=="review_request" and b["GH-2"]=="review_request" and b["GH-3"]=="on_hold", b' && ok "board buckets" || fail "buckets"
curl -fs "http://127.0.0.1:$PORT/api/runs/GH-1/plan.md" | grep -q "# Plan" && ok "board serves run files" || fail "runs"
code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/runs/..%2F..%2Fconfig.yml/x.md"); [ "$code" = 404 ] && ok "no path traversal" || fail "traversal $code"
code=$(curl -s -o /dev/null -w '%{http_code}' -X POST "http://127.0.0.1:$PORT/api/status"); [ "$code" = 405 ] && ok "POST refused (view only)" || fail "post $code"

echo
echo "all $pass checks passed"
