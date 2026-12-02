# mycrew 하네스

이 저장소에는 AI 팀 하네스(mycrew)가 설치되어 있습니다. 이슈 하나를 넣으면 워커 세션이 계획부터
PR까지 진행하고, 작성 맥락이 없는 별도 리뷰 세션이 리뷰합니다. 사람은 정해진 정지 조건과 머지에만
개입합니다.

## 자주 쓰는 명령

| 하고 싶은 것 | 명령 |
|---|---|
| 필수 조건 점검 (Orca, claude, git, gh, 트래커 토큰) | `.harness/bin/doctor.sh` |
| 이슈 하나 실행 (Orca에 worktree + 터미널 생성) | `.harness/bin/new-worker.sh 123` |
| 멈춘 이슈 이어서 실행 (`runs/<issue>/answers.md`에 답을 적은 뒤) | `.harness/bin/new-worker.sh 123 --resume` |
| 전체 상태 표 | `.harness/bin/status.sh` |
| 보고판 (브라우저, 보기 전용) | `.harness/bin/board.sh` → http://127.0.0.1:7420 |
| 리뷰만 다시 돌리기 | `.harness/bin/review.sh 123 --worktree <path>` |
| 회고 모으기 | `.harness/bin/retro.sh` |

## 파일

- `config.yml`: build/test/lint 명령, 보호 경로, 예산, 트래커, 에이전트, 런처. 커밋합니다.
- `rules/`: 단계별 규칙(영어, 에이전트용). 커밋합니다. 회고 제안을 사람이 승인하면 여기에 반영합니다.
- `adapters/`: 에이전트(claude-code), 런처(orca), 트래커 어댑터. 다른 에이전트를 쓰려면
  `adapters/agents/<name>.sh`를 같은 계약(`run`, `review`)으로 만들고 `config.yml`의 `agents`를 바꿉니다.
- `status/`, `runs/`: 실행 상태와 계획서·리뷰·회고. gitignore 대상입니다.

## 정지 조건 (needs_human)

| 값 | 뜻 | 사람이 할 일 |
|---|---|---|
| `ambiguous_requirements` | 계획 단계에서 수용 기준을 세울 수 없음 | `runs/<issue>/questions.md`를 읽고 `answers.md`에 답한 뒤 `--resume` |
| `merge_approval` | CI 통과 + 리뷰 지적 해소 | 사람 확인 항목을 보고 GitHub에서 머지 |
| `repeated_failure` | 같은 실패 2회, 리뷰 왕복 초과, CI 반복 실패 | 로그를 보고 규칙·코드를 고친 뒤 `--resume` |
| `budget_exceeded` | 턴·비용 상한 또는 사용량 한도 | 한도 리셋 후, 또는 config 상한 조정 후 `--resume` |
| `protected_path` | 보호 경로를 건드리려 함 | 직접 처리하거나 config에서 허용한 뒤 `--resume` |
