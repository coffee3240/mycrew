# mycrew

**내 AI 팀을 저장소에 까는 Claude Code 플러그인.** 이슈 하나를 넣으면 워커 세션이 계획부터 PR까지
진행하고, 작성 맥락이 없는 별도 리뷰 세션이 리뷰합니다. 사람은 정해진 정지 조건과 머지 때만 개입합니다.
[채널톡의 AI 팀 사례](https://tech.channel.io/kr/articles/d87a6773)를 참고했고, 지금은 1단계(워커 + 리뷰어 루프)입니다.

> **필수 조건:** 로컬 macOS/Linux에 [Orca](https://github.com/stablyai/orca)가 설치돼 있고 Orca CLI가 등록돼 있어야 합니다.
> 그 외 `claude`, `git`, `gh`(로그인), `python3` 3.8+가 필요합니다. `doctor.sh`가 모두 점검합니다.

## 설치

Claude Code에서:

```
/plugin marketplace add coffee3240/mycrew
/plugin install mycrew@mycrew
```

## 사용

하네스를 깔 저장소에서 Claude Code를 열고 말로 요청하면 됩니다.

| 요청 예 | 하는 일 |
|---|---|
| "mycrew init 해줘" | 필수 조건 점검 → 저장소 감지 → 짧은 인터뷰(건너뛰기 가능) → `AGENTS.md`, `CLAUDE.md`, `.harness/` 생성 |
| "mycrew로 123번 이슈 돌려줘" | Orca에 worktree + 터미널을 만들고 워커 루프 시작 |
| "mycrew 상태 보여줘" | 지금 머지 / 리뷰 요청 / 답변 필요 / 보류 / 진행 중 요약 |
| "mycrew 회고 정리해줘" | 실행별 회고를 모아 규칙 변경 PR 초안 작성 (승인 후 PR) |

설치 후에는 스킬 없이도 저장소 안의 스크립트로 돌아갑니다.

```
.harness/bin/new-worker.sh 123          # 이슈 실행 (멈춘 이슈는 --resume)
.harness/bin/status.sh                  # 상태 표
.harness/bin/board.sh                   # 보고판 http://127.0.0.1:7420 (보기 전용)
```

## init 인터뷰

모든 질문은 건너뛸 수 있고, 저장소에서 읽을 수 있는 것(CONTRIBUTING, PR 템플릿, CI, 린터 설정)은 초안으로
먼저 보여줍니다.

| 규칙 파일 | 묻는 것 | 답이 없을 때 |
|---|---|---|
| `01-plan.md` | 언제 멈추고 물어봐야 하는가 | 수용 기준을 세울 수 없을 때만 |
| `03-verify.md` | 반드시 통과할 명령, 사람이 직접 확인할 것 | config의 build/lint/test |
| `04-review.md` | 중요한 리뷰 관점 | 정확성, 보안, 테스트, 단순성 |
| `05-pr.md` | PR에 꼭 들어갈 것 | PR 템플릿, 없으면 계획·테스트·리뷰 요약 |

트래커(GitHub Issues, Jira, Linear)와 요금제(구독 Pro/Max 또는 API 키)도 init에서 고릅니다.
구독이면 턴 수 상한만, API 키면 달러 상한까지 겁니다. 기본 수치는 파일럿 전 임시값입니다.

## 구조

```
.claude-plugin/          플러그인·마켓플레이스 매니페스트
skills/mycrew/
  SKILL.md               init / run / status / retro 진행 방법 (Claude용)
  scripts/detect.py      저장소 감지 (명령, CI, PR 템플릿, 트래커, 요금제 추정)
  scripts/install.py     인터뷰 답변으로 파일 생성
  templates/             저장소에 깔리는 AGENTS.md, CLAUDE.md, .harness/
    harness/bin/harness.py   단계 루프, 정지 조건, 상태 계약, 보고판 서버 (표준 라이브러리만 사용)
    harness/adapters/        agents/claude-code.sh, launchers/orca.sh, trackers/{github,jira,linear}.sh
tests/smoke.sh           가짜 에이전트·트래커·Orca로 전체 흐름 검증
```

단계: intake → plan → implement → verify → review → pr → ci → merge_wait (+ retro).
정지 조건: `ambiguous_requirements`, `merge_approval`, `repeated_failure`, `budget_exceeded`, `protected_path`.
자동 머지와 운영 배포는 하지 않습니다.

## 다른 에이전트 붙이기

`.harness/adapters/agents/<name>.sh`에 `run <stage> <worktree>`와 `review <perspective> <worktree>` 두 동작을
`claude-code.sh`와 같은 계약으로 만들고, `config.yml`의 `agents.writer` / `agents.reviewer`를 바꿉니다.

## 개발

```
bash tests/smoke.sh
```
