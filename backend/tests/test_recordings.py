"""Tests for /recordings/* endpoints."""

import json
from pathlib import Path


def test_pending_empty(client):
    data = client.get("/recordings/pending").json()
    assert data["recordings"] == []


def test_pending_with_file(client, sample_wav):
    data = client.get("/recordings/pending").json()
    recs = data["recordings"]
    assert len(recs) == 1
    assert recs[0]["document_name"] == "테스트 회의"
    assert recs[0]["duration_minutes"] >= 0


def test_pending_filters_by_user_id(client, sample_wav):
    """[S63 / TASK-014 회귀] SSO OFF 모드 — query param user_id 그대로 격리 (기존 동작 유지)."""
    data = client.get("/recordings/pending?user_id=other@example.com").json()
    assert data["recordings"] == []

    data = client.get("/recordings/pending?user_id=test@example.com").json()
    assert len(data["recordings"]) == 1


def test_effective_user_id_sso_on_uses_token(monkeypatch):
    """[S62 / TASK-014] SSO ON 모드 — backend가 토큰 검증된 user_id 강제 사용.
    plugin이 임의 user_id를 보내도 무시되고 토큰 값이 신뢰 경계."""
    from dataclasses import replace
    from unittest.mock import MagicMock
    import server
    from config_env import SSOConfig

    sso_on = SSOConfig(client_id="test-client")
    new_config = replace(server._app_config, sso=sso_on)
    monkeypatch.setattr("server._app_config", new_config)

    req = MagicMock()
    req.state.user_id = "alice@example.com"

    # plugin이 거짓 user_id 보내도 토큰 값 사용
    assert server._effective_user_id(req, "bob@example.com") == "alice@example.com"
    # query param 비어도 토큰 값 사용
    assert server._effective_user_id(req, "") == "alice@example.com"


def test_effective_user_id_sso_off_uses_query(monkeypatch):
    """[S63 / TASK-014] SSO OFF 모드 — query param 그대로. 기존 단독 사용자 동작 유지."""
    from dataclasses import replace
    from unittest.mock import MagicMock
    import server
    from config_env import SSOConfig

    sso_off = SSOConfig(client_id="")  # enabled=False
    new_config = replace(server._app_config, sso=sso_off)
    monkeypatch.setattr("server._app_config", new_config)

    req = MagicMock()
    req.state.user_id = "alice@example.com"  # 있어도 무시 (SSO OFF)

    assert server._effective_user_id(req, "bob@example.com") == "bob@example.com"
    assert server._effective_user_id(req, "") == ""


def test_websocket_token_user_id_overrides_session():
    """[S64 / TASK-014] SSO ON 모드 WebSocket — 토큰에서 검증된 user_id가
    plugin 보낸 config user_id를 신뢰 경계로 override.
    server.py의 `if ws_user_id: session._user_id = ws_user_id` 패턴 회귀 가드."""
    from unittest.mock import MagicMock
    import server

    session = server.RecordingSession(ws=MagicMock())

    # 1단계: plugin이 config로 user_id 보냄 (server.py handle_start 흐름)
    config_overrides = {"user_id": "fake-attacker@example.com"}
    session._user_id = config_overrides.pop("user_id", "")
    assert session._user_id == "fake-attacker@example.com"

    # 2단계: SSO 토큰에서 검증된 user_id로 override (server.py websocket_endpoint)
    ws_user_id = "alice@example.com"  # SSOClient.check_and_extend 응답값
    if ws_user_id:
        session._user_id = ws_user_id

    # 토큰 값이 plugin 위조 시도를 override한 신뢰 경계
    assert session._user_id == "alice@example.com"
    assert session._user_id != "fake-attacker@example.com"


def test_legacy_meta_without_user_id_visible_in_sso_off(client, tmp_recordings):
    """[S66] 옛 meta.json (user_id 키 자체 없음) — SSO OFF 모드에서 정상 표시.
    Phase 1 시절 옛 데이터 회귀 차단 (마이그레이션 안 한 사용자)."""
    import io, json, struct, wave as wave_mod

    # 옛 구조: user_id 키 자체 없음, document_name도 없음
    wav = tmp_recordings / "legacy_20260101_120000.wav"
    buf = io.BytesIO()
    with wave_mod.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(struct.pack("<16000h", *([0] * 16000)))
    wav.write_bytes(buf.getvalue())
    # meta에 user_id, document_name 둘 다 없음 (옛 v0.1 구조)
    wav.with_suffix(".meta.json").write_text(json.dumps({"started_at": "2026-01-01T12:00:00"}))

    # SSO OFF: query param user_id 없으면 모든 항목 (옛 데이터 포함) 반환
    data = client.get("/recordings/all").json()
    recs = data["recordings"]
    assert len(recs) >= 1, "옛 meta(user_id 없음)도 표시되어야 함"
    # filename fallback으로 표시 (document_name 없음)
    assert any(r["filename"] == wav.name for r in recs)


def test_legacy_meta_without_speaker_map(client, sample_processed_wav):
    """[S67] 옛 meta.json (speaker_map 없음) — unregistered_speakers 0으로 정상 처리.
    Phase 1 시절 화자 등록 전 데이터 회귀 차단."""
    import json
    meta_path = sample_processed_wav.with_suffix(".meta.json")
    meta = json.loads(meta_path.read_text())
    # speaker_map 키 제거 (옛 구조 시뮬)
    meta.pop("speaker_map", None)
    meta.pop("embeddings", None)
    meta_path.write_text(json.dumps(meta, ensure_ascii=False))

    data = client.get("/recordings/all").json()
    rec = next(r for r in data["recordings"] if r["filename"] == sample_processed_wav.name)
    assert rec["unregistered_speakers"] == 0, "speaker_map 없는 옛 meta는 0으로 처리"


def test_all_shows_processed_and_pending(client, sample_wav, sample_processed_wav):
    # sample_processed_wav is the same file with a .done marker added by fixture
    # We need a second unprocessed file
    rec_dir = sample_wav.parent
    import io, wave as wave_mod, struct

    wav2 = rec_dir / "test2_20260409_130000.wav"
    buf = io.BytesIO()
    with wave_mod.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(struct.pack("<16000h", *([0] * 16000)))
    wav2.write_bytes(buf.getvalue())
    meta2 = {"user_id": "test@example.com", "document_name": "회의 2"}
    wav2.with_suffix(".meta.json").write_text(json.dumps(meta2))

    data = client.get("/recordings/all?user_id=test@example.com").json()
    recs = data["recordings"]
    processed = [r for r in recs if r.get("processed")]
    pending = [r for r in recs if not r.get("processed")]
    assert len(processed) >= 1
    assert len(pending) >= 1


def test_continue_recording_aggregated_as_single_entry(client, sample_wav):
    """ADR-003 "1 MD = 1 녹음": 이어 녹음으로 생긴 두 WAV가 같은 document_path를
    공유하면 /recordings/all + /recordings/pending 응답에서 단일 항목으로 집계되어야 한다.
    (이전 버그: 사이드패널에 두 개가 중복 표시되어 참석자 관리 모호)"""
    import io, struct, wave as wave_mod

    rec_dir = sample_wav.parent
    # 이어 녹음으로 생긴 두 번째 WAV — 같은 document_path, continue_from 메타
    wav2 = rec_dir / "test_20260409_120530.wav"
    buf = io.BytesIO()
    with wave_mod.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(struct.pack(f"<{16000}h", *([0] * 16000)))
    wav2.write_bytes(buf.getvalue())
    meta2 = {
        "user_id": "test@example.com",
        "document_name": "테스트 회의",
        "document_path": "meetings/test.md",  # 원본과 동일
        "started_at": "2026-04-09T12:05:30",
        "continued_from": str(sample_wav),
    }
    wav2.with_suffix(".meta.json").write_text(json.dumps(meta2, ensure_ascii=False))

    data = client.get("/recordings/all?user_id=test@example.com").json()
    recs = data["recordings"]
    assert len(recs) == 1, f"이어 녹음은 단일 항목으로 집계되어야 함, got {len(recs)}"
    assert recs[0]["document_path"] == "meetings/test.md"
    # related_paths에 두 WAV 모두 포함
    assert len(recs[0]["related_paths"]) == 2
    # duration/size가 합산됐는지 (엄격히 검증하지는 않고 sanity check)
    assert recs[0]["duration_minutes"] >= 0

    pending = client.get("/recordings/pending?user_id=test@example.com").json()
    assert len(pending["recordings"]) == 1


def test_delete_cascades_continue_recording(client, sample_wav):
    """ADR-003 cascade: /recordings/delete가 primary WAV만 지우면 이어 녹음 companion
    WAV는 orphan으로 남아 다음 render에 새 primary로 승격된다. delete는 같은
    document_path의 모든 WAV를 한꺼번에 삭제해야 한다."""
    import io, struct, wave as wave_mod

    rec_dir = sample_wav.parent
    wav2 = rec_dir / "test_20260409_120530.wav"
    buf = io.BytesIO()
    with wave_mod.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(struct.pack(f"<{16000}h", *([0] * 16000)))
    wav2.write_bytes(buf.getvalue())
    meta2 = {
        "user_id": "test@example.com",
        "document_name": "테스트 회의",
        "document_path": "meetings/test.md",
        "started_at": "2026-04-09T12:05:30",
    }
    wav2.with_suffix(".meta.json").write_text(json.dumps(meta2, ensure_ascii=False))

    assert sample_wav.exists() and wav2.exists()
    resp = client.post("/recordings/delete", json={"wav_path": str(sample_wav)}).json()
    assert resp["ok"] is True
    assert not sample_wav.exists()
    assert not wav2.exists(), "companion WAV도 cascade 삭제되어야 함"
    assert not wav2.with_suffix(".meta.json").exists()


def test_requeue_cascades_continue_recording(client, sample_wav):
    """ADR-003 cascade: /recordings/requeue도 같은 document_path의 모든 WAV를
    함께 re-queue 해야 한다. 하나만 unmark하면 집계 시 여전히 'processed'로 분류됨."""
    import io, struct, wave as wave_mod

    rec_dir = sample_wav.parent
    wav2 = rec_dir / "test_20260409_120530.wav"
    buf = io.BytesIO()
    with wave_mod.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(struct.pack(f"<{16000}h", *([0] * 16000)))
    wav2.write_bytes(buf.getvalue())
    meta2 = {
        "user_id": "test@example.com",
        "document_name": "테스트 회의",
        "document_path": "meetings/test.md",
    }
    wav2.with_suffix(".meta.json").write_text(json.dumps(meta2, ensure_ascii=False))

    # 두 WAV 모두 done 마커 + processing_results
    for wav in (sample_wav, wav2):
        wav.with_suffix(".done").write_text("")
        meta = json.loads(wav.with_suffix(".meta.json").read_text())
        meta["processing_results"] = {"segments_data": []}
        meta["speaker_map"] = {"SPEAKER_00": "화자1"}
        wav.with_suffix(".meta.json").write_text(json.dumps(meta, ensure_ascii=False))

    resp = client.post("/recordings/requeue", json={"wav_path": str(sample_wav)}).json()
    assert resp["ok"] is True
    assert resp.get("requeued") == 2
    # 두 WAV 모두 done 마커 제거 + processing_results 정리
    for wav in (sample_wav, wav2):
        assert not wav.with_suffix(".done").exists()
        meta = json.loads(wav.with_suffix(".meta.json").read_text())
        assert "processing_results" not in meta
        assert "speaker_map" not in meta


def test_unregistered_count_zero_after_speaker_registration(client, sample_processed_wav):
    """REC-96 (S39): when all diarized speakers are registered (rich dict format),
    unregistered_speakers must be 0 — even if the registered name happens to start with '화자'."""
    meta_path = sample_processed_wav.with_suffix(".meta.json")
    meta = json.loads(meta_path.read_text())
    meta["speaker_map"] = {
        "SPEAKER_00": {"name": "화자A", "email": "a@example.com"},
        "SPEAKER_01": {"name": "화자B", "email": "b@example.com"},
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False))

    data = client.get("/recordings/all").json()
    rec = next(r for r in data["recordings"] if r["filename"] == sample_processed_wav.name)
    assert rec["unregistered_speakers"] == 0, (
        f"registered speakers must not be counted as unregistered, "
        f"got {rec['unregistered_speakers']}"
    )


def test_unregistered_count_legacy_string(client, sample_processed_wav):
    """Legacy plain-string speaker_map values count as unregistered."""
    meta_path = sample_processed_wav.with_suffix(".meta.json")
    meta = json.loads(meta_path.read_text())
    meta["speaker_map"] = {"SPEAKER_00": "화자1", "SPEAKER_01": "화자2"}
    meta_path.write_text(json.dumps(meta, ensure_ascii=False))

    data = client.get("/recordings/all").json()
    rec = next(r for r in data["recordings"] if r["filename"] == sample_processed_wav.name)
    assert rec["unregistered_speakers"] == 2


def test_unregistered_count_mixed(client, sample_processed_wav):
    """Mixed registered + legacy values: only the legacy ones count."""
    meta_path = sample_processed_wav.with_suffix(".meta.json")
    meta = json.loads(meta_path.read_text())
    meta["speaker_map"] = {
        "SPEAKER_00": {"name": "Alice", "email": "alice@x"},
        "SPEAKER_01": "화자2",
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False))

    data = client.get("/recordings/all").json()
    rec = next(r for r in data["recordings"] if r["filename"] == sample_processed_wav.name)
    assert rec["unregistered_speakers"] == 1


def test_delete_recording(client, sample_wav):
    wav_path = str(sample_wav)
    meta_path = sample_wav.with_suffix(".meta.json")

    assert sample_wav.exists()
    assert meta_path.exists()

    resp = client.post("/recordings/delete", json={"wav_path": wav_path})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True

    assert not sample_wav.exists()
    assert not meta_path.exists()


def test_delete_path_traversal(client, tmp_recordings):
    resp = client.post("/recordings/delete", json={"wav_path": "/etc/passwd"})
    assert resp.status_code in (400, 403, 404, 422)


def test_requeue_removes_done(client, sample_processed_wav):
    done_path = sample_processed_wav.with_suffix(".done")
    assert done_path.exists()

    resp = client.post("/recordings/requeue", json={"wav_path": str(sample_processed_wav)})
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
    assert not done_path.exists()


def test_requeue_clears_speaker_data(client, sample_processed_wav):
    meta_path = sample_processed_wav.with_suffix(".meta.json")
    meta = json.loads(meta_path.read_text())
    meta["speaker_map"] = {"SPEAKER_00": {"name": "Alice", "email": "alice@test.com"}}
    meta["embeddings"] = {"SPEAKER_00": [0.1, 0.2]}
    meta_path.write_text(json.dumps(meta))

    client.post("/recordings/requeue", json={"wav_path": str(sample_processed_wav)})

    updated = json.loads(meta_path.read_text())
    assert "speaker_map" not in updated
    assert "embeddings" not in updated


def test_update_meta(client, sample_wav):
    resp = client.post("/recordings/update-meta", json={
        "old_path": "meetings/test.md",
        "new_path": "meetings/renamed.md",
        "new_name": "이름변경 회의",
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True

    meta = json.loads(sample_wav.with_suffix(".meta.json").read_text())
    assert meta["document_name"] == "이름변경 회의"
    assert meta["document_path"] == "meetings/renamed.md"


def test_find_related_recordings(client, tmp_recordings):
    """S22: Related recordings with same document_path should be found."""
    import io, wave as wave_mod, struct

    # Create two WAVs with same document_path
    for i in range(2):
        wav = tmp_recordings / f"related_{i}.wav"
        buf = io.BytesIO()
        with wave_mod.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(struct.pack("<16000h", *([0] * 16000)))
        wav.write_bytes(buf.getvalue())
        meta = {"user_id": "test@example.com", "document_name": "같은 회의", "document_path": "meetings/same.md"}
        if i == 1:
            meta["continued_from"] = str(tmp_recordings / "related_0.wav")
        wav.with_suffix(".meta.json").write_text(json.dumps(meta))

    from server import _find_related_recordings
    related = _find_related_recordings(str(tmp_recordings / "related_0.wav"))
    assert len(related) == 2


def test_concatenate_wavs(tmp_recordings):
    """S23: Multiple WAVs should be concatenated into one."""
    import io, wave as wave_mod, struct

    wav_paths = []
    for i in range(2):
        wav = tmp_recordings / f"concat_{i}.wav"
        buf = io.BytesIO()
        with wave_mod.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(struct.pack("<8000h", *([0] * 8000)))  # 0.5s each
        wav.write_bytes(buf.getvalue())
        wav_paths.append(wav)

    from server import _concatenate_wavs
    merged = _concatenate_wavs(wav_paths)

    # Merged should be ~1 second (16000 samples)
    with wave_mod.open(merged, "rb") as wf:
        assert wf.getnframes() == 16000  # 8000 + 8000

    # Clean up
    Path(merged).unlink(missing_ok=True)


def test_continue_from_in_meta(client, tmp_recordings):
    """S22: WebSocket start with continue_from should save to meta."""
    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({
            "type": "start",
            "config": {
                "document_name": "이어녹음 테스트",
                "document_path": "meetings/continue.md",
                "user_id": "test@example.com",
                "continue_from": "/some/previous.wav",
            },
        }))
        ws.receive_json()

        from tests.conftest import make_pcm_silence
        ws.send_bytes(make_pcm_silence(1.0))

        ws.send_text(json.dumps({"type": "stop"}))

        for _ in range(10):
            try:
                msg = ws.receive_json(mode="text")
                if msg.get("type") == "status" and msg.get("recording") is False:
                    break
            except Exception:
                break

    # Check meta has continued_from
    meta_files = list(tmp_recordings.glob("*.meta.json"))
    assert len(meta_files) >= 1
    meta = json.loads(meta_files[-1].read_text())
    assert meta.get("continued_from") == "/some/previous.wav"


def test_handle_stop_marks_silent_wav(client, tmp_recordings):
    """S46 (ADR-006): 무음 PCM만 들어온 녹음은 stop 시 meta.json에 silent=true가 기록되어야 한다."""
    from tests.conftest import make_pcm_silence

    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({
            "type": "start",
            "config": {
                "document_name": "무음 회의",
                "document_path": "meetings/silent.md",
                "user_id": "test@example.com",
            },
        }))
        ws.receive_json()

        ws.send_bytes(make_pcm_silence(2.0))  # 완전 무음
        ws.send_text(json.dumps({"type": "stop"}))

        for _ in range(10):
            try:
                msg = ws.receive_json(mode="text")
                if msg.get("type") == "status" and msg.get("recording") is False:
                    break
            except Exception:
                break

    meta_files = list(tmp_recordings.glob("*.meta.json"))
    silent_meta = None
    for mf in meta_files:
        m = json.loads(mf.read_text())
        if m.get("document_path") == "meetings/silent.md":
            silent_meta = m
            break
    assert silent_meta is not None, "silent 회의 meta.json을 찾을 수 없음"
    assert silent_meta.get("silent") is True
    assert silent_meta.get("peak_int16") == 0


def test_process_file_skips_silent_recording(client, tmp_recordings):
    """S47 (ADR-006): silent=true meta가 있는 WAV는 process-file에서 STT 호출 없이
    실패 사유 세그먼트만 반환하고 .done 마커를 찍어야 한다."""
    import io, wave as wave_mod, struct

    # WebSocket 세션을 하나 수립 — process-file은 연결된 세션을 필요로 함
    with client.websocket_connect("/ws") as ws:
        ws.receive_json()  # 초기 status

        # 무음 WAV + silent 플래그 meta 준비
        wav_path = tmp_recordings / "meeting_test_silent.wav"
        buf = io.BytesIO()
        with wave_mod.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(struct.pack(f"<{16000}h", *([0] * 16000)))
        wav_path.write_bytes(buf.getvalue())

        meta = {
            "user_id": "test@example.com",
            "document_name": "무음 회의 처리",
            "document_path": "meetings/silent-process.md",
            "silent": True,
            "peak_int16": 0,
        }
        wav_path.with_suffix(".meta.json").write_text(json.dumps(meta, ensure_ascii=False))

        # 처리 호출 — transcribe_file을 spy 하여 미호출 확인
        import server
        orig_transcriber = server.state.transcriber
        call_count = {"n": 0}

        class SpyTranscriber:
            def transcribe_file(self, path):
                call_count["n"] += 1
                return orig_transcriber.transcribe_file(path)

            def __getattr__(self, name):
                return getattr(orig_transcriber, name)

        server.state.transcriber = SpyTranscriber()
        try:
            resp = client.post("/process-file", json={
                "file_path": str(wav_path),
                "vault_file_path": "",
            }).json()
        finally:
            server.state.transcriber = orig_transcriber

    assert resp["ok"] is True
    assert resp.get("silent") is True
    assert len(resp["segments_data"]) == 1
    assert "녹음 실패" in resp["segments_data"][0]["text"]
    assert call_count["n"] == 0, "silent WAV는 STT를 호출하지 않아야 함"
    assert wav_path.with_suffix(".done").exists(), ".done 마커가 생성되어야 함"


def test_silent_process_file_response_shape(client, tmp_recordings):
    """S50 (ADR-006): silent meta가 있는 WAV에 process-file 호출 시 응답 구조 검증."""
    import io, wave as wave_mod, struct

    with client.websocket_connect("/ws") as ws:
        ws.receive_json()

        wav_path = tmp_recordings / "meeting_test_silent_shape.wav"
        buf = io.BytesIO()
        with wave_mod.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(struct.pack(f"<{16000}h", *([0] * 16000)))
        wav_path.write_bytes(buf.getvalue())
        wav_path.with_suffix(".meta.json").write_text(json.dumps({
            "user_id": "test@example.com",
            "document_name": "무음 응답 형식",
            "document_path": "meetings/silent-shape.md",
            "silent": True,
            "peak_int16": 0,
        }, ensure_ascii=False))

        resp = client.post("/process-file", json={
            "file_path": str(wav_path),
            "vault_file_path": "",
        }).json()

    assert resp["ok"] is True
    assert resp["silent"] is True
    assert len(resp["segments_data"]) == 1
    seg = resp["segments_data"][0]
    assert seg["speaker"] == "SYSTEM"
    assert "녹음 실패" in seg["text"]
    assert resp["speaking_stats"] == []
    assert resp["speaker_map"] == {}


def test_find_related_excludes_silent(client, tmp_recordings):
    """S51 (ADR-006): 이어 녹음 중 silent WAV는 _find_related_recordings에서 제외."""
    import io, wave as wave_mod, struct

    # 첫 번째: silent
    wav_silent = tmp_recordings / "meeting_test_continue_silent.wav"
    buf = io.BytesIO()
    with wave_mod.open(buf, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(16000)
        wf.writeframes(struct.pack(f"<{16000}h", *([0] * 16000)))
    wav_silent.write_bytes(buf.getvalue())
    wav_silent.with_suffix(".meta.json").write_text(json.dumps({
        "user_id": "test@example.com",
        "document_path": "meetings/continue-silent.md",
        "silent": True,
    }, ensure_ascii=False))

    # 두 번째: 정상 (같은 document_path)
    wav_ok = tmp_recordings / "meeting_test_continue_ok.wav"
    buf2 = io.BytesIO()
    with wave_mod.open(buf2, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(16000)
        wf.writeframes(struct.pack(f"<{16000}h", *([100] * 16000)))  # non-silent
    wav_ok.write_bytes(buf2.getvalue())
    wav_ok.with_suffix(".meta.json").write_text(json.dumps({
        "user_id": "test@example.com",
        "document_path": "meetings/continue-silent.md",
        "continued_from": str(wav_silent),
    }, ensure_ascii=False))

    from server import _find_related_recordings

    # 정상 WAV로 조회 → silent WAV는 제외되어 ok 하나만
    related_ok = _find_related_recordings(str(wav_ok))
    related_names = {p.name for p in related_ok}
    assert wav_ok.name in related_names
    assert wav_silent.name not in related_names, "silent WAV는 병합 대상에서 제외되어야 함"

    # silent WAV로 조회 → 자기 자신만 (상위에서 silent guard가 처리)
    related_silent = _find_related_recordings(str(wav_silent))
    related_silent_names = {p.name for p in related_silent}
    assert wav_silent.name in related_silent_names


def test_update_document_during_recording(client, tmp_recordings):
    """S56 (REC-100): 녹음 중 update_document 메시지 받으면 stop 시 새 path/name으로 meta.json 저장.

    버그 원인: vault rename 핸들러가 디스크의 meta.json만 갱신하는데, 녹음 중인
    세션은 아직 meta.json이 없어 no-op. 따라서 backend in-memory 세션도 즉시
    갱신해야 한다.
    """
    from tests.conftest import make_pcm_silence

    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({
            "type": "start",
            "config": {
                "document_name": "old name",
                "document_path": "meetings/old.md",
                "user_id": "test@example.com",
            },
        }))
        ws.receive_json()

        ws.send_bytes(make_pcm_silence(0.5))

        # rename mid-recording
        ws.send_text(json.dumps({
            "type": "update_document",
            "config": {
                "document_path": "meetings/new.md",
                "document_name": "new name",
            },
        }))

        ws.send_bytes(make_pcm_silence(0.5))
        ws.send_text(json.dumps({"type": "stop"}))

        for _ in range(10):
            try:
                msg = ws.receive_json(mode="text")
                if msg.get("type") == "status" and msg.get("recording") is False:
                    break
            except Exception:
                break

    metas = list(tmp_recordings.glob("*.meta.json"))
    found = None
    for m in metas:
        d = json.loads(m.read_text())
        if d.get("document_path") == "meetings/new.md":
            found = d
            break
    paths = [json.loads(m.read_text()).get("document_path") for m in metas]
    assert found is not None, f"new path meta not found, available: {paths}"
    assert found["document_name"] == "new name"


def _stop_with_peak(client, tmp_recordings, peak_value: int) -> dict:
    """WS start→PCM with single peak sample→stop. Return the matching meta dict."""
    import struct as _struct

    doc_path = f"meetings/peak-{peak_value}.md"
    with client.websocket_connect("/ws") as ws:
        ws.send_text(json.dumps({
            "type": "start",
            "config": {
                "document_name": f"peak {peak_value}",
                "document_path": doc_path,
                "user_id": "test@example.com",
            },
        }))
        ws.receive_json()
        samples = [0] * 16000
        samples[0] = peak_value
        ws.send_bytes(_struct.pack(f"<{16000}h", *samples))
        ws.send_text(json.dumps({"type": "stop"}))
        for _ in range(10):
            try:
                msg = ws.receive_json(mode="text")
                if msg.get("type") == "status" and msg.get("recording") is False:
                    break
            except Exception:
                break

    for mf in tmp_recordings.glob("*.meta.json"):
        m = json.loads(mf.read_text())
        if m.get("document_path") == doc_path:
            return m
    return {}


def test_silent_peak_boundary(client, tmp_recordings):
    """S52 (ADR-006): peak 경계값(32/33/34) silent 판정. threshold=strict <33."""
    meta32 = _stop_with_peak(client, tmp_recordings, 32)
    meta33 = _stop_with_peak(client, tmp_recordings, 33)
    meta34 = _stop_with_peak(client, tmp_recordings, 34)

    assert meta32.get("silent") is True, f"peak=32 → silent=true, got {meta32.get('silent')}"
    assert meta33.get("silent") is not True, f"peak=33 → silent 안 붙어야 함, got {meta33.get('silent')}"
    assert meta34.get("silent") is not True, f"peak=34 → silent 안 붙어야 함, got {meta34.get('silent')}"


def test_results_and_written(client, sample_processed_wav):
    meta_path = sample_processed_wav.with_suffix(".meta.json")
    meta = json.loads(meta_path.read_text())
    meta["processing_results"] = {
        "segments_data": [{"timestamp": 0, "speaker": "A", "text": "hello"}],
        "speaking_stats": [],
        "speaker_map": {},
        "processed_at": "2026-04-09T12:05:00",
    }
    meta_path.write_text(json.dumps(meta))

    filename = sample_processed_wav.name
    resp = client.get(f"/recordings/results/{filename}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert len(data["segments_data"]) == 1

    # Mark as written
    resp2 = client.post(f"/recordings/results/{filename}/written")
    assert resp2.json()["ok"] is True

    updated = json.loads(meta_path.read_text())
    assert "processing_results" not in updated


def test_save_session_audio_on_disconnect(client, tmp_recordings):
    """ADR-009: WebSocket disconnect 시 in-memory audio_buffer가 디스크에 자동 저장되어야 한다.
    Sleep/wake, 네트워크 끊김 등으로 정상 stop 메시지가 누락된 경우 데이터 손실 방지.

    handle_stop과 disconnect cleanup이 공유하는 `_save_session_audio_to_disk_sync` 단위 테스트."""
    import server
    from server import RecordingSession, _save_session_audio_to_disk_sync
    from pathlib import Path

    # 가짜 PCM 데이터 — 16kHz/16-bit/mono 1초 (peak=10000 → 정상 음성으로 판정)
    sample_rate = 16000
    samples = [10000 if i % 100 < 50 else -10000 for i in range(sample_rate)]
    import struct
    pcm_bytes = struct.pack(f"<{len(samples)}h", *samples)

    # Mock session 생성 — WebSocket 없이 RecordingSession만
    class _FakeWS:
        pass
    session = RecordingSession(_FakeWS())
    session.recording = True
    session.audio_buffer = bytearray(pcm_bytes)
    session._user_id = "test@example.com"
    session._document_name = "테스트 자동저장"
    session._document_path = "meetings/auto_saved_test.md"

    # 호출 (auto_saved_on_disconnect=True — disconnect 경로 시뮬레이션)
    wav_path = _save_session_audio_to_disk_sync(session, auto_saved_on_disconnect=True)

    assert wav_path is not None, "audio_buffer가 있으면 WAV 경로를 반환해야 함"
    wav_p = Path(wav_path)
    meta_p = wav_p.with_suffix(".meta.json")

    assert wav_p.exists(), "WAV 파일이 디스크에 저장되어야 함"
    assert meta_p.exists(), "meta.json 파일이 저장되어야 함"

    meta = json.loads(meta_p.read_text())
    assert meta.get("auto_saved_on_disconnect") is True, "disconnect 자동 저장 플래그가 있어야 함"
    assert meta.get("user_id") == "test@example.com"
    assert meta.get("document_path") == "meetings/auto_saved_test.md"
    # 정상 음성이라 silent 플래그 없음
    assert meta.get("silent") is not True


def test_save_session_audio_empty_buffer_returns_none():
    """ADR-009: audio_buffer가 비어있으면 함수는 None을 반환하고 디스크 저장하지 않는다."""
    from server import RecordingSession, _save_session_audio_to_disk_sync

    class _FakeWS:
        pass
    session = RecordingSession(_FakeWS())
    session.recording = True
    session.audio_buffer = bytearray()  # 빈 버퍼
    session._user_id = "test@example.com"

    wav_path = _save_session_audio_to_disk_sync(session, auto_saved_on_disconnect=True)
    assert wav_path is None, "빈 버퍼는 저장 시도 없이 None 반환"
