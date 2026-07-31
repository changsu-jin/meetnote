# Changelog

All notable changes to MeetNote are documented here.

## [0.4.1] — 2026-05-26

### Added
- **`GET /auth/status`** — SSO 활성 여부 탐침. 단독·단체 모드 모두 `200 {"ok":true,"sso_enabled":bool}` [TASK-019]. 플러그인이 기동 시 이걸로 모드를 판별한다. 기존 `/auth/login-url` 501 판별의 두 문제를 없앰: (1) 정상 단독 모드인데 브라우저 콘솔에 `501 (Not Implemented)` 이 빨간 에러로 찍혀 고장으로 오인됨, (2) 탐침 호출마다 CSRF state 가 서버 `_pending_tokens` 대기열에 쌓임. `/auth/login-url` 의 501 응답은 구버전 플러그인 호환을 위해 유지하고, 구버전 서버(`/auth/status` 404)를 만난 신버전 플러그인은 옛 판별로 자동 폴백한다.

### Fixed
- **화자 등록 후 vault MD 요약/액션아이템에 "화자N" 잔존 가능 결함** [TASK-018]. 두 layer fix:
  1. **summarizer prompt 강화** — Claude CLI가 입력 transcript의 `[홍길동]` 라벨을 출력 시 "화자1/화자2"로 일반화하는 LLM 패턴 차단. "입력의 `[이름]`을 그대로 사용, 절대 화자N으로 바꾸지 마세요" 명시 (summarizer.ts SUMMARY_PROMPT).
  2. **plugin sweep multi-label 매칭** — `sweepSpeakerLabelsInDocument`이 `currentName` 단일 표기로만 매칭하던 것을 speakerInputs 인덱스 기준 모든 가능 라벨 표기(`화자{idx}`/raw `SPEAKER_NN`/currentName)를 cover하도록 보강. backend `_write_result_to_vault`와 plugin `writeResultToVault` 두 source가 vault MD에 박는 라벨이 정렬 차이로 어긋나도 sweep이 안전판으로 모든 표기 단일화.

### Changed
- H6 spec 검증을 운영 사용자 시점과 일치 — 외부 `fs.readFileSync(docFull)` → in-process `app.vault.read(file)`. 운영에서는 Obsidian same-thread cache라 race가 없는데 spec만 외부 디스크 read로 검증해 flake 노출되던 경로 제거.

## [0.4.0] — 2026-05-25 — Phase 2 (SSO 단체 모드 + 멀티유저 격리)

### Added
- **단체 모드 (SSO 인증)** — OAuth 2.0 기반 SSO 인증 옵션 [ADR-007, REC-80]. backend `.env`에 `SSO_CLIENT_ID` 등 5종 변수가 채워지면 자동 활성화. SSO 미들웨어가 모든 API에 토큰 검증을 강제하고 `user_id` 기반으로 회의/녹음/화자 DB가 격리된다. plugin은 server에 `isSSOEnabled()` 조회 후 단체 모드면 "로그인이 필요합니다" prompt 표시 → SSO 로그인 → 토큰 자동 발급/갱신. 단독 모드(기본)는 동작 동일, 인증 미들웨어 미등록. 단일 binary/image에서 env로만 전환. (PurpleAuth 등 OAuth 2.0 호환 서버 지원)

### Changed
- 요약 프롬프트 — 회의 길이/주제 수에 비례한 분량 스케일링 [ADR-005]. 짧은 회의는 기존처럼 3-5개 bullet, 긴 다주제 회의는 주제별로 7-15개까지 상세하게. 결정사항 "없음" 명시 지침, 액션아이템 누락 방지 지침 추가. (50분 7명 다주제 회의가 1줄로 뭉뚱그려지던 문제 해결)
- 문서 — README/INSTALLATION/USER_GUIDE/OPERATIONS에 단독 모드/단체 모드 분리 안내 추가
- 화자 라벨 vault MD 치환 책임을 plugin 단일화 [ADR-010]. backend `update_document_speaker` 호출 제거 — obsidian `vault.process`(cache 기반) 와 backend `fs.write_text`가 같은 vault MD에 동시 쓰기 발생하던 race 차단. 운영(local backend + plugin 동일 mac) 사용자의 vault MD 정합성 보장. plugin `sweepSpeakerLabelsInDocument` 단독 동작으로 기능 동일.

## [0.3.9] — 2026-05-14

### Fixed
- **데이터 손실 방지** — WebSocket disconnect 시 in-memory audio_buffer를 디스크에 자동 저장 [ADR-009]. Sleep/wake, 네트워크 끊김, plugin reload, OS crash 등 어떤 사유로 stop 메시지가 누락되어도 녹음 데이터가 보존된다. 자동 저장된 녹음은 meta.json의 `auto_saved_on_disconnect: true` 플래그로 구분. (실제 사고: 2026-05-12 67분 + 2026-05-14 57분 손실 → 본 핫픽스 도입). 정상 stop 흐름은 동작 동일.

## [0.3.8] — 2026-05-11

### Fixed
- 같은 Obsidian 인스턴스에서 두 개 이상의 vault를 동시 사용할 때 사이드 패널 버튼이 의도한 vault의 plugin이 아닌 다른 vault의 plugin으로 dispatch되던 문제 [ADR-008]. 사이드 패널/온보딩의 액션 핸들러를 Obsidian 전역 command registry(`app.commands.executeCommandById`) 대신 plugin 인스턴스 메서드 직접 호출로 변경. 단일 vault 사용 시 동작 동일. Command palette/단축키 경로는 변함 없음. (예: 로컬 MPS + gpu.dev 두 backend를 vault별로 분리해 동시 운영하는 케이스 정상화)

## [0.3.7] — 2026-04-27

### Fixed
- Plugin 업데이트(BRAT 자동 reload) 후 사이드 패널 navigation tab의 마이크 아이콘이 사라져 사용자가 수동으로 사이드 패널을 다시 열어야 하던 현상. `onload()`의 ribbon 등록 시점을 `workspace.onLayoutReady` 콜백으로 옮기고, 같은 콜백에서 사이드 패널이 없으면 자동으로 활성화. Ribbon DOM은 등록 전 `ribbonIconEl?.remove()`로 잔재 정리하여 idempotent. `onunload`에도 ribbon DOM 명시 제거 추가.

## [0.3.6] — 2026-04-26

### Fixed
- 녹음 중 MD 파일명 변경 시 사이드패널 대기 중 목록이 옛 이름으로 노출되던 버그 (REC-100). 기존 `vault.on("rename")` 핸들러는 디스크 `meta.json`의 path만 갱신했는데 녹음 중인 세션은 아직 meta.json이 없어 no-op이 되었음. 새 WebSocket 메시지 `update_document`로 backend의 활성 세션 in-memory `_document_path`/`_document_name`도 즉시 갱신하여 stop 시점에 새 경로로 meta.json 저장. 시나리오 S56 추가.

### Added
- `docs/DEVELOPMENT.md` — 다른 맥북에 운영/테스트 환경을 동시 셋업하는 가이드 (격리 동작 원리, 환경변수, 트러블슈팅 포함)

### Changed
- `run-tests.sh` 사용자별 하드코딩 값 환경변수로 분리: `MEETNOTE_TEST_VAULT`, `MEETNOTE_TEST_EMAIL`, `MEETNOTE_TEST_VAULT_NAME`, `MEETNOTE_TEST_SERVER_PORT` (기본값은 그대로 cs.jin 환경)
- 테스트 서버를 CPU 강제 실행 (`WHISPER_DEVICE=cpu`, `DIARIZATION_DEVICE=cpu`) — 운영 서버(8765)와 같은 머신에서 MPS Metal command buffer 충돌(`AGXG14XFamilyCommandBuffer assertion`) 회피. 운영 GPU와 동시 실행 안정화.
- `transcriber.py`: `WHISPER_DEVICE=cpu`이면 MLX(Apple GPU 전용) 우회하고 faster-whisper 사용
- `diarizer.py`: `DIARIZATION_DEVICE` env override 추가
- 테스트 vault `.obsidian/appearance.json` 자동 라이트 테마 강제 (key는 `theme`, 잘못 쓰던 `baseTheme` 수정)
- run-tests.sh 종료 시 격리 테스트 Obsidian 자동 kill — 다음 실행 깨끗한 상태 보장
- 09-silent-defense.spec.ts E2E 추가 누락 수정: run-tests.sh playwright 인자에 09 spec 포함
- S42 `.done` 마커 polling 한도 45s → 180s (CPU 처리 시간 마진)

## [0.3.5] — 2026-04-21

### Added
- 무음 녹음 다층 방어 [ADR-006] — 마이크 실패로 인한 "감사합니다" 반복 환각이 문서에 도배되는 문제를 원천 차단
  - 플러그인 `AudioCapture` — MediaStreamTrack onended/onmute/onunmute 감시, readyState 검증, 청크 RMS 기반 연속 무음 감지 (30초 간격 콜백)
  - 플러그인 `main.ts` — 시작 직후 30초 내 무음이면 자동 정지, 장치 분리 시 자동 정지, 중간 무음은 경고 Notice
  - 서버 `handle_stop` — PCM buffer peak 검사, 임계치 미만이면 meta.json에 `silent=true` + `peak_int16` 기록
  - 서버 `/process-file` — silent 플래그 감지 시 STT/diarization 건너뛰고 실패 사유만 반환, `.done` 마커로 대기 큐 제거
- 이어 녹음에서 silent WAV는 `_find_related_recordings`에서 병합 대상 제외 (정상 WAV 결과 오염 방지)
- 테스트: S46~S55 추가 (`backend/tests/test_recordings.py`, `backend/tests/test_transcriber_filter.py`, `plugin/tests/e2e/09-silent-defense.spec.ts`)
- `run-tests.sh` 완료 시 수동 체크리스트 5개 출력 (자동화 어려운 실제 하드웨어 시나리오)

### Changed
- Whisper 환각 억제 [ADR-006]
  - `initial_prompt`에서 "QA", "API", "리뷰" 단일/축약 토큰 제거 → 긴 한국어 도메인 어휘만 유지 ("Q" 반복 환각 원인 차단)
  - MLX 경로 `condition_on_previous_text=True → False` (환각 눈덩이 전파 차단)
  - 전사 결과 후처리에서 동일 텍스트 3회 이상 연속 반복 시 세 번째부터 drop (`_filter_repeated_hallucinations`)

## [0.3.0] — 2026-04-12 (Phase 3)

### Added
- 녹음 일시중지/재개 기능 (REC-88) [ADR-004]
- 녹음 시작 시 새 MD 문서 자동 생성 — 1 MD = 1 녹음 원칙 (REC-92) [ADR-003]
- 이어 녹음 — 사이드패널 "이어 녹음" 버튼 + WAV 병합 처리 (REC-92) [ADR-003]
- 사이드패널 UI 개선 10건 — lucide 아이콘, 오프라인 배너, 경과시간, Modal 등 (REC-90)
- 테스트 자동화 — Backend pytest 68개 + Playwright E2E 23개 + pre-commit hook (REC-89)
- 최종 해피 패스 검증 — `run-tests.sh`의 [4/4] 스테이지가 `plugin/tests/e2e/99-happy-path.spec.ts`를 실행. 실제 fixture WAV로 UI 직접 구동 (처리 버튼 → 화자 등록 폼 입력 → 수동 참석자 추가 → Claude CLI 요약 → 이메일 발송 → 완성 MD 워크스페이스 오픈) H1~H8. 운영 흐름과 동일한 순서 보장. `--full` 플래그 폐지 (REC-97)
- REC-97: 요약 파서 robust화 (##/### 헤딩, 코드펜스, preamble, 라벨 `|` alternation 처리). `SummaryFailureReason` 타입으로 no-transcript / engine-missing / generation-failed / parse-failed 4가지 구분 + 각각 별도 MD 메시지
- REC-97: 사이드패널 — 10개 cap 해제, 이메일 변경 시 가시성 배너, pickupPendingResults 후 자동 render, MD 부재 클릭 시 Notice + render
- REC-97: `SCENARIOS.md` S28~S39 + H1~H8 추가 (47개 시나리오 100% 자동화)
- REC-97: 신규 E2E spec `07-recording-list.spec.ts`, `08-summary-rendering.spec.ts`, `99-happy-path.spec.ts`
- 시나리오 레지스트리 `plugin/tests/SCENARIOS.md` — 27개 100% 자동화
- 참석자 변경 시 문서 frontmatter 자동 갱신 (REC-94)
- 설정: meetingFolder (회의록 저장 폴더)
- ADR (Architecture Decision Records) 도입

### Fixed
- 파일 rename 시 사이드패널 미갱신 (REC-87)
- 삭제된 녹음의 참석자 섹션 잔존
- .env 따옴표 자동 제거 — SMTP 인식 수정 [ADR-002]
- participants: [] 빈 배열 frontmatter 정규식
- REC-96/97: 화자 등록 후 `unregistered_speakers` 카운트 — `isinstance(val, dict)` 기반으로 변경 (등록된 rich entry를 미등록으로 오집계하지 않음)
- REC-97: 한국어 조사 붙은 화자 라벨 교체 누락 — `update_document_speaker`에 negative-lookahead catch-all regex 추가 (`화자1이`, `화자1의` 교체, `화자10` 안전)
- REC-97: 일시중지/재개 타이머 불일치 — 사이드패널 헤더(wall-clock 점프) vs 상태바(0 리셋) 두 경로를 `plugin.getRecordedElapsedMs()` 단일 소스로 통일
- REC-97: `run-tests.sh` 프로세스 격리 — 서버/Obsidian `nohup ... < /dev/null` + 올바른 `$!`/disown으로 `Killed: 9` dangling 메시지 제거. Obsidian CDP 자동 재시작. `(cmd &)` subshell 패턴으로 `$TAIL_PID`가 watcher PID를 가리키던 버그 수정
- REC-98: 이어 녹음 사이드패널 중복 표시 (ADR-003 Amendment) — `/recordings/all`과 `/recordings/pending`이 WAV 단위로 나열하던 것을 `_aggregate_recordings_by_document()`로 `document_path` 기반 집계하도록 변경. `/recordings/delete`와 `/recordings/requeue`도 `_find_related_recordings(skip_done=False)`로 같은 document의 모든 WAV를 cascade 처리. 이전에는 이어 녹음 후 같은 회의록이 두 번 나타나 참석자 관리가 모호해지던 버그 해결

### Changed
- ~~process-file HTTP-only 모드 지원 [ADR-001]~~ (폐기 — 동시 처리 방어 무력화)
- 삭제 확인: browser confirm → Obsidian Modal
- 빌드에 TypeScript 타입 체크 포함

### Docs
- 오디오 파일 생명주기 (ARCHITECTURE.md) (REC-93)
- PRD 사용 흐름 갱신

---

## [0.1.0] - 2026-03-30

### Added
- **MVP 핵심 기능**
  - Obsidian 플러그인 + Python 백엔드 아키텍처
  - 실시간 오디오 녹음 (sounddevice, 마이크/시스템/혼합 모드)
  - MLX Whisper 전사 (Apple Silicon GPU 가속, large-v3-turbo)
  - faster-whisper fallback (CPU)
  - pyannote-audio 화자 구분 (MPS 가속, 5.5x 속도 향상)
  - 전사 + 화자 병합 (시간 정렬, 5초 갭 조건)
  - 청크 재활용 (30초 청크 전사 결과 재사용, 종료 후 대기 시간 최소화)

- **화자 매핑 (REC-17)**
  - Speaker embedding DB (JSON, cosine similarity 매칭)
  - wespeaker-voxceleb-resnet34-LM 모델
  - 누적 학습, 자동 이름 매칭

- **회의록 요약 (REC-18)**
  - Claude CLI / Ollama 자동 감지 및 fallback
  - 요약 / 주요 결정사항 / 액션아이템 구조화

- **Obsidian Tasks 연동 (REC-21)**
  - 액션아이템을 `- [ ] 내용 📅 YYYY-MM-DD 👤 담당자` 형식으로 생성

- **발언 비율 시각화 (REC-20)**
  - 화자별 발언 시간/비율 바차트

- **Slack 전송 (REC-19)**
  - Incoming Webhook, Block Kit 형식
  - 설정 UI + 연결 테스트

- **녹음 파일 암호화 (REC-22)**
  - Fernet (AES) 암호화, 자동 삭제, 감사 로그

- **자동 태그/링크 (REC-23)**
  - LLM 키워드 추출 → YAML frontmatter 태그
  - vault 내 연관 회의 양방향 [[링크]]

- **이전 회의 컨텍스트 (REC-24)**
  - 녹음 시작 시 이전 회의 요약/액션아이템 자동 로드
  - LLM이 이전 액션아이템 달성 여부 추적

- **RAG 검색 (REC-25)**
  - TF-IDF 인덱싱 + Claude/Ollama RAG
  - 명령어 팔레트에서 자연어 질의

- **트렌드 대시보드 (REC-26)**
  - 월별 통계, 효율성 지표, 태그/참석자 빈도

- **품질 개선 (REC-31)**
  - Hallucination 필터 (no_speech_prob, compression_ratio)
  - LLM 전사 교정 (transcript_corrector.py)
  - initial_prompt 도메인 키워드 힌트
  - merge 시간 갭 조건 (5초)

- **기존 파일 재처리 (POST /process-file)**

### Fixed
- stream.stop() hang → stream.abort() (REC-30)
- pyannote 4.x Inference API 변경 대응 (REC-30)
- SPEAKER_XX 표시 → 화자N 자동 변환 (REC-30)
- frontmatter type: meeting 추가 (REC-30)
- WebSocket active_ws 미설정 수정 (REC-30)
- process-file writer 미초기화 수정 (REC-30)
- summarizer.py 깨진 유니코드(U+FFFD) 수정 (REC-21)
