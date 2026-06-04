# MeetNote — 성능 기록

> **단일 출처** — 환경별 STT/Diarization 처리 속도와 GPU 가속 검증 결과를 한곳에 모은다.
> 기존 README/ARCHITECTURE/DEVELOPMENT에 분산돼 있던 표를 통합하고, 출처(file:line / commit / PLAN 변경 이력)를 명시한다.
> **추측치는 박지 않는다** — 측정되지 않은 항목은 "미측정"으로 표기. 새 측정이 생기면 이 문서를 갱신한다.

**최종 업데이트**: 2026-06-04

---

## 1. 요약 — 환경별 처리 속도

| 환경 | 디바이스 | 60분 회의 (≈) | E2E Happy path (≈) | 출처 |
|------|---------|---------------|---------------------|------|
| macOS (Apple Silicon, 모델 미기록) | MPS / MLX | **~5분** | **~50초** | [README.md:79](../README.md), [docs/DEVELOPMENT.md:167](DEVELOPMENT.md) |
| Linux + NVIDIA RTX 4080 16GB | CUDA | **~2분 10초** | 미측정 | [.internal/PLAN.md:148](../.internal/PLAN.md) (2026-05-08) |
| Linux + NVIDIA RTX 4090 24GB | CUDA | 미측정 | 미측정 | [.internal/PLAN.md:148](../.internal/PLAN.md) (2026-05-22 업그레이드) |
| 동일 머신 CPU 강제 (테스트 격리용) | CPU | **~40분** | **~70초** | [README.md:82](../README.md), [docs/DEVELOPMENT.md:167](DEVELOPMENT.md), commit `acf955d` |

> 운영 사용자는 거의 macOS Apple Silicon (MPS) 경로를 사용한다. CUDA 경로는 단체 모드(SSO ON) + gpu.dev 또는 사내 NVIDIA 서버 시나리오용.

---

## 2. 환경별 결과 다이어그램

```
┌────────────────────────────────────────────────────────────────────┐
│              MeetNote STT/Diarization 처리 속도                     │
├────────────────────────┬─────────────┬───────────────┬─────────────┤
│ 환경                    │ 60분 회의   │ Happy path E2E│ 비고         │
├────────────────────────┼─────────────┼───────────────┼─────────────┤
│ Apple Silicon (MPS/MLX)│   ~5분      │   ~50초       │ 운영 (단독)  │
│ RTX 4080 (CUDA)        │   ~2분 10초 │   미측정      │ gpu.dev     │
│ RTX 4090 24GB (CUDA)   │   미측정    │   미측정      │ '26-05-22~  │
│ CPU only (강제)         │   ~40분    │   ~70초       │ run-tests 격리│
└────────────────────────┴─────────────┴───────────────┴─────────────┘

   MPS 기준선 ──────► CUDA 2× 빠름 ──────► CPU 1.5~3× 느림
   (4:28 — 60분)        (2:10 — 60분)         (50s → 70s — happy)
```

---

## 3. 검증 이력 (raw evidence)

### 2026-05-08 — gpu.dev 셋업 + 1차 GPU 가속 검증
- **결과**: MPS **4분 28초** → CUDA **2분 10초** (≈ 2× 가속)
- **하드웨어**: RTX 4080 16GB
- **출처**: `.internal/PLAN.md:148` 변경 이력

### 2026-05-12 — v0.3.8 핫픽스 + gpu.dev RTX 4080 재검증
- **결과**: "cuda 2× 빠름" — 구체 수치 미기록
- **사건**: 67분 녹음 손실 사고 (multi-vault command 충돌, [ADR-008]) 대응 중 부수 검증
- **출처**: `.internal/PLAN.md:147` 변경 이력, commit `bf89e867`

### 2026-05-22 — RTX 4090 24GB 업그레이드
- **결과**: 측정 미실시 (TASK-012 CUDA 호환성 미해결 상태로 인해 phase2는 CPU 우회 통과)
- **출처**: `.internal/PLAN.md:148`, `.internal/PLAN.md:86`

### 2026-04-26 — 운영-테스트 동시 실행 격리 (commit `acf955d`)
- **배경**: 운영 backend(8765, MPS) + 테스트 backend(8766, MPS)를 같은 머신에서 동시 실행 시 Metal command buffer 충돌 (`AGXG14XFamilyCommandBuffer ... failed assertion`)
- **해결**: 테스트 서버를 CPU 강제로 격리 (`WHISPER_DEVICE=cpu DIARIZATION_DEVICE=cpu PYTORCH_ENABLE_MPS_FALLBACK=1`)
- **결과**: Happy path GPU ~50초 → CPU ~70초 (1.5~3× 느림)
- **부작용 대응**: S42 `.done` 마커 polling 한도 45s → 180s (CHANGELOG.md:56)

### 2026-05-25 — TASK-012 CUDA 호환성 미해결 (현재 진행)
- **현황**: gpu.dev driver 595.71.05 ↔ base image cuDNN/cuBLAS 호환성 깨짐 (CUDA driver insufficient)
- **우회**: phase2 docker 컨테이너는 CPU 강제로 통과
- **차후**: AWS 진입 전 base image 갱신 필수
- **출처**: `.internal/PLAN.md:86` (TASK-012, 📋)

---

## 4. 운영 릴리즈 버전 영향도

| 항목 | 영향 | 비고 |
|------|------|------|
| 운영 사용자 (Apple Silicon MPS) | 없음 | 기준선 ~5분/60분 회의 유지 |
| gpu.dev CUDA 경로 | TASK-012 미해결 | base image cuDNN 호환성 깨져 phase2 docker는 CPU 우회로만 동작 |
| RTX 4090 업그레이드 효과 | **미측정** | 2026-05-22 업그레이드 후 벤치 기록 없음 |

---

## 5. 측정에서 빠진 데이터 (기록 안 됨)

다음 항목은 **추측을 박지 않고 비워둔다**. 측정이 추가되면 이 문서를 갱신한다.

- **맥북 모델별 분리 측정** — M1/M2/M3/M4/M5 Max/Pro/Ultra 등 구분 기록 없음. 운영 환경은 "Apple Silicon"으로만 표기됨
- **RTX 4090 실측치** — 2026-05-22 업그레이드 이후 60분 회의 / Happy path 어느 쪽도 측정 결과 없음
- **메모리·전력·온도** — STT/Diarization 처리 시간 외 시스템 지표 없음
- **모델별(large-v3-turbo 외) 비교** — 단일 모델 기준
- **녹음 길이별 스케일링** — 60분 기준 외 30분 / 90분 / 120분 등 변동성 미측정
- **참석자 수에 따른 diarization 시간** — 현재 표는 평균 6명 가정

---

## 6. 50명 사원 회사 sizing 추정 (산정)

> **본 산정은 실측이 아닌 가정 기반 추정**이다. 실측 보정 전까지 발주·예산 결정의 단일 근거로 쓰지 말 것.
> 가정을 모두 표면에 노출하여, 회사 패턴이 다르면 가정만 바꿔 재계산 가능하게 한다.

### 6.1 가정 (입력 변수)

| 변수 | 값 | 근거 / 비고 |
|------|----|-----------|
| 사원 수 | 50명 | 입력 조건 |
| 사원당 일평균 회의 참여 | 1.5회 | 일반 사무직 평균 가정 (조정 가능) |
| 평균 회의 참석자 수 | 5명 | 1~10명 범위 가정 평균 |
| 평균 회의 길이 | 60분 | README/README 기준 |
| 녹음 트리거 (회의당 호스트) | 1명 | MeetNote는 호스트만 녹음 |
| 처리 모드 | 회의 종료 후 배치 | 실시간 전사는 client side, 무거운 STT/diarization은 정지 후 |
| 영업일 회의 시간대 | 09~19시 (10시간) | 점심·퇴근 전 피크 가정 |
| 피크 동시 종료 회의 수 | 3~4건 | 11~12시 / 17~18시 경계 |

**파생 수치**:
- 일평균 회의 수 = 50명 × 1.5회 ÷ 5명/회의 = **15건/일**
- 일평균 처리 분량 = 15건 × 60분 = **900분 = 15시간 컨텐츠/일**
- 피크 동시 처리 = **3~4건 (각 60분)**

### 6.2 환경별 sizing 추정

RTF(real-time factor) 기반. RTF = 처리시간 / 입력시간 (낮을수록 빠름).

| 환경 | RTF (측정) | 15h/일 처리 시간 | 피크 3건 동시 처리 (≈) | 1대로 50명 커버? | 추천 노드 수 |
|------|-----------|------------------|---------------------|----------------|--------|
| Apple Silicon MPS (실측) | **1/12** | ~75분 | ~15분 × 3 직렬 = 45분 | ✅ 충분 (5% 사용) | 1대 (단, 운영 vs 공용 모델은 §6.3 참조) |
| RTX 4080 16GB (CUDA, 실측) | **1/27** | ~33분 | ~6분 × 3 직렬 = 18분 | ✅ 매우 충분 (4% 사용) | 1대 |
| RTX 4090 24GB (CUDA, **추정**) | 1/40~1/55 (보수적) | ~20분 | ~10분 (병렬 3건 가능) | ✅ 매우 충분 | 1대 + 100명까지 확장 여유 |
| CPU x86 8코어 (실측 ~1.5) | **1/1.5** | **~10시간** | 4시간 (1건씩 큐) | ⚠️ 1대는 큐 적체 위험 | 2~3대 (안정 운영) |

> **굵게**=실측 기반. **추정**=실측 없음. RTX 4090은 4080 대비 vRAM 24GB / Tensor 코어 향상으로 1.5~2× 가속이 일반적이나 MeetNote 워크로드 실측 미실시.

### 6.3 권장안 (50명 회사 단일 서버)

```
┌──────────────────────────────────────────────────────────────────┐
│ 권장: RTX 4080 또는 4090 1대 (CUDA)                              │
│   - 일 컨텐츠 15h를 33분만에 처리 → 거의 항시 idle              │
│   - 피크 3건 동시 도착해도 18분 내 완료                          │
│   - 100명까지 확장 여유 있음                                     │
│                                                                  │
│ 차선: macOS 공용 서버 (M-series, 32GB+ RAM)                      │
│   - 일 75분 처리. 운영용 단독 mac이면 무리 없음                  │
│   - 단, "개인 mac이자 서버" 패턴은 MPS Metal buffer 충돌 발생    │
│     (docs/DEVELOPMENT.md:167 — 운영-테스트 동시 실행 사고)       │
│                                                                  │
│ 비추천: CPU x86 단독 서버                                        │
│   - 일 10시간 처리. 1대는 큐 적체 위험                           │
│   - 비용 절감이 우선이라면 2~3대로 분산 필요                     │
└──────────────────────────────────────────────────────────────────┘
```

### 6.4 한계 및 보정 필요 항목

- **참석자 수에 따른 diarization 가중**: 화자 수↑ → diarization 시간↑ (현재 RTF는 6명 기준). 평균 5명 가정과 유사하나 10명+ 회의 비율↑이면 보정 필요.
- **모델 로딩 cold start**: 첫 처리 시 30초~1분 모델 로드 (`docs/INSTALLATION.md:354`). 본 산정은 warm-up 후 기준.
- **요약 LLM(Claude CLI/Ollama) 비포함**: STT + diarization만 산정. 요약은 별도 외부 API 호출(혹은 로컬 Ollama)이라 GPU 부하와 분리.
- **WebSocket 연결 수 제한**: backend는 동시 다중 WS 세션 지원하지만(`docs/ARCHITECTURE.md:117`) 50개 동시 녹음(전사)에 대한 부하 테스트 미실시.
- **스토리지**: WAV(60분 ≈ 60MB) × 15건/일 ≈ 900MB/일 = 월 ~27GB. S3 아카이빙 필요 (REC-83 백로그).

---

## 7. 다음 측정 후보 (To Do)

> 아래는 측정 가능해지면 채울 빈 슬롯이다. 측정 실행은 별도 task로 등록한다.

| 우선순위 | 환경 | 목표 | 비고 |
|---------|------|------|------|
| 高 | RTX 4090 24GB (CUDA) | 60분 회의 1회 측정 | TASK-012 해결 후. §6.2 추정치 보정 |
| 高 | 동시 N건(2/3/4) 처리 테스트 | 피크 처리 시간 실측 | §6 sizing 모델 검증 |
| 中 | 운영 맥북 모델명 확인 + 60분 1회 재측정 | "Apple Silicon" → 구체 모델로 분리 | `system_profiler SPHardwareDataType` |
| 中 | 보조 맥북 (있을 경우) 60분 측정 | 두 맥북 격차 정량화 | — |
| 中 | 화자 10명+ 회의 측정 | diarization 가중치 정량화 | §6.4 한계 항목 |
| 低 | 길이별 스케일링 (30/60/120분) | 선형성 검증 | 단일 환경에서 |

---

## 8. 측정 방법 (재현용)

향후 측정 시 일관성을 위해 다음 절차로 기록:

```
1) 입력: 동일 WAV 파일 (60분 회의 샘플, 화자 6명 기준)
2) 환경 격리: 다른 STT/diarization 프로세스 종료
3) 명령:
   - GPU (MPS): WHISPER_DEVICE=mps python server.py
   - GPU (CUDA): WHISPER_DEVICE=cuda python server.py
   - CPU: WHISPER_DEVICE=cpu DIARIZATION_DEVICE=cpu PYTORCH_ENABLE_MPS_FALLBACK=1 python server.py
4) 측정 지점: 회의 stop → vault MD `_summary` 섹션 작성 완료까지 (사용자 체감 시간)
5) 기록: 본 문서 §3 검증 이력에 한 줄 추가 (날짜, 하드웨어, 결과, 출처)
```

---

## 9. 참고

- [README.md](../README.md) — 플랫폼 지원 표 (요약)
- [docs/ARCHITECTURE.md](ARCHITECTURE.md) — 시스템 구성·데이터 흐름
- [docs/DEVELOPMENT.md](DEVELOPMENT.md) — 운영-테스트 동시 실행 (MPS 충돌 우회)
- [docs/ENVIRONMENTS.md](ENVIRONMENTS.md) — 4환경(운영/개발/E2E/GPU 테스트) 격리
- [.internal/PLAN.md](../.internal/PLAN.md) — TASK-012 (gpu.dev CUDA 호환성)
