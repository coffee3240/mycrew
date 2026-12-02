#!/usr/bin/env bash
# mycrew prerequisites check. Stops (exit 1) when a required item is missing.
#   doctor.sh                  use .harness/config.yml for the tracker
#   doctor.sh --tracker NAME   before init (github | jira | linear)
set -uo pipefail

tracker=""
[ "${1:-}" = "--tracker" ] && tracker="${2:-}"
if [ -z "$tracker" ]; then
  cfg="$(git rev-parse --show-toplevel 2>/dev/null)/.harness/config.yml"
  [ -f "$cfg" ] && tracker="$(sed -n '/^tracker:/,/^[^ ]/s/^  type: *\([a-z]*\).*/\1/p' "$cfg" | head -1)"
fi

fail=0; warn=0
ok()   { printf '  \033[32m✓\033[0m %s\n' "$1"; }
bad()  { printf '  \033[31m✗\033[0m %s\n    → %s\n' "$1" "$2"; fail=1; }
soft() { printf '  \033[33m!\033[0m %s\n    → %s\n' "$1" "$2"; warn=1; }

echo "mycrew doctor"

# 1. Orca (required). CLI is registered from the app's settings.
orca_app=""
for p in "/Applications/Orca.app" "$HOME/Applications/Orca.app"; do [ -d "$p" ] && orca_app="$p"; done
if command -v orca >/dev/null 2>&1; then
  if orca status --json >/dev/null 2>&1; then ok "Orca CLI ($(command -v orca)), 런타임 연결됨"
  else ok "Orca CLI ($(command -v orca)) — 앱이 꺼져 있으면 run이 'orca open'으로 띄웁니다"; fi
elif [ -n "$orca_app" ]; then
  bad "Orca 앱은 있지만($orca_app) orca CLI가 PATH에 없습니다" \
      "Orca 앱 Settings에서 'Orca CLI'를 등록(Register)한 뒤 새 터미널을 여세요."
else
  bad "Orca가 설치되어 있지 않습니다 (필수)" \
      "macOS: brew install --cask stablyai/orca/orca  (또는 https://github.com/stablyai/orca/releases). 설치 후 Settings에서 Orca CLI 등록."
fi

# 2. Claude Code CLI + login
if command -v claude >/dev/null 2>&1; then
  if [ -n "${ANTHROPIC_API_KEY:-}" ]; then ok "claude CLI, API 키 사용 (ANTHROPIC_API_KEY)"
  elif claude auth status --json 2>/dev/null | grep -q '"loggedIn": *true'; then ok "claude CLI, 로그인됨"
  else soft "claude CLI 로그인 상태를 확인하지 못했습니다" "터미널에서 'claude' 를 한 번 실행해 로그인하세요."; fi
else
  bad "claude CLI가 없습니다 (필수)" "https://docs.claude.com/claude-code 의 설치 방법을 따르세요."
fi

# 3. git + inside a repository
if command -v git >/dev/null 2>&1; then
  if git rev-parse --show-toplevel >/dev/null 2>&1; then ok "git 저장소: $(git rev-parse --show-toplevel)"
  else bad "현재 디렉터리가 git 저장소가 아닙니다" "하네스를 설치할 저장소 루트에서 실행하세요."; fi
else
  bad "git이 없습니다 (필수)" "xcode-select --install 또는 brew install git"
fi

# 4. python3 (harness core), gh (PRs and CI)
if command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))'; then
  ok "python3 $(python3 -c 'import platform; print(platform.python_version())')"
else
  bad "python3 3.8 이상이 필요합니다" "xcode-select --install 또는 brew install python"
fi
if command -v gh >/dev/null 2>&1; then
  if gh auth status >/dev/null 2>&1; then ok "gh CLI, 로그인됨"
  else bad "gh CLI가 로그인되어 있지 않습니다 (PR 생성에 필요)" "gh auth login"; fi
else
  bad "gh CLI가 없습니다 (PR 생성과 CI 확인에 필요)" "brew install gh && gh auth login"
fi

# 5. tracker token (warning only)
case "$tracker" in
  github|"") : ;;  # covered by gh auth
  jira)
    if [ -n "${JIRA_EMAIL:-}" ] && [ -n "${JIRA_API_TOKEN:-}" ]; then ok "Jira 토큰 (JIRA_EMAIL, JIRA_API_TOKEN)"
    else soft "Jira 토큰이 없습니다" "export JIRA_EMAIL=... JIRA_API_TOKEN=... (https://id.atlassian.com/manage-profile/security/api-tokens)"; fi ;;
  linear)
    if [ -n "${LINEAR_API_KEY:-}" ]; then ok "Linear API 키 (LINEAR_API_KEY)"
    else soft "Linear API 키가 없습니다" "export LINEAR_API_KEY=... (Linear Settings → API → Personal API keys)"; fi ;;
  *) soft "알 수 없는 트래커: $tracker" "config.yml의 tracker.type을 github, jira, linear 중 하나로 설정하세요." ;;
esac

if [ $fail -ne 0 ]; then echo; echo "필수 조건이 빠져 있어 멈춥니다. 위 안내대로 설치한 뒤 다시 실행하세요."; exit 1; fi
[ $warn -ne 0 ] && { echo; echo "경고가 있지만 계속할 수 있습니다."; }
exit 0
