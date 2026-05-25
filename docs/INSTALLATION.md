# MeetNote 설치 가이드

> 처음 설치하시는 분도 따라 할 수 있도록 작성했습니다.
> 전체 소요 시간: 약 15~20분

---

## 인증 방식 결정 (단독 / 단체)

MeetNote 서버는 두 가지 인증 모드를 지원합니다. **`SSO_CLIENT_ID` 환경변수 유무**로 결정됩니다.

| | **단독 모드 (개인)** | **단체 모드 (SSO)** |
|---|---|---|
| **대상** | 본인 1명 사용 | 팀/조직 공유 사용 |
| **인증** | 없음 (또는 단순 `API_KEY`) | OAuth 2.0 SSO (예: PurpleAuth) |
| **계정 분리** | 없음 (전부 본인 데이터) | `user_id` 기반 자동 격리. 다른 사용자 회의 안 보임. **SSO 토큰의 user_id가 신뢰 경계** — backend가 client 보낸 user_id 무시하고 토큰 값 강제 (TASK-014) |
| **회의록 공유** | 본인이 이메일 발송 | 본인이 이메일 발송. 받는 사람 "회신" 시 발신자 이메일로 (TASK-006, `Reply-To` 헤더) |
| **서버 셋업** | 기본 (`.env`에 SSO 변수 0건) | `.env`에 SSO 변수 5종 채움 |
| **플러그인 UX** | 바로 사용 | 첫 사용 시 "로그인이 필요합니다" prompt → SSO 로그인 → 토큰 발급 |

> 단일 binary/image입니다. 같은 서버에서 SSO env만 채우면 단체 모드로 전환됩니다. 단독→단체 전환 시 기존 녹음 데이터는 `user_id` 가 비어있어 별도 마이그레이션이 필요합니다.

상세 셋업: [단체 모드 SSO 인증 셋업](#단체-모드-sso-인증-셋업) 섹션 참고.

---

## 설치 방법 개요 (서버 실행 방식)

서버 실행 방식은 **macOS 로컬(venv)** 또는 **Docker** 두 가지 — 인증 모드와 직교(어느 조합이든 가능).

| | macOS 로컬 (개인 사용) | Docker (팀 공용 서버) |
|---|---|---|
| **대상** | 본인 맥북에서 직접 실행 | 팀 내 공용 서버에 올려두고 여러 명이 사용 |
| **OS** | macOS (Apple Silicon) | Linux / macOS / Windows |
| **GPU 가속** | MPS/MLX (Apple Silicon) | CUDA (Linux + NVIDIA GPU) / macOS Docker는 CPU only |
| **모델 다운로드** | 최초 실행 시 자동 다운로드 (~5GB) | Docker 이미지에 포함 |
| **HuggingFace 토큰** | **필요** (최초 1회 발급) | **불필요** |
| **설치 난이도** | 보통 (스크립트 실행) | 쉬움 (docker compose up) |
| **추천 상황** | **단독 모드 대부분의 사용자** | 단체 모드 또는 GPU 서버 공용 |

> 어떤 방식이든 **Obsidian 플러그인 설치**는 동일합니다.

---

## macOS 로컬 설치 (개인 사용, GPU 가속)

### 사전 요구사항

| 항목 | 요구사항 | 비고 |
|------|----------|------|
| macOS | 12 이상 (Apple Silicon 권장) | MPS GPU 가속 |
| Python | 3.10 이상 | `python3 --version`으로 확인 |
| Obsidian | 최신 버전 | [obsidian.md](https://obsidian.md)에서 다운로드 |
| 디스크 여유 | 약 5GB | AI 모델 파일 저장용 |

### 설치

터미널을 열고 (Spotlight에서 `Cmd + Space` → "터미널" 검색) 아래 명령어를 한 줄씩 복사-붙여넣기합니다.

```bash
# 프로젝트 다운로드
git clone https://github.com/changsu-jin/meetnote.git ~/meetnote

# 서버 설치
cd ~/meetnote/backend
bash install-local.sh
```

스크립트가 자동으로 수행하는 작업:
- Python 가상환경(venv) 생성 및 의존성 설치
- Apple Silicon인 경우 MLX Whisper 설치 (GPU 가속)
- HuggingFace 토큰 입력 안내 및 `.env` 파일 생성

설치 중 "HuggingFace 토큰:" 프롬프트가 나타나면, [HuggingFace 토큰 발급](#huggingface-토큰-발급) 섹션을 참고하여 토큰을 붙여넣으세요.

### 이메일 설정 (선택)

설치 스크립트에서 SMTP 설정을 안내합니다. Gmail을 사용하는 경우 **앱 비밀번호**가 필요합니다:

1. [Google 앱 비밀번호 페이지](https://myaccount.google.com/apppasswords)에 접속
2. 앱 이름 입력 (예: `meetnote`) → **만들기** 클릭
3. 생성된 16자리 비밀번호를 복사하여 설치 시 입력

> 앱 비밀번호는 Google 계정에 **2단계 인증이 활성화**되어 있어야 생성할 수 있습니다.

수동으로 설정하려면 `backend/.env` 파일에 추가합니다:

```bash
cd ~/meetnote/backend
cat >> .env << 'EOF'
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your@gmail.com
SMTP_PASSWORD="앱비밀번호"
EOF
```

> 비밀번호에 공백이 있으면 반드시 따옴표로 감싸세요.
> `.env` 파일 없이도 녹음, 전사, 화자구분, 요약은 모두 정상 동작합니다.

### 서버 실행

```bash
cd ~/meetnote/backend
bash start-local.sh
```

> 첫 실행 시 모델 다운로드에 수 분 소요됩니다. 이후에는 완전 오프라인 동작이 가능합니다.
> 서버가 시작되면 터미널을 닫지 마세요. 최소화해두면 됩니다.

포트를 변경하고 싶다면:

```bash
bash start-local.sh 9000
```

### 자동 시작 설정 (선택, macOS 로컬 전용)

> Docker 사용 시에는 `docker compose`의 `restart: always` 정책을 사용하세요. 이 섹션은 **macOS 로컬(venv) 설치**에만 해당합니다.

매번 터미널에서 서버를 수동 실행하는 대신, **macOS 로그인 시 자동으로 시작**하도록 설정할 수 있습니다.

- **재부팅 / 노트북 닫았다 열기** — 로그인 시 서버가 자동으로 시작됩니다
- **서버 크래시** — 프로세스가 비정상 종료되면 자동으로 재시작됩니다
- 한 번 설정하면 **제거하기 전까지 계속 유효**합니다

```bash
cd ~/meetnote/backend
bash install-autostart.sh
```

자동 시작을 제거하려면:

```bash
bash install-autostart.sh remove
```

> 서버 로그는 `backend/logs/` 디렉토리에서 확인할 수 있습니다:
> `tail -f ~/meetnote/backend/logs/server.err.log`

---

## Docker 서버 설치 (팀 공용)

팀 전체가 하나의 서버를 공유하는 방식입니다. 서버 관리자가 한 번만 설치하면 됩니다.

### 사전 요구사항

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) 설치

### 설치 및 실행

```bash
# 1. docker-compose.yml 다운로드
mkdir -p meetnote && cd meetnote
curl -O https://raw.githubusercontent.com/changsu-jin/meetnote/main/backend/docker-compose.yml

# 2. 이메일 전송 설정 (선택 — 이메일 기능 사용 시 필수)
cat > .env << 'EOF'
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your@gmail.com
SMTP_PASSWORD="앱비밀번호"
EOF
# 비밀번호에 공백이 있으면 반드시 따옴표로 감싸세요

# 3. 서버 실행
docker compose up -d
```

> `.env` 파일 없이도 서버는 정상 동작합니다 (녹음, 전사, 화자구분, 요약 모두 가능).
> 이메일 전송 기능을 사용하려면 SMTP 설정이 필요합니다.

### 데이터 영속화

`docker-compose.yml`에서 `./data` 디렉토리를 볼륨 마운트합니다.
컨테이너를 삭제해도 화자 DB, 녹음 파일은 호스트에 유지됩니다.

---

## 서버 환경변수 (.env)

Docker, macOS 로컬 모두 `.env` 파일로 서버 설정을 관리합니다. 모두 선택사항이며, 기본값으로 동작합니다.

| 변수 | 기본값 | 설명 |
|------|--------|------|
| `HUGGINGFACE_TOKEN` | (없음) | macOS 로컬 전용 — 최초 모델 다운로드용. Docker는 불필요 |
| `API_KEY` | (없음) | 서버 인증용 키 (플러그인 설정과 일치시켜야 함) |
| `SMTP_HOST` | `smtp.gmail.com` | SMTP 메일 서버 |
| `SMTP_PORT` | `587` | SMTP 포트 |
| `SMTP_USER` | (없음) | SMTP 계정 |
| `SMTP_PASSWORD` | (없음) | SMTP 앱 비밀번호 |
| `SMTP_USE_TLS` | `true` | TLS 사용 여부 |
| `WHISPER_MODEL` | `large-v3-turbo` | Whisper 모델 크기 |
| `WHISPER_LANGUAGE` | `ko` | 인식 언어 |
| `WHISPER_DEVICE` | `auto` | auto / cpu / cuda / mps |
| `ENCRYPTION_ENABLED` | `false` | 녹음 파일 암호화 |
| `AUTO_DELETE_DAYS` | `0` | 녹음 자동 삭제 (0 = 비활성) |
| `SERVER_PORT` | `8765` | 서버 포트 |
| `SSO_AUTH_URL` | (없음) | **단체 모드** SSO 로그인 페이지 URL (브라우저 리다이렉트) |
| `SSO_SERVER_HOST` | (없음) | **단체 모드** SSO gRPC 서버 호스트 (예: PurpleAuth) |
| `SSO_SERVER_PORT` | `9100` | **단체 모드** SSO gRPC 서버 포트 |
| `SSO_CLIENT_ID` | (없음) | **단체 모드 활성화 키** — 값이 있으면 SSO 미들웨어 등록, 모든 API에 토큰 인증 강제 |
| `SSO_CLIENT_SECRET` | (없음) | **단체 모드** OAuth client secret |
| `SSO_REDIRECT_URI` | (없음) | **단체 모드** OAuth callback URL (예: `http://localhost:8765/auth/callback`) |

> 발신자 이메일(From)은 서버가 아닌 **플러그인 설정**에서 관리합니다.
> **단체 모드 진입은 `SSO_CLIENT_ID`가 결정** — 비어 있으면 SSO 미들웨어 미등록(=단독 모드), 값 있으면 등록(=단체 모드).

---

## 단체 모드 SSO 인증 셋업

> 조직 단위 사용. 단독 모드 사용자는 이 섹션 건너뜁니다.

### 1. 사전 준비

SSO 서버(예: PurpleAuth) 운영팀에서 다음 정보를 받습니다:
- 인증 URL (브라우저 리다이렉트용)
- gRPC 서버 host:port
- OAuth client ID / client secret
- callback redirect URI (서버 외부 노출 주소)

### 2. backend `.env`에 SSO 변수 추가

```bash
# 단체 모드 — SSO 인증 활성화
SSO_AUTH_URL=https://auth.your-org.com
SSO_SERVER_HOST=auth.your-org.com
SSO_SERVER_PORT=9100
SSO_CLIENT_ID=meetnote-prod
SSO_CLIENT_SECRET=<secret>
SSO_REDIRECT_URI=https://meetnote.your-org.com/auth/callback
```

### 3. 서버 재기동 → 로그로 확인

```bash
docker compose restart  # 또는 venv 재기동
docker compose logs | grep "SSO authentication enabled"
# → SSO authentication enabled (server=auth.your-org.com:9100).
```

### 4. 플러그인에서 검증

- Obsidian 사이드 패널 열기 → **"로그인이 필요합니다"** prompt
- "로그인" 클릭 → SSO 페이지 → 인증 → 토큰 자동 발급
- 사이드 패널 우상단에 사용자 ID + "로그아웃" 버튼 표시

### 5. 운영 정책

- 토큰 유효 기간은 SSO 서버 정책 따름. 만료 시 자동 갱신 시도 → 실패하면 로그인 prompt 재표시
- 회의/녹음/화자 DB는 `user_id` 기준 격리. 다른 사용자가 동일 서버 사용해도 본인 데이터만 보임
- 단독 → 단체 전환 시 기존 녹음의 `user_id`가 비어 있어 별도 마이그레이션 스크립트 필요 (현재 미제공)

---

---

## HuggingFace 토큰 발급

> **macOS 로컬(venv) 설치 시에만 필요합니다.** Docker는 모델이 이미지에 포함되어 있어 토큰이 불필요합니다.

화자 구분 AI 모델을 HuggingFace에서 다운로드하기 위해 필요합니다. **최초 1회만** 진행하면 됩니다.

### 1. 회원가입

[huggingface.co](https://huggingface.co)에서 **무료 회원가입**합니다.

### 2. 모델 이용약관 동의

아래 두 페이지에 각각 방문하여 **"Agree"** 버튼을 클릭합니다:

- [pyannote/speaker-diarization-3.1](https://huggingface.co/pyannote/speaker-diarization-3.1)
- [pyannote/segmentation-3.0](https://huggingface.co/pyannote/segmentation-3.0)

### 3. 토큰 생성

1. [토큰 생성 페이지](https://huggingface.co/settings/tokens)로 이동
2. "Create new token" 클릭
3. Type: **Read** 선택
4. 이름: 아무거나 입력 (예: `meetnote`)
5. "Create token" 클릭
6. 생성된 토큰(`hf_`로 시작)을 복사해두세요

### 4. 토큰 설정

`install-local.sh` 실행 중 토큰 입력 프롬프트가 나타나면 붙여넣으면 자동 저장됩니다.

수동으로 설정하려면 `backend/.env` 파일에 추가합니다:

```bash
HUGGINGFACE_TOKEN=hf_your_token_here
```

---

## Obsidian 플러그인 설치 (BRAT)

서버 설치 방식(Docker / 로컬)에 관계없이 동일한 과정입니다.

### 1. BRAT 설치

1. **Obsidian** 열기
2. 설정 (좌측 하단 톱니바퀴) → **커뮤니티 플러그인**
3. "제한 모드" 비활성화 → **"찾아보기"** 클릭
4. **BRAT** 검색 → 설치 → 활성화

### 2. MeetNote 플러그인 추가

1. 설정 → **Obsidian42 - BRAT** → **"Add Beta Plugin"**
2. 저장소 URL 입력:
   ```
   changsu-jin/meetnote
   ```
3. "Add Plugin" 클릭 → BRAT이 자동으로 다운로드 및 설치
4. 설정 → 커뮤니티 플러그인 → **MeetNote** 활성화

> BRAT을 사용하면 플러그인 업데이트 시 자동 알림을 받을 수 있습니다.

---

## 플러그인 설정

Obsidian 설정 → **MeetNote**에서 아래 7가지 항목을 확인합니다.

| 설정 | 기본값 | 설명 |
|------|--------|------|
| **Server URL** | `ws://localhost:8765/ws` | 백엔드 서버 주소. 원격 서버를 사용한다면 해당 주소로 변경 |
| **API Key** | (없음) | 서버 인증키. 서버의 `API_KEY` 환경변수와 동일하게 설정 |
| **Auto Link Enabled** | `true` | 회의 간 자동 태그/링크 생성 |
| **Participant Suggest Path** | (없음) | 참석자 자동완성에 사용할 파일 경로 |
| **Audio Device** | (없음) | 오디오 입력 디바이스 선택 |
| **Email From Address** | (없음) | 이메일 발송 시 발신자 주소 (본인 회사 이메일) |
| **GitLab Link Enabled** | `false` | GitLab 이슈 자동 링크 |

> **최소 설정**: Server URL(기본값 사용 가능)과 Email From Address만 입력하면 바로 사용할 수 있습니다.

---

## 첫 녹음 테스트

서버와 플러그인 설치가 완료되었으면 아래 순서로 테스트합니다.

1. 서버가 실행 중인지 확인 (터미널 또는 Docker)
2. Obsidian에서 새 문서 만들기 (`Cmd + N`)
3. 좌측 리본의 **마이크 아이콘** 클릭 → 녹음 시작
4. "마이크 접근 허용" 팝업이 뜨면 **허용** 클릭
5. 10초 정도 말하기
6. 마이크 아이콘 다시 클릭 → 녹음 중지
7. 우측 사이드패널에서 **"처리"** 버튼 클릭
8. 처리 완료 후 문서에 회의록이 생성됩니다!

> 첫 처리 시 모델 로딩으로 30초~1분 정도 걸릴 수 있습니다. 두 번째부터는 빨라집니다.

---

## 서버 업데이트 방법

### Docker 서버

```bash
cd meetnote/backend

# 최신 이미지 가져오기
docker compose pull

# 컨테이너 재시작
docker compose up -d
```

### macOS 로컬 서버

```bash
cd ~/meetnote

# 최신 코드 가져오기
git pull

# 의존성 업데이트
cd backend
bash install-local.sh
```

> 업데이트 후 서버를 재시작해야 합니다: `bash start-local.sh`

---

## 기존 버전에서 업그레이드 (upgrade.sh)

이전 버전의 MeetNote를 사용하고 있었다면, `upgrade.sh`로 데이터를 새 구조로 이관할 수 있습니다.

이 스크립트는 다음 작업을 자동으로 수행합니다:
- `recordings/` → `data/recordings/` 디렉토리 이동
- `speakers.json`, `meetnote.key`, `audit.log` → `data/` 하위로 이동
- `config.yaml` → `.env` 형식으로 변환
- 기존 녹음 파일에 `user_id` 태깅 및 파일명 통일

```bash
cd meetnote/backend
bash upgrade.sh
```

> 이미 업그레이드된 환경에서는 자동으로 감지하여 스킵합니다. 안전하게 여러 번 실행할 수 있습니다.

---

## 문제 해결

설치/실행 중 문제가 발생하면 [문제 해결 가이드(TROUBLESHOOTING.md)](TROUBLESHOOTING.md)를 참고하세요.

---

## 일상 사용 요약

### 매번 하는 것 (macOS 로컬)
1. 터미널에서 `cd ~/meetnote/backend && bash start-local.sh`
2. Obsidian 열기 → 문서 열기/생성 → 녹음 시작/중지 → 처리

> 자동 시작을 설정했다면 1번은 불필요합니다. (`bash install-autostart.sh`)

### 매번 하는 것 (Docker)
1. Docker Desktop 실행 확인 (자동 시작 설정 권장)
2. Obsidian 열기 → 문서 열기/생성 → 녹음 시작/중지 → 처리

### 서버 종료
- macOS 로컬: 터미널에서 `Ctrl + C`
- Docker: `cd meetnote/backend && docker compose down`
