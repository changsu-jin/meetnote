#!/bin/bash
#
# MeetNote 전체 테스트 실행 스크립트
#
# 사용법:
#   bash run-tests.sh   # Backend + TS + E2E + 해피 패스 (real audio) — ~3분
#
# 스테이지:
#   [1/4] Backend API (pytest)
#   [2/4] TypeScript 타입 체크 + 빌드
#   [3/4] Playwright E2E
#   [4/4] 최종 해피 패스 검증 — fixture WAV로 전체 파이프라인 + 이메일 발송
#
# 실행 전 확인사항:
# - 서버가 포트 8766에서 실행 중 (스크립트가 자동 재시작)
# - Obsidian이 --remote-debugging-port=9222 로 실행 중 (스크립트가 자동 재시작)
# - Test vault가 열려있어야 함
#

# set -e 사용하지 않음 — 테스트 실패 시에도 리포트 생성까지 진행
#
# Broken-pipe 안전장치 — 호출자(tail, head, less 등)가 중간에 죽으면
# stdout/stderr에 쓰다가 SIGPIPE가 오는데, 이때 스크립트가 조용히 멈추지 않고
# 즉시 종료되도록 강제. (이전에 Claude Code에서 pipe reader 취소 시
# run-tests.sh가 sleep 상태로 15분 이상 남아 있던 사례 방지)
trap 'echo "[run-tests.sh] broken pipe — aborting" >&2; exit 141' PIPE

ROOT="$(cd "$(dirname "$0")" && pwd)"
BACKEND="$ROOT/backend"
PLUGIN="$ROOT/plugin"
REPORT_FILE="$ROOT/.internal/testing/TEST_REPORT.md"
# 사용자별로 다를 수 있는 값들은 환경변수로 오버라이드 가능. 다른 맥북에 옮길 때
# ~/.zshrc에 export MEETNOTE_TEST_VAULT=... 한 번만 넣으면 끝. 자세한 내용은
# docs/DEVELOPMENT.md 참고.
TEST_EMAIL="${MEETNOTE_TEST_EMAIL:-cs.jin@purple.io}"
TEST_VAULT="${MEETNOTE_TEST_VAULT:-/Users/changsu.jin/Works/data/obsidian-vault/test}"
TEST_VAULT_NAME="${MEETNOTE_TEST_VAULT_NAME:-test}"
SERVER_PORT="${MEETNOTE_TEST_SERVER_PORT:-8766}"

# 테스트 전용 Obsidian 인스턴스 — 운영 Obsidian과 완전 격리된 user-data-dir.
# 이 격리 덕분에 운영 vault를 열어둔 상태로 업무하면서 테스트를 동시 실행할 수 있다.
# pkill/pgrep도 이 경로 패턴으로만 매칭하여 운영 Obsidian을 절대 건드리지 않는다.
TEST_OBSIDIAN_DIR="$HOME/.meetnote-test-obsidian"
export TEST_VAULT_NAME  # helpers/obsidian.ts가 vault 이름 가드에 사용

# Obsidian CDP는 127.0.0.1에만 리슨하지만 Node 18+의 dns.lookup은
# verbatim 모드라 localhost를 ::1(IPv6)로 먼저 해석해 ECONNREFUSED가 난다.
# playwright helpers/obsidian.ts가 이 env를 읽어 쓴다.
export OBSIDIAN_CDP_URL="http://127.0.0.1:9222"

# ── SSO 테스트 모드 분기 ─────────────────────────────────────────────
# default = SSO OFF (master 호환 회귀 방지). MEETNOTE_TEST_SSO=1 일 때만
# SSO ON 모드. .env에 SSO 변수가 있어도 OFF 모드에선 강제 unset 하여 일관성 보장.
# 매트릭스:
#   bash run-tests.sh                       # SSO OFF (default)
#   MEETNOTE_TEST_SSO=1 bash run-tests.sh   # SSO ON
if [ "${MEETNOTE_TEST_SSO:-0}" = "1" ]; then
    TEST_SSO_MODE="ON"
    # SSO 활성화 — 단, 외부 PurpleAuth 의존을 끊기 위해 SSOClient를 mock host로 강제.
    # backend/auth/sso_client.py의 MOCK_HOST 분기가 모든 RPC를 가짜 valid 응답으로 처리.
    # plugin tests/helpers/obsidian.ts의 TEST_SSO_TOKEN과 매칭.
    export SSO_CLIENT_ID="${SSO_CLIENT_ID:-test-client-id}"
    export SSO_CLIENT_SECRET="${SSO_CLIENT_SECRET:-test-client-secret}"
    export SSO_SERVER_HOST="mock"
    export SSO_SERVER_PORT="9100"
    export SSO_AUTH_URL="${SSO_AUTH_URL:-http://mock/login}"
    export SSO_REDIRECT_URI="${SSO_REDIRECT_URI:-http://localhost:8766/auth/callback}"
else
    TEST_SSO_MODE="OFF"
    # config_env._load_dotenv는 os.environ.setdefault 정책이라 unset만으론
    # .env가 다시 채운다. 빈 문자열로 강제 export → setdefault가 이미 set된
    # 변수로 간주해 .env값 무시. SSOConfig.enabled=bool(client_id) → False.
    # 단 SSO_SERVER_PORT는 int() 변환 대상이라 숫자값 유지 (enabled=False면 어차피 미사용).
    export SSO_CLIENT_ID=""
    export SSO_AUTH_URL=""
    export SSO_SERVER_HOST=""
    export SSO_SERVER_PORT="9100"
    export SSO_CLIENT_SECRET=""
    export SSO_REDIRECT_URI=""
fi
export TEST_SSO_MODE

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[0;33m'
GRAY='\033[0;37m'
NC='\033[0m'
BOLD='\033[1m'

PASS=0
FAIL=0

# ── 스테이지 선택 ────────────────────────────────────────────
# MEETNOTE_STAGES 로 실행할 스테이지만 고른다 (기본: 전부).
#   MEETNOTE_STAGES=backend            # pytest 만
#   MEETNOTE_STAGES=build,e2e          # 타입체크·빌드 + Playwright E2E
# 게이트 계층(docs/LIFECYCLE.md): 커밋=변경 범위만 / push=전체 SSO OFF /
# 릴리즈(태그)=두 모드 전부. 무거운 해피 패스(real audio)를 매 커밋마다
# 돌리던 것을 덜어내기 위한 장치다.
MEETNOTE_STAGES="${MEETNOTE_STAGES:-backend,build,e2e,happy}"
SKIPPED_STAGES=""

# 스테이지를 건너뛰어도 리포트/최종 exit 판정이 미정의 변수를 참조하지 않도록 초기화.
HAPPY_EXIT=0
HAPPY_FAILED=0
HAPPY_PASSED=0
HAPPY_DOC_FULL=""

stage_on() {
    case ",${MEETNOTE_STAGES}," in
        *",$1,"*) return 0 ;;
        *) return 1 ;;
    esac
}

# 어떤 스테이지가 실제로 돌았는지 미리 확정한다. 리포트가 이 플래그를 보고
# 스킵된 레이어를 SKIP 으로 찍는다 — 안 그러면 /tmp 에 남은 지난 실행 로그를
# 집계해 "돌지도 않은 레이어가 통과"로 보인다.
for _s in backend build e2e happy; do
    if stage_on "$_s"; then
        eval "RAN_${_s}=1"
    else
        eval "RAN_${_s}=0"
        SKIPPED_STAGES="${SKIPPED_STAGES} ${_s}"
    fi
done

# githooks/ 를 훅 경로로 자동 연결 — core.hooksPath 는 로컬 설정이라 clone 해도
# 따라오지 않는다. 새 맥에서 처음 테스트를 돌리는 순간 훅이 붙게 해 둔다.
if [ "$(git -C "$ROOT" config core.hooksPath 2>/dev/null)" != "githooks" ] && [ -d "$ROOT/githooks" ]; then
    git -C "$ROOT" config core.hooksPath githooks
    echo "✓ git hooks 연결됨 (core.hooksPath=githooks)"
fi

# ── 구조화된 로그 헬퍼 ───────────────────────────────────────
# 단계 간 시각적 구분을 명확히 하기 위한 헬퍼.
BAR="━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

banner() {
    # 최상위 Phase 배너 (테스트 실행, 결과 리포트 등)
    echo ""
    echo -e "${BOLD}${BAR}${NC}"
    echo -e "${BOLD}  $1${NC}"
    echo -e "${BOLD}${BAR}${NC}"
    echo ""
}

section() {
    # 서브 섹션 헤더 (잔여 프로세스 정리, [N/4] 스테이지 등)
    echo ""
    echo -e "${BOLD}▶ $1${NC}"
}

step() {
    # 작업 결과 한 줄 (OK/FAIL/SKIP)
    local label="$1"
    local state="$2"      # ok | fail | skip | warn | info
    local detail="$3"
    local marker
    case "$state" in
        ok)   marker="${GREEN}✓${NC}" ;;
        fail) marker="${RED}✗${NC}" ;;
        skip) marker="${YELLOW}⏭${NC}" ;;
        warn) marker="${YELLOW}⚠${NC}" ;;
        *)    marker="${GRAY}·${NC}" ;;
    esac
    if [ -n "$detail" ]; then
        echo -e "  ${marker} ${label} ${GRAY}— ${detail}${NC}"
    else
        echo -e "  ${marker} ${label}"
    fi
}

# ── 환경 준비 배너 ────────────────────────────────────────────
banner "환경 준비"
echo -e "  ${BOLD}모드${NC}: SSO ${TEST_SSO_MODE} ${GRAY}(MEETNOTE_TEST_SSO=${MEETNOTE_TEST_SSO:-0})${NC}"
echo
section "잔여 프로세스 정리"
# 이전 실행이 비정상 종료되면 다음 프로세스들이 남아 있을 수 있음:
# - bash run-tests.sh (이 스크립트 자신의 이전 인스턴스)
# - python server.py (테스트용 8766 서버)
# - pytest / node playwright (테스트 러너)
# - playwright test-server (장시간 떠 있는 Playwright HTTP 서버)
# - tail -f /tmp/meetnote-test-*.log (실시간 로그 출력용)
# - Obsidian (--remote-debugging-port=9222)
# 모두 강제 종료하여 다음 실행의 초기 상태를 깨끗하게 만든다.

MY_PID=$$

cleanup_by_pattern() {
    local label="$1"
    local pattern="$2"
    local pids
    pids=$(pgrep -f "$pattern" 2>/dev/null | grep -vw "$MY_PID" || true)
    if [ -n "$pids" ]; then
        echo "$pids" | xargs kill -9 2>/dev/null
        step "$label" warn "killed $(echo "$pids" | wc -w | tr -d ' ')"
    fi
}

cleanup_by_pattern "이전 run-tests.sh" "bash run-tests\.sh"
PORT_PIDS=$(lsof -ti :${SERVER_PORT} 2>/dev/null || true)
if [ -n "$PORT_PIDS" ]; then
    echo "$PORT_PIDS" | xargs kill -9 2>/dev/null
    step "서버 (:${SERVER_PORT})" warn "killed $(echo "$PORT_PIDS" | wc -w | tr -d ' ')"
fi
cleanup_by_pattern "python server.py --port ${SERVER_PORT}" "python.*server\.py.*--port ${SERVER_PORT}"
cleanup_by_pattern "pytest" "python -m pytest tests/"
cleanup_by_pattern "playwright test" "node.*@playwright/test"
cleanup_by_pattern "tail -f /tmp/meetnote-test" "tail -f /tmp/meetnote-test-"
# 테스트 전용 Obsidian만 kill — user-data-dir 경로 패턴으로 운영 Obsidian과 구분한다.
# 과거 pkill -9 -f "Obsidian"이 운영 Obsidian까지 무차별 종료해 vault가 섞이는
# 구조적 버그가 있었다 (2026-04-23 확인). 절대 복원하지 말 것.
cleanup_by_pattern "테스트 Obsidian" "Obsidian.*meetnote-test-obsidian"
# CDP 포트 9222는 이 프로젝트의 테스트 전용 약속. 점유자가 있으면 강제 정리한다.
# 운영 Obsidian은 --remote-debugging-port 없이 실행되므로 이 포트를 쓰지 않는다.
# 이전 run-tests.sh가 띄운 (user-data-dir 없는) 레거시 인스턴스나 다른 점유자를
# 구조적으로 비워 새 격리 인스턴스가 뜰 수 있게 한다.
CDP_9222_PIDS=$(lsof -ti :9222 2>/dev/null || true)
if [ -n "$CDP_9222_PIDS" ]; then
    echo "$CDP_9222_PIDS" | xargs kill -9 2>/dev/null
    step "CDP 9222 점유자" warn "killed $(echo "$CDP_9222_PIDS" | wc -w | tr -d ' ')"
fi

sleep 2
if lsof -ti :${SERVER_PORT} > /dev/null 2>&1; then
    lsof -ti :${SERVER_PORT} | xargs kill -9 2>/dev/null
    sleep 1
fi
step "정리 완료" ok

section "플러그인 빌드 (선행)"
# Obsidian은 main.js 변경을 자동 감지하지 않음 — 반드시 Obsidian 시작 전에 빌드.
(cd "$PLUGIN" && npm run build > /tmp/meetnote-test-prebuild.log 2>&1)
if [ $? -eq 0 ]; then
    step "tsc + esbuild" ok
else
    step "tsc + esbuild" fail
    cat /tmp/meetnote-test-prebuild.log
    exit 1
fi

section "파일 시스템 초기화"
rm -f "$BACKEND"/data/recordings/*.wav 2>/dev/null
rm -f "$BACKEND"/data/recordings/*.meta.json 2>/dev/null
rm -f "$BACKEND"/data/recordings/*.done 2>/dev/null
rm -f "$BACKEND"/data/recordings/_merged_* 2>/dev/null
rm -f "$BACKEND"/data/speakers.json "$BACKEND"/data/speakers.json.bak 2>/dev/null
rm -rf "$PLUGIN/test-results" 2>/dev/null
find "$TEST_VAULT" -name "_test_*" -delete 2>/dev/null
find "$TEST_VAULT" -path "*/meetings/*" -name "*.md" -delete 2>/dev/null
rmdir "$TEST_VAULT/meetings" 2>/dev/null
# 테스트 vault 외관을 라이트 테마로 강제. Playwright 스크린샷/스냅샷이
# 다크 테마에서 가독성이 떨어지고, 운영 사용 vault와 외관을 분리해
# "지금 보고 있는 게 테스트용"임을 시각적으로 인지하기 쉽게 한다.
# Obsidian의 테마 키는 "theme" (값: "moonstone"=light, "obsidian"=dark).
# 잘못된 키("baseTheme")를 쓰면 Obsidian이 무시하고 default로 덮어쓴다.
mkdir -p "$TEST_VAULT/.obsidian"
cat > "$TEST_VAULT/.obsidian/appearance.json" <<'EOF'
{"theme":"moonstone","accentColor":""}
EOF
step "데이터 정리" ok

section "프로세스 재시작"
# 서버 실행 전략:
# - (cd && source && exec nohup python ...) & → subshell이 exec로 python을 대체
# - exec 덕분에 subshell wrapper 없이 $!가 python 직접 PID를 가리킴
# - disown $!로 main bash 작업 테이블에서 제거 → bash가 나중에 python이
#   SIGKILL될 때 "Killed: 9" 메시지를 출력하지 않음
# - </dev/null로 stdin 차단 → SIGHUP/EOF 전파 방지
(
    cd "$BACKEND" && source venv/bin/activate && \
    # 테스트 서버는 CPU로 강제 — 운영 서버(8765)도 같은 머신에서 MPS를 쓰면
    # Apple Silicon Metal command buffer 충돌이 일어나 양쪽 또는 한쪽이 죽음
    # (2026-04-26 확인: AGXG14XFamilyCommandBuffer assertion + resource leak).
    # 테스트 처리 속도가 약간 느려지지만(STT/diarization ~1.5x), 운영과 동시
    # 실행이 안정적으로 가능해진다.
    export WHISPER_DEVICE=cpu DIARIZATION_DEVICE=cpu PYTORCH_ENABLE_MPS_FALLBACK=1 && \
    exec nohup python server.py --port ${SERVER_PORT} > /tmp/meetnote-server.log 2>&1 < /dev/null
) &
disown $! 2>/dev/null || true
for i in $(seq 1 15); do
    sleep 2
    if curl -s --connect-timeout 1 "http://localhost:${SERVER_PORT}/health" 2>/dev/null | grep -qF '"ok":true'; then
        step "서버 (:${SERVER_PORT})" ok
        break
    fi
    if [ $i -eq 15 ]; then step "서버 (:${SERVER_PORT})" fail "timeout"; fi
done

# ML 모델 warm-up — Whisper + pyannote 모델은 첫 호출 시 ~30-60초 걸려 로드된다.
# 해피 패스 [4/4]에서 처리 버튼 클릭 후 타임아웃되는 flaky 실패의 근본 원인.
# 서버 시작 직후 짧은 fixture WAV로 /process-file을 한 번 호출해서 모델을 미리 로드.
WARMUP_WAV="$BACKEND/tests/fixtures/test_meeting.wav"
if [ -f "$WARMUP_WAV" ]; then
    WARMUP_DEST="$BACKEND/data/recordings/_warmup_.wav"
    cp "$WARMUP_WAV" "$WARMUP_DEST"
    echo '{"user_id":"_warmup_","document_name":"_warmup_"}' > "${WARMUP_DEST%.wav}.meta.json"
    # timeout 120초 — 이 안에 안 끝나면 FAIL 찍고 넘어감 (서버가 살아있으면 이후 테스트에서 잡힘)
    timeout 120 curl -s -X POST "http://localhost:${SERVER_PORT}/process-file" \
        -H "Content-Type: application/json" \
        -d "{\"file_path\":\"${WARMUP_DEST}\"}" > /dev/null 2>&1
    WARMUP_EXIT=$?
    rm -f "$WARMUP_DEST" "${WARMUP_DEST%.wav}.meta.json" "${WARMUP_DEST%.wav}.done" 2>/dev/null
    if [ $WARMUP_EXIT -eq 0 ]; then
        step "ML 모델 warm-up" ok
    else
        step "ML 모델 warm-up" fail "timeout or error — 해피 패스 H2가 느릴 수 있음"
    fi
fi

ensure_test_obsidian_config() {
    # 테스트 전용 user-data-dir이 비어 있으면 Obsidian이 welcome/vault-picker 화면을 띄워
    # Playwright가 .workspace를 찾지 못하고 멈춘다. obsidian.json을 직접 seed하여
    # 첫 실행부터 test vault가 자동으로 열리도록 만든다. 해시값은 임의이고,
    # Obsidian 내부 식별자로만 쓰이므로 고정 값 사용.
    mkdir -p "$TEST_OBSIDIAN_DIR"
    local cfg="$TEST_OBSIDIAN_DIR/obsidian.json"
    if [ ! -f "$cfg" ]; then
        local now_ms=$(date +%s)000
        cat > "$cfg" <<EOF
{"vaults":{"meetnotetestvault":{"path":"$TEST_VAULT","ts":$now_ms,"open":true}},"cli":true}
EOF
        step "Obsidian 설정 seed" ok "~/.meetnote-test-obsidian/obsidian.json (test vault 자동 오픈)"
    fi
}

start_obsidian() {
    # nohup + stdin /dev/null + append log — run-tests.sh가 pipe/terminal로 돌다
    # 죽어도 Obsidian이 SIGHUP을 받지 않도록 완전 분리.
    # --user-data-dir로 운영 Obsidian과 완전 격리된 인스턴스를 띄움.
    ensure_test_obsidian_config
    echo "=== $(date '+%H:%M:%S') start_obsidian ===" >> /tmp/meetnote-obsidian.log
    nohup /Applications/Obsidian.app/Contents/MacOS/Obsidian \
        --remote-debugging-port=9222 \
        --user-data-dir="$TEST_OBSIDIAN_DIR" \
        >> /tmp/meetnote-obsidian.log 2>&1 < /dev/null &
    disown
    for i in $(seq 1 15); do
        sleep 2
        if curl -s --connect-timeout 1 http://127.0.0.1:9222/json/version 2>/dev/null | grep -qF '"Browser"'; then
            return 0
        fi
    done
    return 1
}

ensure_obsidian() {
    # CDP가 살아 있지 않으면 한 번 재시작 시도.
    # 운영 Obsidian은 --user-data-dir이 다르므로 이 패턴에 매칭되지 않음.
    if curl -s --connect-timeout 1 http://127.0.0.1:9222/json/version 2>/dev/null | grep -qF '"Browser"'; then
        return 0
    fi
    echo -e "  ${YELLOW}⚠${NC} Obsidian CDP 응답 없음 — 재시작 시도 ($(date '+%H:%M:%S'))"
    echo "=== $(date '+%H:%M:%S') ensure_obsidian detected dead Obsidian ===" >> /tmp/meetnote-obsidian.log
    pkill -9 -f "Obsidian.*meetnote-test-obsidian" 2>/dev/null || true
    sleep 1
    start_obsidian
}

# Obsidian 생존 기록 — 시작부터 주기적으로 ps 정보를 남겨 "언제 죽었나"를 사후 추적.
obsidian_watch_start() {
    (
        while true; do
            ts=$(date '+%H:%M:%S')
            if curl -s --connect-timeout 1 http://127.0.0.1:9222/json/version 2>/dev/null | grep -qF '"Browser"'; then
                state="ALIVE"
            else
                state="DEAD"
            fi
            pid=$(pgrep -f "Obsidian.*meetnote-test-obsidian" | head -1)
            echo "$ts watch state=$state pid=${pid:-none}" >> /tmp/meetnote-obsidian.log
            sleep 5
        done
    ) &
    OBSIDIAN_WATCH_PID=$!
    disown $OBSIDIAN_WATCH_PID 2>/dev/null || true
}

obsidian_watch_stop() {
    if [ -n "${OBSIDIAN_WATCH_PID:-}" ]; then
        kill $OBSIDIAN_WATCH_PID 2>/dev/null || true
    fi
}

if start_obsidian; then
    step "Obsidian (CDP 9222)" ok
else
    step "Obsidian" fail "timeout (15회 polling 실패)"
    tail -20 /tmp/meetnote-obsidian.log 2>/dev/null | sed 's/^/    /'
fi
sleep 2
obsidian_watch_start

# ── 환경 검증 ────────────────────────────────────────────────
banner "환경 검증"

section "의존성 확인"

HEALTH=$(curl -s --connect-timeout 3 "http://localhost:$SERVER_PORT/health" 2>/dev/null || echo "")
if echo "$HEALTH" | grep -qF '"ok":true'; then
    step "테스트 서버 (localhost:$SERVER_PORT)" ok
else
    step "테스트 서버 (localhost:$SERVER_PORT)" fail
    echo "    실행: cd backend && source venv/bin/activate && python server.py --port $SERVER_PORT"
    exit 1
fi

PROD_HEALTH=$(curl -s --connect-timeout 1 "http://localhost:8765/health" 2>/dev/null || echo "")
if echo "$PROD_HEALTH" | grep -qF '"ok":true'; then
    step "운영 서버 (:8765) 격리" warn "실행 중 — 8766만 사용"
else
    step "운영 서버 (:8765) 격리" ok "꺼짐"
fi

CDP=$(curl -s --connect-timeout 3 "http://localhost:9222/json/version" 2>/dev/null || echo "")
if echo "$CDP" | grep -qF '"Browser"'; then
    step "Obsidian CDP (localhost:9222)" ok
else
    step "Obsidian CDP (localhost:9222)" fail
    exit 1
fi

PAGES=$(curl -s --connect-timeout 3 "http://localhost:9222/json" 2>/dev/null || echo "")
if echo "$PAGES" | grep -q "obsidian"; then
    step "Test vault" ok
else
    step "Test vault" warn "Obsidian 페이지를 찾을 수 없음"
fi

# ── 테스트 실행 ──────────────────────────────────────────────
banner "테스트 실행"

# ── [1/4] Backend API ────────────────────────────────────────
if stage_on backend; then
section "[1/4] Backend API (pytest)"
cd "$BACKEND"
source venv/bin/activate

# pytest는 조용히 실행 후 결과만 표시. tee/tail -f 파이프라인은 Terminated 메시지,
# PID 오매칭, playwright 매달림 등 반복적 문제를 일으켜 전부 제거.
PYTHONWARNINGS=ignore python -m pytest tests/ --tb=short -q --disable-warnings \
    > /tmp/meetnote-test-backend.log 2>&1
BACKEND_EXIT=$?
BACKEND_RESULT=$(grep -E "[0-9]+ passed|[0-9]+ failed" /tmp/meetnote-test-backend.log | tail -1)
if echo "$BACKEND_RESULT" | grep -qF "failed"; then
    step "pytest" fail "$BACKEND_RESULT"
    FAIL=$((FAIL + 1))
elif echo "$BACKEND_RESULT" | grep -qF "passed"; then
    step "pytest" ok "$BACKEND_RESULT"
    PASS=$((PASS + 1))
else
    step "pytest" fail "결과 파싱 실패"
    FAIL=$((FAIL + 1))
fi

fi

# ── [2/4] TypeScript 빌드 ────────────────────────────────────
if stage_on build; then
section "[2/4] TypeScript 타입 체크 + 빌드"
cd "$PLUGIN"

npm run build > /tmp/meetnote-test-build.log 2>&1
if [ $? -eq 0 ]; then
    step "tsc --noEmit + esbuild" ok
    PASS=$((PASS + 1))
else
    step "tsc --noEmit + esbuild" fail
    cat /tmp/meetnote-test-build.log
    FAIL=$((FAIL + 1))
fi

fi

# ── [3/4] Playwright E2E (01~09, happy path 제외) ────────────
if stage_on e2e; then
section "[3/4] Playwright E2E 테스트"
cd "$PLUGIN"

ensure_obsidian

> /tmp/meetnote-test-e2e.log
tail -f /tmp/meetnote-test-e2e.log 2>/dev/null &
TAIL_PID=$!
# 99-happy-path.spec.ts는 [4/4]에서 별도 실행.
npx playwright test --config tests/playwright.config.ts \
    tests/e2e/01-side-panel.spec.ts \
    tests/e2e/02-recording-flow.spec.ts \
    tests/e2e/03-speakers.spec.ts \
    tests/e2e/04-rename-processing.spec.ts \
    tests/e2e/05-edge-cases.spec.ts \
    tests/e2e/06-participants.spec.ts \
    tests/e2e/07-recording-list.spec.ts \
    tests/e2e/08-summary-rendering.spec.ts \
    tests/e2e/09-silent-defense.spec.ts \
    tests/e2e/10-sso-auth.spec.ts \
    > /tmp/meetnote-test-e2e.log 2>&1
E2E_EXIT=$?
kill $TAIL_PID 2>/dev/null; wait $TAIL_PID 2>/dev/null
if [ $E2E_EXIT -eq 0 ]; then
    E2E_RESULT=$(grep -E "[0-9]+ passed" /tmp/meetnote-test-e2e.log | tail -1)
    step "playwright (01~09)" ok "$E2E_RESULT"
    PASS=$((PASS + 1))
else
    step "playwright (01~09)" fail
    grep -E "✘|failed|Error" /tmp/meetnote-test-e2e.log | head -10
    FAIL=$((FAIL + 1))
fi

# E2E 후 정리 — 해피 패스 spec이 깨끗한 상태에서 시작하도록 전부 삭제.
rm -rf "$PLUGIN/test-results" 2>/dev/null
find "$TEST_VAULT" -name "_test_*" -delete 2>/dev/null
curl -s "http://localhost:${SERVER_PORT}/recordings/all" 2>/dev/null | python3 -c "
import sys, json, subprocess
port = '${SERVER_PORT}'
try:
    for r in json.load(sys.stdin).get('recordings', []):
        subprocess.run(['curl', '-s', '-X', 'POST', f'http://localhost:{port}/recordings/delete',
            '-H', 'Content-Type: application/json', '-d', json.dumps({'wav_path': r['path']})],
            capture_output=True)
except: pass
" 2>/dev/null
curl -s "http://localhost:${SERVER_PORT}/speakers" 2>/dev/null | python3 -c "
import sys, json, subprocess
port = '${SERVER_PORT}'
try:
    for s in json.load(sys.stdin):
        subprocess.run(['curl', '-s', '-X', 'DELETE', f'http://localhost:{port}/speakers/{s[\"id\"]}'], capture_output=True)
except: pass
" 2>/dev/null
find "$TEST_VAULT" -path "*/meetings/*" -name "*.md" -delete 2>/dev/null
rmdir "$TEST_VAULT/meetings" 2>/dev/null
step "E2E 데이터 정리" ok

fi

# ── [4/4] 해피 패스 (Playwright spec) ────────────────────────
if stage_on happy; then
section "[4/4] 해피 패스 검증 (real audio, Playwright 구동)"
cd "$PLUGIN"

ensure_obsidian

> /tmp/meetnote-test-happy.log
tail -f /tmp/meetnote-test-happy.log 2>/dev/null &
TAIL_PID=$!
# 99-happy-path.spec.ts — 실제 UI를 통해 처리/화자 등록/수동 참석자 추가를 드라이브
# (Claude CLI 요약은 CDP로 호출). 타임아웃 5분.
npx playwright test --config tests/playwright.config.ts \
    --timeout=120000 \
    tests/e2e/99-happy-path.spec.ts \
    > /tmp/meetnote-test-happy.log 2>&1
HAPPY_EXIT=$?
kill $TAIL_PID 2>/dev/null; wait $TAIL_PID 2>/dev/null

HAPPY_PASSED=$(grep -Eo '[0-9]+ passed' /tmp/meetnote-test-happy.log | tail -1 | awk '{print $1}')
HAPPY_FAILED=$(grep -Eo '[0-9]+ failed' /tmp/meetnote-test-happy.log | tail -1 | awk '{print $1}')
HAPPY_PASSED=${HAPPY_PASSED:-0}
HAPPY_FAILED=${HAPPY_FAILED:-0}

# 해피 패스 spec이 최종 MD 경로를 /tmp/meetnote-happy-artifact.txt 에 기록 (spec 내부에서)
HAPPY_DOC_FULL=""
if [ -f /tmp/meetnote-happy-artifact.txt ]; then
    HAPPY_DOC_FULL=$(cat /tmp/meetnote-happy-artifact.txt)
fi

if [ $HAPPY_EXIT -eq 0 ] && [ "$HAPPY_FAILED" = "0" ]; then
    step "playwright (99-happy-path)" ok "${HAPPY_PASSED} passed"
else
    step "playwright (99-happy-path)" fail
    grep -E "✘|failed|Error" /tmp/meetnote-test-happy.log | head -15
fi

if [ -n "$HAPPY_DOC_FULL" ] && [ -f "$HAPPY_DOC_FULL" ]; then
    step "최종 회의록" ok "$HAPPY_DOC_FULL"
fi

echo ""
fi

# ── 결과 리포트 ──────────────────────────────────────────────
banner "결과 리포트"

# 건너뛴 스테이지는 반드시 드러낸다 — 조용한 축소는 "전부 통과"로 오독된다.
if [ -n "$SKIPPED_STAGES" ]; then
    echo ""
    echo "  ⏭  건너뛴 스테이지:${SKIPPED_STAGES}  (MEETNOTE_STAGES=${MEETNOTE_STAGES})"
fi

# Parse counts — macOS BSD grep에는 -P가 없어서 GNU lookbehind를 못 씀.
# 대신 -o + 정규식으로 "N passed" / "N failed" 문자열을 뽑고 숫자 부분만 남긴다.
extract_count() {
    local log="$1"
    local kind="$2"  # "passed" | "failed"
    local line
    line=$(grep -Eo '[0-9]+ '"$kind" "$log" 2>/dev/null | tail -1)
    if [ -z "$line" ]; then
        echo "0"
    else
        echo "$line" | awk '{print $1}'
    fi
}

# 돌지 않은 스테이지는 0 — 지난 실행이 남긴 /tmp 로그를 집계하지 않는다.
if [ "$RAN_backend" = "1" ]; then
    BACKEND_PASSED=$(extract_count /tmp/meetnote-test-backend.log passed)
    BACKEND_FAILED=$(extract_count /tmp/meetnote-test-backend.log failed)
else
    BACKEND_PASSED=0; BACKEND_FAILED=0
fi
if [ "$RAN_e2e" = "1" ]; then
    E2E_PASSED=$(extract_count /tmp/meetnote-test-e2e.log passed)
    E2E_FAILED=$(extract_count /tmp/meetnote-test-e2e.log failed)
else
    E2E_PASSED=0; E2E_FAILED=0
fi
HAPPY_PASSED=${HAPPY_PASSED:-0}
HAPPY_FAILED=${HAPPY_FAILED:-0}
TOTAL_PASSED=$((BACKEND_PASSED + E2E_PASSED + HAPPY_PASSED))
TOTAL_FAILED=$((BACKEND_FAILED + E2E_FAILED + HAPPY_FAILED))

# Count scenarios from SCENARIOS.md
SCENARIOS_FILE="$PLUGIN/tests/SCENARIOS.md"
SCENARIO_TOTAL=0
SCENARIO_AUTO=0
if [ -f "$SCENARIOS_FILE" ]; then
    SCENARIO_TOTAL=$(grep -c '| S[0-9]\|| H[0-9]' "$SCENARIOS_FILE" 2>/dev/null || echo "0")
    SCENARIO_AUTO=$(grep '| S[0-9]\|| H[0-9]' "$SCENARIOS_FILE" | grep -c '| O |' 2>/dev/null || echo "0")
fi

section "합계"
echo ""
echo "  ┌────────────────────────────┬────────┬────────┬────────┐"
echo "  │ 레이어                     │ 통과   │ 실패   │ 상태   │"
echo "  ├────────────────────────────┼────────┼────────┼────────┤"
layer_status() {  # $1=RAN 플래그, $2=실패수
    if [ "$1" != "1" ]; then echo -e "${GRAY}SKIP${NC}"
    elif [ "${2:-0}" = "0" ]; then echo -e "${GREEN}  OK${NC}"
    else echo -e "${RED}FAIL${NC}"; fi
}
printf "  │ [1/4] Backend API          │ %6s │ %6s │ %s │\n" "$BACKEND_PASSED" "$BACKEND_FAILED" "$(layer_status "$RAN_backend" "$BACKEND_FAILED")"
printf "  │ [2/4] TypeScript 빌드      │      - │      - │ %s │\n" "$([ "$RAN_build" != "1" ] && echo -e "${GRAY}SKIP${NC}" || { [ $PASS -ge 1 ] && echo -e "${GREEN}  OK${NC}" || echo -e "${RED}FAIL${NC}"; })"
printf "  │ [3/4] Playwright E2E       │ %6s │ %6s │ %s │\n" "$E2E_PASSED" "$E2E_FAILED" "$(layer_status "$RAN_e2e" "$E2E_FAILED")"
printf "  │ [4/4] 해피 패스 (real)     │ %6s │ %6s │ %s │\n" "$HAPPY_PASSED" "$HAPPY_FAILED" "$(layer_status "$RAN_happy" "$HAPPY_FAILED")"
echo "  ├────────────────────────────┼────────┼────────┼────────┤"
OVERALL_FAIL=$((FAIL + HAPPY_FAILED))
printf "  │ 합계                       │ %6s │ %6s │ %s │\n" "$TOTAL_PASSED" "$TOTAL_FAILED" "$([ $OVERALL_FAIL -eq 0 ] && echo -e "${GREEN}  OK${NC}" || echo -e "${RED}FAIL${NC}")"
echo "  └────────────────────────────┴────────┴────────┴────────┘"
echo ""
echo "  시나리오 커버리지: ${SCENARIO_AUTO}/${SCENARIO_TOTAL} 자동화 (수동 테스트 $((SCENARIO_TOTAL - SCENARIO_AUTO))개)"

section "서버 데이터 현황 (8766)"

HEALTH=$(curl -s --connect-timeout 2 "http://localhost:$SERVER_PORT/health" 2>/dev/null || echo "")
if echo "$HEALTH" | grep -qF '"ok":true'; then
    DEVICE=$(echo "$HEALTH" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('device','?'))" 2>/dev/null || echo "?")
    SPEAKERS=$(echo "$HEALTH" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('speaker_db_count',0))" 2>/dev/null || echo "0")

    PENDING=$(curl -s "http://localhost:$SERVER_PORT/recordings/pending" 2>/dev/null || echo '{"recordings":[]}')
    PENDING_COUNT=$(echo "$PENDING" | python3 -c "import sys,json; print(len(json.load(sys.stdin).get('recordings',[])))" 2>/dev/null || echo "0")

    ALL=$(curl -s "http://localhost:$SERVER_PORT/recordings/all" 2>/dev/null || echo '{"recordings":[]}')
    ALL_COUNT=$(echo "$ALL" | python3 -c "import sys,json; r=json.load(sys.stdin).get('recordings',[]); print(f'{len([x for x in r if x.get(\"processed\")])}/{len(r)}')" 2>/dev/null || echo "0/0")

    echo "  디바이스: $DEVICE"
    echo "  녹음: 대기 ${PENDING_COUNT}건 | 처리완료/전체 ${ALL_COUNT}"
    echo "  화자 DB: ${SPEAKERS}명"
else
    echo "  서버 응답 없음"
fi

# ── MD 리포트 생성 ───────────────────────────────────────────

mkdir -p "$(dirname "$REPORT_FILE")"
REPORT_DATE=$(date "+%Y-%m-%d %H:%M:%S")
OVERALL="PASS"
[ $FAIL -gt 0 ] && OVERALL="FAIL"
[ $HAPPY_FAILED -gt 0 ] && OVERALL="FAIL"

cat > "$REPORT_FILE" << REPORTEOF
# MeetNote 테스트 리포트

> 실행 시각: ${REPORT_DATE}
> 결과: **${OVERALL}**

---

## 요약

| 레이어 | 결과 |
|--------|:----:|
| Backend API (${BACKEND_PASSED}개) | $([ "${BACKEND_FAILED:-0}" = "0" ] && echo "✅ PASS" || echo "❌ FAIL (${BACKEND_FAILED}건)") |
| TypeScript 타입 체크 | $([ $PASS -ge 2 ] && echo "✅ PASS" || echo "❌ FAIL") |
| Playwright E2E (${E2E_PASSED}개) | $([ "${E2E_FAILED:-0}" = "0" ] && echo "✅ PASS" || echo "❌ FAIL (${E2E_FAILED}건)") |
| 해피 패스 (real audio, ${HAPPY_PASSED}개 체크) | $([ "${HAPPY_FAILED:-0}" = "0" ] && echo "✅ PASS" || echo "❌ FAIL (${HAPPY_FAILED}건)") |

시나리오 커버리지: ${SCENARIO_AUTO}/${SCENARIO_TOTAL} 자동화

---

## E2E 테스트 상세

REPORTEOF

# E2E 상세를 섹션별로 그룹핑
python3 -c "
import re

sections = {
    '01-side-panel': {'title': '사이드패널 기본 상태', 'desc': '서버 연결 시 패널 UI 요소가 정상 표시되는지 검증', 'tests': []},
    '02-recording-flow': {'title': '녹음 흐름', 'desc': '녹음 시작→일시중지→재개→중지 전체 라이프사이클 검증', 'tests': []},
    '03-speakers': {'title': '화자 DB 관리', 'desc': '음성 등록 사용자 섹션, 검색, 삭제 Modal 검증', 'tests': []},
    '04-rename-processing': {'title': '파일 rename + 처리', 'desc': '파일 이름 변경 시 패널 반영, 처리 진행률 위치 검증', 'tests': []},
    '05-edge-cases': {'title': '에러/엣지 케이스', 'desc': '버튼 연타, 특수문자, 서버 오프라인 등 예외 상황 검증', 'tests': []},
    '06-participants': {'title': '참석자 관리', 'desc': '음성 인식 참석자, 수동 추가/삭제, 이메일 전송 검증', 'tests': []},
    '07-recording-list': {'title': '녹음 목록 + 처리', 'desc': '대기/완료 항목 렌더링, fallback 제목, 클릭 동작, 큐, 병합 처리 검증', 'tests': []},
    '08-summary-rendering': {'title': '요약 렌더링', 'desc': 'parseSummaryText 분기, placeholder 채움, 실패 메시지 검증', 'tests': []},
    '09-silent-defense': {'title': '무음 녹음 다층 방어 (ADR-006)', 'desc': '트랙 종료/뮤트, pause 중 동결, readyState 가드 검증', 'tests': []},
    '10-sso-auth': {'title': 'SSO 인증 (REC-80, ADR-007)', 'desc': '로그인 prompt, 토큰 주입, 로그아웃 흐름 검증 (SSO ON 모드 한정)', 'tests': []},
}

with open('/tmp/meetnote-test-e2e.log', 'r') as f:
    for line in f:
        line = line.strip()
        # Match: ✓  1 tests/e2e/01-side-panel.spec.ts:26:5 › 테스트명 (시간)
        m = re.match(r'^\s*(✓|✘|-)\s+\d+\s+tests/e2e/(\d+-[\w-]+)\.spec\.ts:\d+:\d+\s+›\s+(.+?)(?:\s+\([\d.]+[ms]+\))?\s*$', line)
        if m:
            status_char, spec, name = m.groups()
            status = '✅' if status_char == '✓' else '❌' if status_char == '✘' else '⏭ skip'
            for key in sections:
                if spec.startswith(key):
                    sections[key]['tests'].append((name, status))
                    break

for key, sec in sections.items():
    if not sec['tests']:
        continue
    passed = sum(1 for _, s in sec['tests'] if s == '✅')
    total = len(sec['tests'])
    print(f'### {sec[\"title\"]} ({passed}/{total})')
    print(f'> {sec[\"desc\"]}')
    print()
    for name, status in sec['tests']:
        print(f'- {status} {name}')
    print()
" >> "$REPORT_FILE"

cat >> "$REPORT_FILE" << REPORTEOF
---

## 해피 패스 검증 (real audio, Playwright 구동)

REPORTEOF

# 해피 패스 spec 결과를 playwright 로그에서 파싱
python3 -c "
import re
with open('/tmp/meetnote-test-happy.log', 'r') as f:
    for line in f:
        line = line.rstrip()
        m = re.match(r'^\s*(✓|✘|-)\s+\d+\s+tests/e2e/99-happy-path\.spec\.ts:\d+:\d+\s+›\s+(.+?)(?:\s+\([\d.]+[ms]+\))?\s*$', line)
        if m:
            status_char, name = m.groups()
            status = '✅' if status_char == '✓' else '❌' if status_char == '✘' else '⏭ skip'
            print(f'- {status} {name}')
" >> "$REPORT_FILE"

cat >> "$REPORT_FILE" << REPORTEOF

$([ -n "$HAPPY_DOC_FULL" ] && [ -f "$HAPPY_DOC_FULL" ] && echo "> 최종 결과물: \`${HAPPY_DOC_FULL}\`")

---

REPORTEOF

# Server data section
HEALTH_JSON=$(curl -s --connect-timeout 2 "http://localhost:${SERVER_PORT}/health" 2>/dev/null || echo "{}")
cat >> "$REPORT_FILE" << REPORTEOF
## 서버 데이터 현황

$(curl -s "http://localhost:${SERVER_PORT}/recordings/all" 2>/dev/null | python3 -c "
import sys, json
try:
    r = json.load(sys.stdin).get('recordings', [])
    p = [x for x in r if not x.get('processed')]
    d = [x for x in r if x.get('processed')]
    print(f'- 녹음: 전체 {len(r)}건 (대기 {len(p)} / 완료 {len(d)})')
    for x in r:
        s = '✓' if x.get('processed') else '⏳'
        print(f'  - {s} {x.get(\"document_name\", x.get(\"filename\", \"?\"))} ({x.get(\"duration_minutes\",0)}분)')
except: print('- 녹음: 확인 불가')
" 2>/dev/null)
$(curl -s "http://localhost:${SERVER_PORT}/speakers" 2>/dev/null | python3 -c "
import sys, json
try:
    s = json.load(sys.stdin)
    print(f'- 화자 DB: {len(s)}명')
    for x in s:
        email = f' ({x[\"email\"]})' if x.get('email') else ''
        print(f'  - {x[\"name\"]}{email}')
except: print('- 화자 DB: 확인 불가')
" 2>/dev/null)
REPORTEOF

echo "  리포트 저장: $REPORT_FILE"
echo ""

# ── 수동 체크리스트 (자동화 불가 영역) ─────────────────────────────
# 실제 하드웨어/OS 상태가 필요해 Playwright로 검증하기 어려운 항목을
# 사용자가 주기적으로 수동 확인할 수 있도록 나열. 리포트에도 기록.
section "수동 체크리스트 (실제 마이크/OS 상태 필요)"
cat <<'MANUAL'
  아래 항목은 자동화가 어려워 주기적 실사용 검증이 필요합니다.
  증상 재현 시 .internal/decisions/ADR-006-silent-recording-defense.md 참조.

  [ ] 1. 마이크 권한 해제 후 녹음 시작 → 30초 내 자동 정지 + Notice
         (시스템 설정 → 개인정보 → 마이크에서 Obsidian 권한 off → 녹음)
  [ ] 2. AirPods/Bluetooth 마이크 분리 중 녹음 → grace(1.5s) 후 자동 정지
         (녹음 중 AirPods 전원 off 또는 연결 해제)
  [ ] 3. 슬립/웨이크 직후 첫 녹음 → 무음이면 30초 내 자동 정지
         (2026-04-21 증상 재현 검증)
  [ ] 4. 조용한 회의실(배경 노이즈 낮음) → false-positive 없이 정상 녹음
         (peak threshold int16 33 경계의 실제 동작 확인)
  [ ] 5. 증상 재발 시 복구: sudo killall coreaudiod → Obsidian 재시작
         (맥북 재부팅 전 1차 조치)

MANUAL
cat >> "$REPORT_FILE" << 'REPORTEOF'

## 수동 체크리스트 (실제 마이크/OS 상태 필요)

- [ ] 1. 마이크 권한 해제 후 녹음 시작 → 30초 내 자동 정지 + Notice
- [ ] 2. AirPods/Bluetooth 마이크 분리 중 녹음 → grace(1.5s) 후 자동 정지
- [ ] 3. 슬립/웨이크 직후 첫 녹음 → 무음이면 30초 내 자동 정지 (2026-04-21 증상 재현)
- [ ] 4. 조용한 회의실(배경 노이즈 낮음) → false-positive 없이 정상 녹음
- [ ] 5. 증상 재발 시 복구: `sudo killall coreaudiod` → Obsidian 재시작
REPORTEOF

if [ $FAIL -eq 0 ] && [ $HAPPY_FAILED -eq 0 ]; then
    echo -e "${GREEN}✓ 전체 통과${NC}"
    if [ -n "$HAPPY_DOC_FULL" ] && [ -f "$HAPPY_DOC_FULL" ]; then
        echo -e "  ${BOLD}최종 결과물${NC}: $HAPPY_DOC_FULL"
    fi
else
    echo -e "${RED}✗ 실패 있음${NC}"
fi

# 테스트 Obsidian 인스턴스 종료 — 다음 실행 시 깨끗한 상태로 시작.
# 운영 Obsidian은 user-data-dir 패턴이 다르므로 영향 없음.
obsidian_watch_stop 2>/dev/null || true
pkill -9 -f "Obsidian.*meetnote-test-obsidian" 2>/dev/null || true

echo ""

[ $FAIL -eq 0 ] && [ $HAPPY_FAILED -eq 0 ] && exit 0 || exit 1
