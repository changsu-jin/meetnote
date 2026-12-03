import json
from unittest.mock import Mock

from config_env import SSOConfig
from recorder.diarizer import DiarizationSegment, Diarizer
from recorder.speaker_db import MatchResult
import server


def test_preview_runs_diarization_only_and_does_not_write(client, sample_processed_wav, monkeypatch):
    wav = sample_processed_wav
    original_files = {path.name: path.read_bytes() for path in wav.parent.iterdir()}
    diarizer = Mock()
    diarizer.run.return_value = [
        DiarizationSegment(0, 2, "SPEAKER_00"),
        DiarizationSegment(2, 4, "SPEAKER_01"),
    ]
    monkeypatch.setattr(server.state, "diarizer", diarizer)
    monkeypatch.setattr(server.state, "transcriber", Mock())
    server.state.speaker_db.match_speakers.return_value = [
        MatchResult("SPEAKER_00", Mock(), 0.91, "이름 확인"),
        MatchResult("SPEAKER_01", None, 0.12, "화자1"),
    ]

    response = client.post("/recordings/speaker-preview", json={"wav_path": str(wav), "speaker_count": 2})

    assert response.status_code == 200
    assert response.json()["registered_names"] == {"SPEAKER_00": "이름 확인"}
    assert [segment["speaker"] for segment in response.json()["segments"]] == ["SPEAKER_00", "SPEAKER_01"]
    diarizer.run.assert_called_once_with(str(wav.resolve()), num_speakers=2)
    server.state.transcriber.transcribe_file.assert_not_called()
    server.state.speaker_db.match_speakers.assert_called_once_with(
        diarizer.extract_embeddings.return_value, update_history=False,
    )
    assert {path.name: path.read_bytes() for path in wav.parent.iterdir()} == original_files


def test_preview_failure_does_not_write(client, sample_processed_wav, monkeypatch):
    wav = sample_processed_wav
    original_files = {path.name: path.read_bytes() for path in wav.parent.iterdir()}
    monkeypatch.setattr(server.state, "diarizer", Mock(run=Mock(side_effect=RuntimeError("model error"))))
    response = client.post("/recordings/speaker-preview", json={"wav_path": str(wav), "speaker_count": 1})
    assert response.status_code == 500
    assert "model error" not in response.text
    assert {path.name: path.read_bytes() for path in wav.parent.iterdir()} == original_files


def test_preview_rejects_pending_audio_and_invalid_count(client, sample_wav):
    payload = {"wav_path": str(sample_wav), "speaker_count": 1}
    assert client.post("/recordings/speaker-preview", json=payload).status_code == 409
    for invalid in (0, 21, 2.5, "2", True):
        assert client.post("/recordings/speaker-preview", json={**payload, "speaker_count": invalid}).status_code == 422


def test_preview_does_not_allow_other_sso_owners(client, sample_processed_wav, monkeypatch):
    monkeypatch.setattr(server._app_config, "sso", SSOConfig(client_id="test"))
    monkeypatch.setattr(server, "_effective_user_id", lambda *_: "different@example.com")
    response = client.post("/recordings/speaker-preview", json={
        "wav_path": str(sample_processed_wav), "speaker_count": 2,
    })
    assert response.status_code == 404


def test_preview_joins_recordings_in_transcription_order(client, sample_processed_wav, monkeypatch):
    import wave
    from pathlib import Path

    first = sample_processed_wav
    second = first.with_name("test_20260409_130000.wav")
    second.write_bytes(first.read_bytes())
    first_meta = json.loads(first.with_suffix(".meta.json").read_text())
    second.with_suffix(".meta.json").write_text(json.dumps({**first_meta, "continued_from": str(first)}))
    second.with_suffix(".done").write_text(first.with_suffix(".done").read_text())
    analyzed = []

    def run(path, *, num_speakers):
        analyzed.append(Path(path))
        with wave.open(path, "rb") as audio:
            assert audio.getnframes() == 32000
        return [DiarizationSegment(0, 2, "SPEAKER_00")]

    monkeypatch.setattr(server.state, "diarizer", Mock(run=run))
    response = client.post("/recordings/speaker-preview", json={"wav_path": str(second), "speaker_count": 1})
    assert response.status_code == 200
    assert analyzed and not analyzed[0].exists()
    second.with_suffix(".done").write_text("processed independently")
    response = client.post("/recordings/speaker-preview", json={"wav_path": str(second), "speaker_count": 1})
    assert response.status_code == 409


def test_automatic_diarization_uses_the_default_range(sample_wav, monkeypatch):
    diarizer = Diarizer(min_speakers=2, max_speakers=6)
    annotation = Mock()
    del annotation.speaker_diarization
    annotation.itertracks.return_value = []
    pipeline = Mock(return_value=annotation)
    monkeypatch.setattr(diarizer, "_ensure_pipeline", lambda: pipeline)

    diarizer.run(sample_wav)
    assert pipeline.call_args.kwargs == {"min_speakers": 2, "max_speakers": 6}
    diarizer.run(sample_wav, num_speakers=1)
    assert pipeline.call_args.kwargs == {"num_speakers": 1}
