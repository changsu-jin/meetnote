# MeetNote 개발/운영 환경

> 4개 환경이 같은 mac에서 동시 가동 가능하도록 격리되어 있다.
> **환경 격리 변경(포트/vault/source/Obsidian instance 등)이 있을 때는 이 문서를 즉시 동기화한다.**

## 환경 정리 표

| 항목 | **운영** | **개발** | **E2E 테스트** | **GPU 테스트** |
|------|---------|---------|--------------|--------------|
| 의도 | 실 사용 (개인 회의록) | 코드 변경 + 수동 검증 | 자동 회귀 (Backend pytest + Playwright) | Phase 2 SSO 검증 + 향후 Phase 4 GPU 가속 검증 |
| 호스트 | mac (Apple Silicon) | mac | mac | gpu.dev (1.215.235.250) |
| **backend port (호스트 시점)** | `localhost:8765` | `localhost:8766` | `localhost:8766` ⚠️ 개발과 공유 | `localhost:18765` (ssh tunnel → gpu.dev:8765) |
| backend device | mps (Apple Silicon) | cpu (강제) | cpu (강제) | cpu (CUDA 호환성 깨짐 [TASK-012], 향후 cuda) |
| backend source | `~/Works/github.com/changsu-jin/meetnote/backend` (master) | `~/Works/github.com/changsu-jin/meetnote-dev/backend` (작업 브랜치 — 2026-07-31 현재 `feat/auth-status`) | 개발과 동일 (`meetnote-dev`) | gpu.dev `~/works/meetnote-phase2/meetnote/backend` (phase2/auth clone) |
| backend data dir | `meetnote/backend/data/` | `meetnote-dev/backend/data/` | 개발과 동일 ⚠️ | gpu.dev `~/works/meetnote-phase2/data/` |
| backend 실행 | 사용자 직접 (CLI 또는 LaunchAgent) | 사용자 직접 (`SERVER_PORT=8766 venv/bin/python server.py`) | dev backend 그대로 사용 | gpu.dev `docker compose up -d` (meetnote+purpleauth+redis) |
| SSO 모드 | OFF (단독) | 수동 기동 시 `backend/.env` 를 따름 (현재 **ON**) · `run-tests.sh` 는 OFF default, `MEETNOTE_TEST_SSO=1` 이면 ON | 개발과 동일 | **ON** (PurpleAuth gpu.dev) |
| vault 경로 | `~/Works/MeOps` (회의록 `review/meetnote`, 참석자 `review/user`) | `~/Works/data/obsidian-vault/test` | 개발과 동일 ⚠️ | `~/Works/data/obsidian-vault/test-gpu` |
| Obsidian instance | main (`~/Library/Application Support/obsidian`) | test (`~/.meetnote-test-obsidian`, CDP `9222`) | 개발과 동일 ⚠️ | main에 vault 추가 (multi-vault) |
| plugin serverUrl | `ws://localhost:8765/ws` | `ws://localhost:8766/ws` | `ws://localhost:8766/ws` | `ws://localhost:18765/ws` (ssh tunnel) |

> ⚠️ **개발과 E2E 테스트는 같은 backend·vault·Obsidian instance 공유**. 4개 환경 중 3개 backend가 가동 중 (운영 8765 / 개발=E2E 8766 / GPU tunnel 18765).

## 격리 메커니즘

| 자원 | 격리 방식 |
|------|----------|
| 호스트 | mac ↔ gpu.dev (네트워크 격리, ssh tunnel만 노출) |
| backend port | 8765/8766/18765 (포트별로 다른 backend 인스턴스) |
| backend source | 별도 git 디렉토리 (`meetnote` vs `meetnote-dev`) |
| backend data | 각 backend source 안 `data/` (recordings, speakers.json 등) |
| vault | 다른 경로 (`MeOps`, `test`, `test-gpu`) |
| Obsidian instance | `--user-data-dir` 분리 (main vs `~/.meetnote-test-obsidian`) |
| Obsidian CDP | E2E 전용 9222 포트 (test instance만 노출) |
| Plugin 동작 충돌 | [ADR-008](../.internal/decisions/ADR-008-direct-plugin-method-calls.md) — multi-vault 동시 사용 시 plugin 인스턴스 메서드 직접 호출로 dispatch 격리 |

## 동시 실행 가이드

### 안전한 조합 (동시 실행 OK)

| 조합 | 충돌 위험 |
|------|----------|
| 운영 ↔ 개발 | 없음 (다른 host port + vault + Obsidian instance) |
| 운영 ↔ GPU 테스트 | 없음 (다른 host) |
| 개발 ↔ GPU 테스트 | 없음 (다른 host + port) |
| 운영 ↔ 개발 ↔ GPU 테스트 (3개 동시) | 없음 |

### ⚠️ 주의 조합

| 조합 | 충돌 위험 | 대응 |
|------|----------|------|
| **개발 ↔ E2E 테스트** | 같은 backend(8766) + vault + Obsidian instance 공유 | E2E 실행 중에는 개발 작업 정지 권장. run-tests.sh가 fixture 정리하므로 데이터 손실 가능 |
| 개발 ↔ E2E ↔ 운영 (해피 패스) | E2E의 99-happy-path.spec.ts가 실제 STT 사용 | 운영 mps와 개발 cpu 모델 동시 로드 시 메모리·CPU 부담 (Apple Silicon 충분) |

### 환경 시작 / 종료

| 환경 | 시작 | 종료 |
|------|-----|------|
| 운영 backend | 사용자가 직접 (master 소스에서 `python server.py`) | 사용자 직접 |
| 개발 backend | `cd backend && SERVER_PORT=8766 venv/bin/python server.py` | `kill $(lsof -ti:8766)` |
| E2E 풀 스위트 | `bash run-tests.sh` (사용자 동의 후 — 룰 13) | 스크립트 자동 종료 |
| GPU 테스트 backend | `ssh gpu.dev 'cd ~/works/meetnote-phase2 && docker compose up -d'` | `ssh gpu.dev 'cd ~/works/meetnote-phase2 && docker compose down'` |
| GPU ssh tunnel | `ssh -L 9000:localhost:9000 -L 18765:localhost:8765 gpu.dev -N -f` | `pkill -f "ssh.*-L 9000"` |
| Test Obsidian | `run-tests.sh`의 `start_obsidian` 또는 수동 (`--user-data-dir=~/.meetnote-test-obsidian --remote-debugging-port=9222`) | `pkill -f "Obsidian.*meetnote-test-obsidian"` |

## 충돌 검증 체크리스트

새 환경 추가 또는 격리 정책 변경 시 확인:

- [ ] 포트 충돌 없음 (`lsof -nP -iTCP -sTCP:LISTEN | grep -E ":(8765|8766|18765|9000|9222)"`)
- [ ] backend data 디렉토리 분리 (recordings.json, speakers.json 격리)
- [ ] vault 경로 분리 (다른 vault 의 회의록이 섞이지 않음)
- [ ] Obsidian instance 분리 (`--user-data-dir`로 plugin 설정 격리)
- [ ] [ADR-008](../.internal/decisions/ADR-008-direct-plugin-method-calls.md) plugin 직접 호출 패턴 적용 (multi-vault command dispatch 격리)
- [ ] SSO 모드 격리 (운영 = OFF, GPU 테스트 = ON, 한 backend에 두 모드 동시 X)

## Phase 릴리즈 회귀 검증 정책

각 phase 릴리즈 전 **SSO OFF 모드 (개인 사용자 사용 방식)** 가 정상 동작함을 검증한다.

| 단계 | 검증 |
|:---:|------|
| 1 | 개발 backend(8766)에 phase 변경 적용 → 풀 스위트(SSO OFF default) 통과 |
| 2 | `MEETNOTE_TEST_SSO=1 bash run-tests.sh` (SSO ON 트랙도 통과) |
| 3 | 운영 vault에 master 빌드로 한 번 실 녹음·처리 통과 (해피 패스 수동) |
| 4 | (GPU 영향 변경 시) GPU 테스트 환경에서 별도 검증 |

이 정책의 의도 — **각 phase 작업이 단독 사용자(SSO OFF) 사용 방식에 영향을 주지 않음을 보장**. 단체 모드 신규 기능이 개인 사용자에게 회귀를 일으키면 안 됨.
