# 개발 라이프사이클 — 코드가 운영까지 가는 유일한 경로

> **단일 출처** — 어디서 고치고, 무엇으로 검증하고, 어떻게 운영에 반영하는지. 작업 시작 전 이 문서를 먼저 본다.
> 환경별 격리 상세는 [ENVIRONMENTS.md](ENVIRONMENTS.md), 설치·업데이트 명령은 [INSTALLATION.md](INSTALLATION.md), 운영 CLI 는 [OPERATIONS.md](OPERATIONS.md). 여기선 **흐름과 관문**만 다룬다.

---

## 5가지 원칙 (예외 없음)

1. **소스 수정은 `meetnote-dev` 에서만.** `meetnote`(운영 클론)은 `git pull` 전용 — 브랜치도 파지 않고 파일도 고치지 않는다.
2. **운영 백엔드(8765)의 기동·종료·재기동은 사용자만.** 코드를 반영한 쪽은 "재기동해주세요"라고 알리고 멈춘다.
3. **커밋 = 전체 스위트 통과.** pre-commit 훅이 `run-tests.sh` 를 돌린다. 우회(`--no-verify`) 금지.
4. **태그(`v*`)만이 배포다.** master push 는 배포가 아니다 — CI 는 태그에만 반응한다.
5. **되돌릴 수 있게.** 운영 vault 플러그인을 바꾸기 전엔 백업하고, `data.json`(사용자 설정)은 건드리지 않는다.

---

## 전체 흐름

```mermaid
graph LR
  DEV["[1] meetnote-dev<br/>코드 수정"] -->|"[2] 개발 검증"| VERIFY["8766 백엔드<br/>+ 테스트 vault"]
  VERIFY -->|"[3] run-tests.sh<br/>OFF + ON"| COMMIT["[4] 커밋<br/>pre-commit 게이트"]
  COMMIT -->|"[5] master 머지"| PUSH["origin/master"]
  PUSH -->|"[6] git pull"| PROD["meetnote<br/>운영 클론"]
  PROD -->|"[7] 사용자가 재기동"| RUN["운영 8765 가동"]
  PUSH -.->|"[8] 태그 v* (배포할 때만)"| CI["CI: GitHub Release<br/>+ GHCR 이미지"]
  CI -.->|BRAT 자동 갱신| USERS["사내 사용자"]

  classDef userOnly fill:#ffe9e9,stroke:#d33
  class RUN,CI userOnly
```

붉은 노드 = **사용자만 하는 것** (재기동 · 태그 발행).

---

## 단계별 관문

| 단계 | 어디서 | 무엇을 | 통과 기준 | 누가 |
|:---:|---|---|---|:---:|
| 1 | `meetnote-dev` | 작업 브랜치에서 코드 수정 | — | Claude/사용자 |
| 2 | 8766 백엔드 + 테스트 vault | 실행 경로 확인 (`SERVER_PORT=8766 venv/bin/python server.py`) | 실제 동작 확인 | Claude |
| 3 | repo 루트 | `bash run-tests.sh` · `MEETNOTE_TEST_SSO=1 bash run-tests.sh` | 두 모드 모두 통과 | Claude (사용자 동의 후) |
| 4 | `meetnote-dev` | `git commit` — 훅이 스위트 재실행 | 훅 통과 | Claude |
| 5 | `meetnote-dev` | `git checkout master && git merge --ff-only <브랜치> && git push` | — | 사용자 승인 후 Claude |
| 6 | `meetnote` | `git pull` | 워킹트리 깨끗 | Claude |
| 7 | `meetnote/backend` | `bash start-local.sh` | `/health` 200 | **사용자만** |
| 8 | (배포할 때만) | `git tag v0.x.y && git push origin v0.x.y` | CI 초록 | **사용자만** |

---

## 태그를 언제 다나

master push 와 릴리즈는 **다른 사건**이다.

| 상황 | 태그 | 이유 |
|---|:---:|---|
| 내 맥 운영에만 반영하면 되는 수정 | ✗ | master pull + 로컬 빌드로 충분 |
| 사내 사용자에게 배포해야 하는 변경 | ✓ | BRAT 은 GitHub Release 를 본다 — 태그 없으면 아무에게도 안 나간다 |
| Docker 서버(팀 공용/GPU)를 갱신해야 함 | ✓ | GHCR 이미지가 태그에서 빌드된다 |

CI 트리거 (검증됨, `.github/workflows/`):

| 워크플로 | 트리거 |
|---|---|
| `release.yml` (플러그인 → GitHub Release) | 태그 `v*` |
| `docker.yml` (app 이미지 → GHCR) | 태그 `v*` |
| `docker-base.yml` (base 이미지) | 수동, 또는 master push 중 `backend/requirements.txt`·`Dockerfile.base` 변경 시 |

> 태그 없이 master 에 올리면 **CI 는 아무것도 돌지 않는다.** 버전을 올리기 아까운 작은 수정은 이 경로가 정상이다.

---

## 플러그인이 각 vault 에 들어가는 경로

| 대상 | 방법 | 비고 |
|---|---|---|
| 테스트 vault | `npm run build` (`.vault_path` 따라 자동 복사) | 개발 중 기본 |
| 운영 vault (`~/Works/MeOps`) | `MEETNOTE_VAULT=~/Works/MeOps npm run build`, 또는 `main.js`·`manifest.json`·`styles.css` 수동 복사 | **백업 먼저**, `data.json` 은 절대 덮지 않음. 교체 후 옵시디안 `Cmd+R` |
| 사내 사용자 | BRAT (GitHub Release 자동 감지) | 태그 발행이 선행돼야 함 |

---

## 검증 로그 · 산출물 위치

| 무엇 | 경로 |
|---|---|
| E2E 실시간 로그 | `/tmp/meetnote-test-e2e.log` |
| 백엔드 pytest 로그 | `/tmp/meetnote-test-backend.log` |
| 테스트 서버(8766) 로그 | `/tmp/meetnote-server.log` |
| 테스트 옵시디안 로그 | `/tmp/meetnote-obsidian.log` |
| 결과 리포트 | `.internal/testing/TEST_REPORT.md` (마지막 실행분으로 덮어씀) |
| 실패 DOM 스냅샷 | `plugin/test-results/<spec>/error-context.md` |

---

## 하지 않는 것

- 운영 클론(`meetnote`)에서 브랜치 생성 · `git apply` · 파일 편집
- 운영 백엔드 `kill` / `nohup` 기동 — 사용자 몫
- `git commit --no-verify` 로 스위트 우회
- 검증하겠다고 운영에 먼저 밀어넣기 — 검증은 8766 개발 인스턴스에서
- 운영 vault `data.json` 덮어쓰기 (서버 URL·회의록 폴더 등 사용자 설정)
- 태그를 "그냥 정리 차원에서" 달기 — 태그는 사내 배포 결정이다

---

## 변경 이력

- **2026-07-31** — 신설. 운영 클론에 직접 패치를 바르고 운영 백엔드를 임의 재기동한 사고를 계기로, 흩어져 있던 절차(CLAUDE.md 규칙 · ENVIRONMENTS · INSTALLATION · OPERATIONS)를 흐름 하나로 통합.
